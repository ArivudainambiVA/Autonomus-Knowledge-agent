"""Runtime configuration for the support agents. Every value can be overridden with an environment variable."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]

# Lets `from data.models import ...` work wherever the entry point is started from.
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv(ROOT_DIR / ".env")

CULTPASS_DB_PATH = Path(os.getenv("CULTPASS_DB_PATH", ROOT_DIR / "data" / "external" / "cultpass.db"))
UDAHUB_DB_PATH = Path(os.getenv("UDAHUB_DB_PATH", ROOT_DIR / "data" / "core" / "udahub.db"))
UDAHUB_ACCOUNT_ID = os.getenv("UDAHUB_ACCOUNT_ID", "cultpass")
LOG_DIR = Path(os.getenv("UDAHUB_LOG_DIR", ROOT_DIR / "logs"))

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
KB_CONFIDENCE_THRESHOLD = float(os.getenv("KB_CONFIDENCE_THRESHOLD", "0.5"))
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "8"))
STALE_TICKET_HOURS = 24
