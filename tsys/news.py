"""One or two market headlines per day (titles only), plus a short process reminder.
Sources: Google News RSS (India markets), Economic Times markets RSS as backup. Failures never block the run."""
from __future__ import annotations
import datetime as dt, hashlib, logging, re
import xml.etree.ElementTree as ET

log = logging.getLogger(__name__)
FEEDS = [
    "https://news.google.com/rss/search?q=(sensex+OR+nifty+OR+%22stock+market%22)+india+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
]
REMINDERS = [
    "The system wins through a few big winners a year. Skipping signals after a bad month is how most people miss them.",
    "Most months the right move is to do nothing. That is the system working, not stalling.",
    "A 20–30% fall happened in almost every 10-year window we tested, and every one recovered. The rules are built to survive them.",
    "Judge the system yearly, not daily. A single month tells you almost nothing.",
    "Momentum feels wrong at the moment of buying: these stocks already went up. That discomfort is part of why it works.",
    "Losses are capped by stops and the crash rule; profits are not capped. Keep it that way.",
    "Never add a stock because of a tip. Every holding in this account must come from a rule.",
    "The crash rule is not a prediction. It is insurance against long bear markets like 2008.",
    "Costs and taxes are already in every number we tested. Extra trades outside the system only add to them.",
    "Boring months compound. The Nifty took 7 years to beat its 2008 peak; the system was back in about 2.5.",
    "If a rule feels wrong, write it down and test it, don't override it live.",
    "Adding money regularly matters more than any tweak to the strategy.",
    "Every strategy has years it lags the Nifty. Momentum lagged in 2018–19 and 2025, and then caught up.",
    "Check that your orders were placed, then close the app. Watching prices all day changes nothing.",
    "Diversification across momentum, breakouts and Nifty/Gold is what kept the worst falls near 30–40%, not 70%.",
    "The plan only fails if it is abandoned in the middle of a drawdown.",
]

def _titles(url: str, n: int) -> list[str]:
    import requests
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        t = re.sub(r"\s+-\s+[^-]{2,40}$", "", t)  # drop " - Source" suffix
        if 25 <= len(t) <= 160 and t not in out:
            out.append(t)
        if len(out) >= n:
            break
    return out

def headlines(n: int = 2) -> list[str]:
    for url in FEEDS:
        try:
            t = _titles(url, n)
            if t:
                return t
        except Exception as e:
            log.warning("news feed failed (%s): %s", url[:40], e)
    return []

def reminder(day: dt.date | None = None) -> str:
    day = day or dt.date.today()
    i = int(hashlib.md5(day.isoformat().encode()).hexdigest(), 16) % len(REMINDERS)
    return REMINDERS[i]
