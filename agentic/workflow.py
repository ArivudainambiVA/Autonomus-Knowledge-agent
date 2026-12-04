"""CultPass support workflow: a supervisor coordinating specialised LangGraph agents over shared state.

    START -> recall -> triage -> supervisor
    supervisor --needs account data--> account --------> supervisor
    supervisor --needs knowledge------> knowledge ------> supervisor
    supervisor --answer from KB-------> resolution ----> persist -> END
    supervisor --policy / low confidence / blocked / error--> escalation --> persist -> END

The full design, including roles and the information flow, is in `agentic/design/architecture.md`.
"""
from dataclasses import dataclass, field

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from agentic import settings
from agentic.agents.account_agent import make_account_node
from agentic.agents.escalation_agent import escalation_node
from agentic.agents.knowledge_agent import make_knowledge_node
from agentic.agents.memory_agent import make_persist_node, make_recall_node
from agentic.agents.resolution_agent import build_llm, make_resolution_node
from agentic.agents.supervisor import route_from_supervisor, supervisor_node
from agentic.agents.triage import triage_node
from agentic.state import SupportState
from agentic.tools.cultpass_db import CultPassRepository
from agentic.tools.cultpass_tools import build_cultpass_tools
from agentic.tools.knowledge_base import KnowledgeBase
from agentic.tools.ticket_store import TicketStore


@dataclass
class Services:
    """Everything the agents depend on. Tests build their own instance pointing at temporary databases."""
    account_id: str
    cultpass: CultPassRepository
    store: TicketStore
    kb: KnowledgeBase
    cultpass_tools: list = field(default_factory=list)
    llm: object | None = None


def build_default_services() -> Services:
    store = TicketStore(settings.UDAHUB_DB_PATH)
    cultpass = CultPassRepository(settings.CULTPASS_DB_PATH)
    return Services(
        account_id=settings.UDAHUB_ACCOUNT_ID,
        cultpass=cultpass,
        store=store,
        kb=KnowledgeBase(store, settings.UDAHUB_ACCOUNT_ID),
        cultpass_tools=build_cultpass_tools(cultpass),
        llm=build_llm(),
    )


def build_workflow(services: Services, checkpointer=None):
    graph = StateGraph(SupportState)
    graph.add_node("recall", make_recall_node(services))
    graph.add_node("triage", triage_node)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("account", make_account_node(services))
    graph.add_node("knowledge", make_knowledge_node(services))
    graph.add_node("resolution", make_resolution_node(services))
    graph.add_node("escalation", escalation_node)
    graph.add_node("persist", make_persist_node(services))

    graph.add_edge(START, "recall")
    graph.add_edge("recall", "triage")
    graph.add_edge("triage", "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {"account": "account", "knowledge": "knowledge", "resolution": "resolution", "escalation": "escalation"},
    )
    graph.add_edge("account", "supervisor")
    graph.add_edge("knowledge", "supervisor")
    graph.add_edge("resolution", "persist")
    graph.add_edge("escalation", "persist")
    graph.add_edge("persist", END)

    return graph.compile(checkpointer=checkpointer or MemorySaver())


orchestrator = build_workflow(build_default_services())
