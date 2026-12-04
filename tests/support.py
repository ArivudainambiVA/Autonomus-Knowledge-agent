"""Shared test fixtures: temporary CultPass and Udahub databases seeded like the setup notebooks.

The real databases are never touched. Each test gets its own temporary directory, and the
agents run offline (no LLM), so the replies come from the knowledge base templates.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
EXTERNAL_DATA = ROOT_DIR / "data" / "external"

# Logs go to a temporary folder during tests, so the real logs/ folder is not polluted.
os.environ.setdefault("UDAHUB_LOG_DIR", tempfile.mkdtemp(prefix="udahub-test-logs-"))

from langchain_core.messages import HumanMessage  # noqa: E402
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from agentic.agents.triage import classify_ticket  # noqa: E402
from agentic.tools.cultpass_db import CultPassRepository  # noqa: E402
from agentic.tools.cultpass_tools import build_cultpass_tools  # noqa: E402
from agentic.tools.knowledge_base import KnowledgeBase  # noqa: E402
from agentic.tools.ticket_store import TicketStore  # noqa: E402
from agentic.workflow import Services, build_workflow  # noqa: E402
from data.models import cultpass, udahub  # noqa: E402

ACCOUNT_ID = "cultpass"
ALICE = "a4ab87"   # blocked, cancelled basic subscription
BOB = "f556c0"     # active premium subscription, two reservations (one starts within 48 hours)
CATHY = "88382b"   # active premium subscription, no reservations


def _read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_articles() -> list[dict]:
    """The 4 provided articles plus the 14 additional ones defined in notebook 02 (the same list the notebook loads)."""
    notebook = json.loads((ROOT_DIR / "02_core_db_setup.ipynb").read_text(encoding="utf-8"))
    cell = next(c for c in notebook["cells"] if "additional_articles = [" in "".join(c["source"]))
    namespace = {}
    exec("".join(cell["source"]), namespace)
    return _read_jsonl(EXTERNAL_DATA / "cultpass_articles.jsonl") + namespace["additional_articles"]


def seed_cultpass(db_path: Path) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(f"sqlite:///{db_path}")
    cultpass.Base.metadata.create_all(engine)
    now = datetime.now()
    users = _read_jsonl(EXTERNAL_DATA / "cultpass_users.jsonl")
    experiences = _read_jsonl(EXTERNAL_DATA / "cultpass_experiences.jsonl")
    with Session(engine) as session, session.begin():
        session.add_all(
            cultpass.User(
                user_id=u["id"], full_name=u["name"], email=u["email"], is_blocked=u["is_blocked"], created_at=now,
            )
            for u in users
        )
        exp_rows = [
            cultpass.Experience(
                experience_id=f"exp{idx}",
                title=e["title"],
                description=e["description"],
                location=e["location"],
                when=now + timedelta(hours=20) if idx == 0 else now + timedelta(days=idx + 2),
                slots_available=10,
                is_premium=(idx % 2 == 0),
            )
            for idx, e in enumerate(experiences)
        ]
        session.add_all(exp_rows)
        session.add_all([
            cultpass.Subscription(subscription_id="sub-alice", user_id=ALICE, status="cancelled", tier="basic", monthly_quota=4, started_at=now),
            cultpass.Subscription(subscription_id="sub-bob", user_id=BOB, status="active", tier="premium", monthly_quota=4, started_at=now),
            cultpass.Subscription(subscription_id="sub-cathy", user_id=CATHY, status="active", tier="premium", monthly_quota=5, started_at=now),
        ])
        session.add_all([
            cultpass.Reservation(reservation_id="res-bob-1", user_id=BOB, experience_id="exp0", status="reserved"),
            cultpass.Reservation(reservation_id="res-bob-2", user_id=BOB, experience_id="exp3", status="reserved"),
        ])
    engine.dispose()


def seed_udahub(db_path: Path) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(f"sqlite:///{db_path}")
    udahub.Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        session.add(udahub.Account(account_id=ACCOUNT_ID, account_name="CultPass Card"))
        session.add_all(
            udahub.Knowledge(
                article_id=f"kb-{idx}",
                account_id=ACCOUNT_ID,
                title=a["title"],
                content=a["content"],
                tags=a["tags"],
            )
            for idx, a in enumerate(load_articles())
        )
    engine.dispose()


class SupportTestCase(unittest.TestCase):
    """Builds an isolated environment per test: temporary databases, services and a fresh workflow."""

    llm = None

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="udahub-test-"))
        self.cultpass_path = self.tmp_dir / "cultpass.db"
        self.udahub_path = self.tmp_dir / "udahub.db"
        seed_cultpass(self.cultpass_path)
        seed_udahub(self.udahub_path)

        self.cultpass = CultPassRepository(self.cultpass_path)
        self.store = TicketStore(self.udahub_path)
        self.services = Services(
            account_id=ACCOUNT_ID,
            cultpass=self.cultpass,
            store=self.store,
            kb=KnowledgeBase(self.store, ACCOUNT_ID),
            cultpass_tools=build_cultpass_tools(self.cultpass),
            llm=self.llm,
        )
        self.workflow = build_workflow(self.services, checkpointer=MemorySaver())
        self.addCleanup(shutil.rmtree, self.tmp_dir, True)

    def ask(self, thread_id: str, text: str, customer_id: str | None = None) -> dict:
        """Sends one customer message and returns the full graph result."""
        config = {"configurable": {"thread_id": thread_id, "customer_id": customer_id}}
        return self.workflow.invoke({"messages": [HumanMessage(content=text)]}, config=config)

    def last_reply(self, result: dict) -> str:
        return str(result["messages"][-1].content)

    def route_decisions(self, result: dict) -> list[str]:
        return [entry["details"]["reason"] for entry in result["decision_log"] if entry["node"] == "supervisor"]

    def classify(self, text: str, **kwargs) -> dict:
        return classify_ticket(text, **kwargs)
