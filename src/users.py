"""Bot users and their briefing preferences, shared by src/bot.py and src/briefing.py.

allowed_users.json  {chat_id: name}   — who the owner has let use the bot
subscriptions.json  {chat_id: mode}   — briefing mode per chat (see MODES)
Both live on the Pi only (gitignored).
"""
from __future__ import annotations

import json
from pathlib import Path

from src.logger import get_logger

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_PATH = ROOT / "allowed_users.json"
SUBSCRIPTIONS_PATH = ROOT / "subscriptions.json"

logger = get_logger()

DAILY = "daily"   # every morning briefing
ALERT = "alert"   # only mornings where the total score is >= ALERT_MIN_SCORE
OFF = "off"       # no briefings
DEFAULT_MODE = DAILY
ALERT_MIN_SCORE = 3

MODES = {
    DAILY: "아침마다 받기 (08:00)",
    ALERT: f"{ALERT_MIN_SCORE}점 이상일 때만 받기 (08:00)",
    OFF: "브리핑 끄기",
}


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except Exception:
        logger.exception("could not read %s", path)
        return {}


def _save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def load_allowed() -> dict:
    return _load(ALLOWED_PATH)


def save_allowed(allowed: dict) -> None:
    _save(ALLOWED_PATH, allowed)


def get_mode(chat_id: str) -> str:
    mode = _load(SUBSCRIPTIONS_PATH).get(str(chat_id), DEFAULT_MODE)
    return mode if mode in MODES else DEFAULT_MODE


def set_mode(chat_id: str, mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode}")
    subs = _load(SUBSCRIPTIONS_PATH)
    subs[str(chat_id)] = mode
    _save(SUBSCRIPTIONS_PATH, subs)


def wants_briefing(chat_id: str, total_score: int) -> bool:
    mode = get_mode(chat_id)
    if mode == DAILY:
        return True
    if mode == ALERT:
        return total_score >= ALERT_MIN_SCORE
    return False
