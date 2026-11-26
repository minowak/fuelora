import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("FUELORA_DATA_DIR") or BASE_DIR / "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("FUELORA_DB_PATH") or DATA_DIR / "fuelora.db")
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = f"sqlite:///{DB_PATH}"

SECRET_KEY_FILE = DATA_DIR / "secret.key"


def _load_secret_key() -> str:
    configured = os.getenv("FUELORA_SECRET_KEY")
    if configured:
        return configured
    if SECRET_KEY_FILE.exists():
        return SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
    import secrets

    key = secrets.token_urlsafe(48)
    SECRET_KEY_FILE.write_text(key, encoding="utf-8")
    try:
        SECRET_KEY_FILE.chmod(0o600)
    except OSError:
        pass
    return key


SECRET_KEY = _load_secret_key()
CURRENCY = os.getenv("FUELORA_CURRENCY") or "PLN"
APP_NAME = "Fuelora"
SESSION_DAYS = 30
