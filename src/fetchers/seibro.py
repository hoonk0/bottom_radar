"""Korean retail ("서학개미") buying and selling of US stocks, from KSD SEIBro.

SEIBro publishes the daily settlement amount of overseas stock trades made through
Korean brokers, split into buys and sells (USD). Dates are settlement dates in Korea,
so they trail the US trade date by a day or two. Data starts in 2011.
Web dashboard only — not part of the score.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

import pandas as pd
import requests

URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
REFERER = ("https://seibro.or.kr/websquare/control.jsp"
           "?w2xPath=/IPORTAL/user/ovsSec/BIP_CNTS10012V.xml&menuNo=920")
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# S_TYPE 1 = settlement count/amount, S_TYPE2 1 = stocks, GIGAN 1 = daily.
BODY = (
    '<reqParam action="getNationsSettlementList" '
    'task="ksd.safe.bip.cnts.OvsSec.process.OvsSecIsinPTask">'
    '<PG_START value="1"/><PG_END value="100000"/>'
    '<ic_start value="{start}"/><ic_end value="{end}"/>'
    '<S_TYPE value="1"/><S_TYPE2 value="1"/><GIGAN value="1"/><S_COUNTRY value="US"/>'
    "</reqParam>"
)
# AA2 = buy amount, AA4 = sell amount (AA1/AA3 are trade counts).
ROW = re.compile(r'GIGAN value="(\d{8})".*?AA2 value="([\d.]+)".*?AA4 value="([\d.]+)"')


def fetch_us_stock_flows(start: str = "20110101", end: Optional[str] = None) -> pd.DataFrame:
    """Daily buy/sell settlement amounts (USD) for US stocks, indexed by date."""
    end = end or datetime.now().strftime("%Y%m%d")
    r = requests.post(
        URL,
        data=BODY.format(start=start, end=end).encode(),
        headers={"User-Agent": UA, "Referer": REFERER,
                 "Content-Type": "application/xml; charset=UTF-8"},
        timeout=120,
    )
    r.raise_for_status()
    rows = ROW.findall(r.text)
    if not rows:
        raise RuntimeError("SEIBro returned no rows")
    df = pd.DataFrame(rows, columns=["date", "buy", "sell"])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    return df.set_index("date").astype(float).sort_index()
