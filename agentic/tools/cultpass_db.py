"""Data-access layer for the external CultPass database.

Agents never write SQL or touch the ORM directly; they go through this repository (via the tools),
so the storage can change without touching the agent logic.
"""
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from agentic import settings  # noqa: F401  (also puts the project root on sys.path)
from data.models import cultpass


class DataUnavailable(Exception):
    """The database file is missing, or was not initialised by the setup notebooks."""


def _user_dict(user):
    if user is None:
        return None
    return {
        "user_id": user.user_id,
        "full_name": user.full_name,
        "email": user.email,
        "is_blocked": bool(user.is_blocked),
    }


def _subscription_dict(subscription):
    if subscription is None:
        return None
    return {
        "subscription_id": subscription.subscription_id,
        "status": subscription.status,
        "tier": subscription.tier,
        "monthly_quota": subscription.monthly_quota,
        "started_at": subscription.started_at.isoformat() if subscription.started_at else None,
        "ended_at": subscription.ended_at.isoformat() if subscription.ended_at else None,
    }


class CultPassRepository:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self._engine = None

    def _get_engine(self):
        if self._engine is None:
            if not self.db_path.exists():
                raise DataUnavailable(
                    f"CultPass database not found at {self.db_path}. Run 01_external_db_setup.ipynb first."
                )
            self._engine = create_engine(f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False})
        return self._engine

    def _query(self, read):
        try:
            with Session(self._get_engine()) as session:
                return read(session)
        except SQLAlchemyError as exc:
            raise DataUnavailable(f"CultPass query failed ({exc.__class__.__name__})") from exc

    def get_user(self, user_id: str) -> dict | None:
        return self._query(lambda s: _user_dict(s.get(cultpass.User, user_id)))

    def find_user_by_email(self, email: str) -> dict | None:
        statement = select(cultpass.User).where(func.lower(cultpass.User.email) == email.lower())
        return self._query(lambda s: _user_dict(s.scalars(statement).first()))

    def get_subscription(self, user_id: str) -> dict | None:
        statement = select(cultpass.Subscription).where(cultpass.Subscription.user_id == user_id)
        return self._query(lambda s: _subscription_dict(s.scalars(statement).first()))

    def count_active_reservations(self, user_id: str) -> int:
        statement = (
            select(func.count())
            .select_from(cultpass.Reservation)
            .where(cultpass.Reservation.user_id == user_id, cultpass.Reservation.status == "reserved")
        )
        return self._query(lambda s: s.scalar(statement))

    def list_reservations(self, user_id: str) -> list[dict]:
        statement = (
            select(cultpass.Reservation, cultpass.Experience)
            .join(cultpass.Experience, cultpass.Reservation.experience_id == cultpass.Experience.experience_id)
            .where(cultpass.Reservation.user_id == user_id)
            .order_by(cultpass.Experience.when)
        )

        def read(session):
            return [
                {
                    "reservation_id": reservation.reservation_id,
                    "status": reservation.status,
                    "experience_id": experience.experience_id,
                    "title": experience.title,
                    "location": experience.location,
                    "when": experience.when.isoformat(),
                    "is_premium": bool(experience.is_premium),
                }
                for reservation, experience in session.execute(statement)
            ]

        return self._query(read)
