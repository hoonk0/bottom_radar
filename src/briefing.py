"""Scheduled morning briefing — posts the current 5-indicator scores.

Separate from the crisis alert (src/main.py): no cooldown, no state. Meant to run from
cron at 08:00 KST, after the US close, so every value is a final close. At 3+ points the
message gets a banner and the historical "buy today → 1 year later" stats.

Targets: the owner (first TELEGRAM_CHAT_ID) and every allowed bot user, each filtered by
their /settings mode (src/users.py). Extra targets such as a channel can be listed in
TELEGRAM_BRIEF_CHAT_ID (comma-separated); those always get every briefing.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from src.analysis import forward_note_for_level
from src.indicators.score import LEVEL_EMOJI, LEVEL_LABEL_KO
from src.logger import get_logger
from src.pipeline import run_pipeline
from src.telegram import format_status, send_error, send_telegram
from src.users import ALERT_MIN_SCORE, load_allowed, wants_briefing

KST = ZoneInfo("Asia/Seoul")
logger = get_logger()

FOOTER = "_/settings 받기 설정 · /guide 지표 설명_"


def build_title(now: datetime, total) -> str:
    stamp = now.strftime("%m/%d %H:%M")
    if total.total >= ALERT_MIN_SCORE:
        level = f"{LEVEL_EMOJI[total.level]} {LEVEL_LABEL_KO[total.level]} {total.total}점"
        return f"🚨🚨 *아침 지표 브리핑 — {level}* 🚨🚨\n_{stamp} KST, 미국장 마감 기준_"
    return f"🌅 *아침 지표 브리핑* — _{stamp} KST, 미국장 마감 기준_"


def build_banner(total) -> str:
    if total.total < ALERT_MIN_SCORE:
        return ""
    return (
        "━━━━━━━━━━━━━━━\n"
        f"⚠️ *{ALERT_MIN_SCORE}점 이상 — 바닥 신호 구간이에요*\n"
        "━━━━━━━━━━━━━━━"
    )


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    owner = os.environ.get("TELEGRAM_CHAT_ID", "").split(",")[0].strip()
    extra = [c.strip() for c in os.environ.get("TELEGRAM_BRIEF_CHAT_ID", "").split(",") if c.strip()]
    dry_run = os.environ.get("DRY_RUN") == "1"

    try:
        result = run_pipeline()
    except Exception as e:
        logger.exception("pipeline crashed")
        send_error(token, owner, f"briefing pipeline crash: {e}")
        return 1
    if result.total.successful_fetches == 0:
        send_error(token, owner, "briefing: all data sources failed")
        return 2

    score = result.total.total
    users = [c for c in dict.fromkeys([owner, *load_allowed()]) if c]
    chat_ids = [c for c in users if wants_briefing(c, score)] + [c for c in extra if c not in users]
    logger.info("score=%d → briefing to %d of %d users + %d extra", score,
                len(chat_ids) - len([c for c in extra if c not in users]), len(users), len(extra))

    total = result.total
    message = format_status(build_title(datetime.now(KST), total), total, result.snapshots,
                            banner=build_banner(total))
    if score >= ALERT_MIN_SCORE:
        note = forward_note_for_level(total.level)
        if note:
            message += "\n\n" + note
    message += "\n\n" + FOOTER
    logger.info("--- briefing ---\n%s\n----------------", message)
    if dry_run or not token or not chat_ids:
        logger.info("dry run, missing token, or nobody to send to — not sending")
        return 0

    failed = 0
    for cid in chat_ids:
        try:
            send_telegram(token, cid, message)
        except Exception as e:
            failed += 1
            logger.exception("briefing send to %s failed", cid)
            send_error(token, owner, f"briefing send to {cid} failed: {e}")
    return 1 if failed == len(chat_ids) else 0


if __name__ == "__main__":
    sys.exit(main())
