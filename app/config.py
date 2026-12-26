"""Конфигурация из переменных окружения (Timeweb App Platform → Переменные)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


# --- Telegram ---
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "").strip()
TG_BOT_USERNAME = os.getenv("TG_BOT_USERNAME", "voschatwatcher_bot").strip().lstrip("@")
TG_CHAT_ID = _int("TG_CHAT_ID", -1005624484713)
TG_ADMIN_IDS = [int(x) for x in os.getenv("TG_ADMIN_IDS", "").replace(" ", "").split(",") if x.strip().isdigit()]
TG_WEBHOOK_SECRET = os.getenv("TG_WEBHOOK_SECRET", "yato-webhook-secret").strip()
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://ya-to.site").rstrip("/")
# ID темы форума "[SENSORS]: МАТРИЦА" (0 = не использовать)
TG_TOPIC_SENSORS = _int("TG_TOPIC_SENSORS", 0)
# ID темы "ОТЧЁТЫ"
TG_TOPIC_REPORTS = _int("TG_TOPIC_REPORTS", 0)
TG_TOPIC_CORE = _int("TG_TOPIC_CORE", 0)

# --- Админка ---
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "change-me-now")
ADMIN_COOKIE_NAME = "yato_admin"
ADMIN_COOKIE_MAX_AGE = 60 * 60 * 24 * 7

# --- БД ---
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'yato.db'}")

# --- LLM (Timeweb AI Gateway, OpenAI-совместимый) ---
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.timeweb.ai/v1").strip()
AI_MODEL = os.getenv("AI_MODEL", "timeweb/deepseek-v4.1-flash").strip()
AI_MODEL_EXPRESS = os.getenv("AI_MODEL_EXPRESS", AI_MODEL).strip()
AI_MODEL_BOT = os.getenv("AI_MODEL_BOT", AI_MODEL_EXPRESS).strip()

TIMEZONE = os.getenv("TZ", "Europe/Moscow")
