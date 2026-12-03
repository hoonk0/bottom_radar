"""Entry point — run once per cron tick."""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src.analysis import forward_note_for_level
from src.logger import get_logger
from src.pipeline import run_pipeline
from src.state import State, should_notify, update_state
from src.telegram import format_message, send_error, send_telegram


REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = REPO_ROOT / "state.json"
KST = ZoneInfo("Asia/Seoul")

logger = get_logger()


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    # TELEGRAM_CHAT_ID may list several targets, e.g. "@my_channel,123456789".
    chat_ids = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
    # Errors go to a personal chat, never to a channel ("@name" or "-100..." ids).
    personal = [c for c in chat_ids if not c.startswith(("@", "-100"))]
    error_chat_id = os.environ.get("TELEGRAM_ERROR_CHAT_ID") or (personal[0] if personal else "")
    dry_run = os.environ.get("DRY_RUN") == "1"
    today_utc = datetime.now(timezone.utc)
    today_kst = today_utc.astimezone(KST)

    try:
        result = run_pipeline()
    except Exception as e:
        logger.exception("pipeline crashed")
        send_error(token, error_chat_id, f"pipeline crash: {e}\n{traceback.format_exc()[:500]}")
        return 1

    total = result.total
    logger.info(
        "score=%s level=%s strong_sub=%s ok=%d failed=%s",
        total.total, total.level, total.has_strong_sub,
        total.successful_fetches, total.failed_fetches,
    )
    for s in total.subscores:
        logger.info("  %s: value=%s score=%d level=%s err=%s",
                    s.key, s.display, s.score, s.level, s.error)

    # All fetchers failed → error alert.
    if total.successful_fetches == 0:
        logger.error("all fetchers failed")
        send_error(token, error_chat_id,
                   f"All data sources failed: {', '.join(total.failed_fetches)}")
        return 2

    state = State.load(STATE_PATH)
    notify, reason = should_notify(state, total.level, total.has_strong_sub, today=today_utc)
    logger.info("notify decision: %s — %s", notify, reason)

    # Only a confirmed send counts as notified. Otherwise the cooldown would swallow
    # the alert and the next run would not retry it.
    sent = False
    if total.notify and notify:
        message = format_message(total, today_kst, snapshots=result.snapshots,
                                 forward_note=forward_note_for_level(total.level))
        logger.info("--- message preview ---\n%s\n-----------------------", message)
        if dry_run:
            logger.info("DRY_RUN=1 set — skipping telegram send")
        elif not token or not chat_ids:
            logger.warning("missing TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID — skipping send")
        else:
            # Counts as sent if any target got it; retrying would duplicate it for the rest.
            for cid in chat_ids:
                try:
                    send_telegram(token, cid, message)
                    sent = True
                    logger.info("telegram message sent to %s", cid)
                except Exception as e:
                    logger.exception("telegram send to %s failed", cid)
                    send_error(token, error_chat_id, f"telegram send to {cid} failed: {e}")
            if not sent:
                send_error(token, error_chat_id, "telegram send failed everywhere — will retry next run")

    # Partial failures only show up inside an alert message, so on quiet days a
    # broken source would go unnoticed. Report them separately.
    if total.failed_fetches and not sent and not dry_run:
        errors = "\n".join(f"- {s.key}: {s.error}" for s in total.subscores if s.error)
        send_error(token, error_chat_id,
                   f"Some data sources failed (scored as 0):\n{errors}")

    update_state(state, today=today_utc, score=total.total, level=total.level, notified=sent)

    state.save(STATE_PATH)
    logger.info("state saved to %s", STATE_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
