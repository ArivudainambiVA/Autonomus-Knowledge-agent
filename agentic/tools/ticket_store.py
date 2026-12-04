"""Persistence for the support desk (udahub database): tickets, messages, customers and long-term memory."""
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data.models import udahub
from data.models.udahub import RoleEnum

ROLE_BY_NAME = {"user": RoleEnum.user, "ai": RoleEnum.ai, "agent": RoleEnum.agent, "system": RoleEnum.system}
ANONYMOUS_NAME = "Anonymous customer"
ANONYMOUS_PREFIX = "anon:"
PREVIEW_LENGTH = 120


def _new_id() -> str:
    return str(uuid.uuid4())


class TicketStore:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False})
        udahub.Base.metadata.create_all(self.engine)

    def _session(self):
        return Session(self.engine, expire_on_commit=False)

    def open_ticket(self, ticket_id: str, account_id: str, channel: str = "chat") -> dict:
        """Returns the ticket for this thread, creating it on first contact with an anonymous customer placeholder."""
        with self._session() as session, session.begin():
            ticket = session.get(udahub.Ticket, ticket_id)
            if ticket is None:
                placeholder = udahub.User(
                    user_id=_new_id(),
                    account_id=account_id,
                    external_user_id=f"{ANONYMOUS_PREFIX}{ticket_id}",
                    user_name=ANONYMOUS_NAME,
                )
                ticket = udahub.Ticket(
                    ticket_id=ticket_id,
                    account_id=account_id,
                    user_id=placeholder.user_id,
                    channel=channel,
                )
                session.add_all([placeholder, ticket, udahub.TicketMetadata(ticket_id=ticket_id, status="open")])
                session.flush()
            metadata = session.get(udahub.TicketMetadata, ticket_id)
            if metadata is None:
                metadata = udahub.TicketMetadata(ticket_id=ticket_id, status="open")
                session.add(metadata)
            external_id = ticket.user.external_user_id
            is_anonymous = external_id.startswith(ANONYMOUS_PREFIX)
            return {
                "ticket_id": ticket.ticket_id,
                "status": metadata.status,
                "created_at": ticket.created_at,
                "udahub_user_id": ticket.user_id,
                "customer_ref": None if is_anonymous else external_id,
            }

    def link_customer(self, ticket_id: str, cultpass_user_id: str, full_name: str) -> str:
        """Attaches the ticket to the customer's support profile, creating the profile on first use."""
        with self._session() as session, session.begin():
            ticket = session.get(udahub.Ticket, ticket_id)
            user = session.scalars(
                select(udahub.User).where(
                    udahub.User.account_id == ticket.account_id,
                    udahub.User.external_user_id == cultpass_user_id,
                )
            ).first()
            if user is None:
                user = udahub.User(
                    user_id=_new_id(),
                    account_id=ticket.account_id,
                    external_user_id=cultpass_user_id,
                    user_name=full_name,
                )
                session.add(user)
            ticket.user_id = user.user_id
            return user.user_id

    def add_message(self, ticket_id: str, role: str, content: str) -> None:
        with self._session() as session, session.begin():
            session.add(
                udahub.TicketMessage(
                    message_id=_new_id(),
                    ticket_id=ticket_id,
                    role=ROLE_BY_NAME[role],
                    content=content,
                    # Explicit timestamp: func.now() has one-second resolution, which would scramble turn order.
                    created_at=datetime.now(),
                )
            )

    def get_messages(self, ticket_id: str) -> list[dict]:
        statement = (
            select(udahub.TicketMessage)
            .where(udahub.TicketMessage.ticket_id == ticket_id)
            .order_by(udahub.TicketMessage.created_at)
        )
        with self._session() as session:
            return [{"role": m.role.name, "content": m.content} for m in session.scalars(statement)]

    def get_ticket_metadata(self, ticket_id: str) -> dict | None:
        with self._session() as session:
            metadata = session.get(udahub.TicketMetadata, ticket_id)
            if metadata is None:
                return None
            return {
                "status": metadata.status,
                "main_issue_type": metadata.main_issue_type,
                "urgency": metadata.urgency,
                "complexity": metadata.complexity,
                "escalation_reason": metadata.escalation_reason,
            }

    def update_ticket(self, ticket_id: str, **fields) -> None:
        """Updates ticket metadata; fields left as None are not changed."""
        with self._session() as session, session.begin():
            metadata = session.get(udahub.TicketMetadata, ticket_id)
            if metadata is None:
                metadata = udahub.TicketMetadata(ticket_id=ticket_id, status="open")
                session.add(metadata)
            for field, value in fields.items():
                if value is not None:
                    setattr(metadata, field, value)

    def get_customer_history(self, udahub_user_id: str, exclude_ticket_id: str, limit: int = 5) -> list[dict]:
        """Earlier tickets from the same customer, newest first, with the opening question of each."""
        statement = (
            select(udahub.Ticket)
            .where(udahub.Ticket.user_id == udahub_user_id, udahub.Ticket.ticket_id != exclude_ticket_id)
            .order_by(udahub.Ticket.created_at.desc())
            .limit(limit)
        )
        with self._session() as session:
            history = []
            for ticket in session.scalars(statement):
                first_message = next(
                    (m.content for m in sorted(ticket.messages, key=lambda m: m.created_at) if m.role == RoleEnum.user),
                    "",
                )
                metadata = ticket.ticket_metadata
                history.append({
                    "ticket_id": ticket.ticket_id,
                    "status": metadata.status if metadata else None,
                    "issue_type": metadata.main_issue_type if metadata else None,
                    "opened_at": ticket.created_at.isoformat() if ticket.created_at else None,
                    "first_message": (first_message or "")[:PREVIEW_LENGTH],
                })
            return history

    def remember(self, account_id: str, udahub_user_id: str, ticket_id: str, kind: str, key: str, value: str) -> None:
        """Upserts one long-term memory per customer, kind and key, so repeat issues update rather than pile up."""
        statement = select(udahub.CustomerMemory).where(
            udahub.CustomerMemory.user_id == udahub_user_id,
            udahub.CustomerMemory.kind == kind,
            udahub.CustomerMemory.key == key,
        )
        with self._session() as session, session.begin():
            memory = session.scalars(statement).first()
            if memory is None:
                memory = udahub.CustomerMemory(
                    memory_id=_new_id(),
                    account_id=account_id,
                    user_id=udahub_user_id,
                    kind=kind,
                    key=key,
                )
                session.add(memory)
            memory.ticket_id = ticket_id
            memory.value = value

    def recall_memories(self, udahub_user_id: str, limit: int = 10) -> list[dict]:
        statement = (
            select(udahub.CustomerMemory)
            .where(udahub.CustomerMemory.user_id == udahub_user_id)
            .order_by(udahub.CustomerMemory.updated_at.desc())
            .limit(limit)
        )
        with self._session() as session:
            return [
                {"kind": m.kind, "key": m.key, "value": m.value, "ticket_id": m.ticket_id}
                for m in session.scalars(statement)
            ]

    def list_articles(self, account_id: str) -> list[dict]:
        statement = select(udahub.Knowledge).where(udahub.Knowledge.account_id == account_id)
        with self._session() as session:
            return [
                {
                    "article_id": article.article_id,
                    "title": article.title,
                    "content": article.content,
                    "tags": article.tags or "",
                }
                for article in session.scalars(statement)
            ]
