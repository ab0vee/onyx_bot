import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Config:
    token: str
    admin_ids: tuple[int, ...]
    db_path: Path

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        token = os.getenv("BOT_TOKEN", "").strip()
        if not token:
            raise ValueError("Укажите BOT_TOKEN в .env.")
        values = os.getenv("ADMIN_IDS", "").split(",")
        try:
            admin_ids = tuple(dict.fromkeys(int(v.strip()) for v in values if v.strip()))
        except ValueError:
            raise ValueError("ADMIN_IDS должен содержать числовые Telegram ID через запятую.") from None
        if any(admin_id <= 0 for admin_id in admin_ids):
            raise ValueError("В ADMIN_IDS укажите ID личных аккаунтов Telegram.")
        return cls(token, admin_ids, ROOT / os.getenv("DB_PATH", "data/onyx.sqlite3"))
