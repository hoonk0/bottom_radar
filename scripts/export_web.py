"""Export daily score + index history for the web dashboard (web/index.html).

Replays the live scoring rules on every trading day since 2008 (src.analysis.daily_scores)
and writes web/data.js. Read-only towards the rest of the project: no state, no Telegram.

    python -m scripts.export_web

Days missing an indicator (CNN F&G before 2021, AAII weeks nobody entered) are scored
from the remaining indicators and scaled to 15 points.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.analysis import AAII_MAX_CARRY, INDICATOR_ORDER, build_indicator_series, daily_scores, fetch_all  # noqa: E402
from src.fetchers.seibro import fetch_us_stock_flows  # noqa: E402
from src.indicators import score as score_mod  # noqa: E402

OUT_PATH = ROOT / "web" / "data.js"
START = "2008-01-01"
INDEXES = {"gspc": "^GSPC", "ixic": "^IXIC"}  # S&P 500, Nasdaq Composite
RAW_DECIMALS = {"vix": 2, "rsi": 1, "drawdown": 4, "fear_greed": 0, "aaii": 4}


def _clean(series: pd.Series, decimals: int | None = None) -> list:
    """JSON-safe list: NaN → None, optional rounding."""
    out = []
    for v in series.tolist():
        if pd.isna(v):
            out.append(None)
        elif decimals is None:
            out.append(int(v))
        else:
            out.append(round(float(v), decimals))
    return out


def build() -> dict:
    data = fetch_all(2008, datetime.now().year, log=lambda *_: None)
    scores = daily_scores(data, start=START)
    idx = scores.index

    # Days missing an indicator (F&G before 2021, AAII gaps) are scaled to 15 points
    # from the indicators that do have data.
    present = scores.notna().sum(axis=1)
    has_all = present == len(INDICATOR_ORDER)
    total = (scores.sum(axis=1) * score_mod.MAX_SCORE / (present * 3)).round().astype(int)
    strong = (scores == 3).any(axis=1)
    levels = [score_mod.determine_level(t, s) for t, s in zip(total, strong)]

    # Raw indicator values on the same days (AAII is weekly → carry the latest survey).
    series = build_indicator_series(data)
    raw = {}
    for key in INDICATOR_ORDER:
        s = series[key]
        if s.empty:
            raw[key] = [None] * len(idx)
            continue
        if key == "aaii":
            s = s.reindex(s.index.union(idx)).ffill(limit=AAII_MAX_CARRY)
        raw[key] = _clean(s.reindex(idx), RAW_DECIMALS[key])

    indexes = {}
    for key, ticker in INDEXES.items():
        h = yf.Ticker(ticker).history(start="2007-12-01", auto_adjust=False)["Close"].dropna()
        h.index = pd.DatetimeIndex(h.index.tz_localize(None)).normalize()
        indexes[key] = _clean(h.reindex(idx), 2)

    # Korean retail flows into US stocks ($M). Settlement dates follow the Korean
    # calendar, so each one is booked on the next US trading day at or after it.
    # Optional: the dashboard simply drops the chart if SEIBro is unreachable.
    flows = {}
    try:
        f = fetch_us_stock_flows()
        pos = idx.searchsorted(f.index)
        f = f[pos < len(idx)].groupby(pos[pos < len(idx)]).sum()
        for col in ("buy", "sell"):
            s = pd.Series(float("nan"), index=range(len(idx)))
            s.loc[f.index] = f[col].values / 1e6
            flows[f"kr_{col}"] = _clean(s, 1)
    except Exception as e:
        print(f"SEIBro flows skipped: {e}", file=sys.stderr)

    aaii = data["aaii"]
    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "max_score": score_mod.MAX_SCORE,
        "aaii_as_of": aaii.index[-1].strftime("%Y-%m-%d") if len(aaii) else None,
        "dates": [d.strftime("%Y-%m-%d") for d in idx],
        "total": total.tolist(),
        "level": levels,
        "five": [bool(b) for b in has_all],
        "sub": {k: _clean(scores[k]) for k in INDICATOR_ORDER},
        "raw": raw,
        **indexes,
        **flows,
    }


def main() -> int:
    payload = build()
    OUT_PATH.parent.mkdir(exist_ok=True)
    OUT_PATH.write_text(
        "window.RADAR_DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n"
    )
    print(f"{OUT_PATH}: {len(payload['dates'])} days "
          f"({payload['dates'][0]} → {payload['dates'][-1]}), "
          f"{OUT_PATH.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
