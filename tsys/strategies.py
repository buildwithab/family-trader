"""Signal logic. Mirrors the backtest code exactly (bt/engine.py, bt/minervini.py, bt/freq.py, bt/dualmom.py)."""
from __future__ import annotations
import numpy as np, pandas as pd


def indicators(P: dict, cfg: dict) -> dict:
    a = P["adj"]
    I = {
        "sma50": a.rolling(50, min_periods=45).mean(),
        "sma150": a.rolling(150, min_periods=140).mean(),
        "sma200": a.rolling(200, min_periods=190).mean(),
        "hi252": P["high"].rolling(252, min_periods=240).max(),
        "lo252": P["low"].rolling(252, min_periods=240).min(),
        "medtov": P["tov"].rolling(60, min_periods=40).median(),
        "avgtov50": P["tov"].rolling(50, min_periods=40).mean(),
    }
    m = cfg["momentum"]
    rs = sum(w * (a / a.shift(n) - 1) for n, w in zip(m["lookbacks"], m["weights"]))
    u = cfg["universe"]
    elig = (I["medtov"] >= u["min_median_turnover_rs"]) & (P["close"] >= u["min_price_rs"]) & \
           I["sma200"].notna() & I["hi252"].notna()
    I["elig"] = elig
    I["rs_pct"] = rs.where(elig).rank(axis=1, pct=True) * 100
    dr = a.pct_change(fill_method=None)
    dr = dr.where(dr.abs() < 0.6)                                  # ignore bad prints
    I["vol252"] = dr.rolling(252, min_periods=200).std() * np.sqrt(252)   # yearly volatility
    I["trend_template"] = elig & (
        (a > I["sma150"]) & (a > I["sma200"]) & (I["sma150"] > I["sma200"]) &
        (I["sma200"] > I["sma200"].shift(21)) & (I["sma50"] > I["sma150"]) & (I["sma50"] > I["sma200"]) &
        (a > I["sma50"]) & (a >= 1.30 * I["lo252"]) & (a >= 0.75 * I["hi252"]) & (I["rs_pct"] >= 70))
    return I


# ---------------- momentum ----------------
def momentum_count(sleeve_value: float, cfg: dict) -> int:
    n = cfg["momentum"]["stocks_by_sleeve_size"][0][1]
    for thr, k in cfg["momentum"]["stocks_by_sleeve_size"]:
        if sleeve_value >= thr:
            n = k
    return n


def momentum_targets(I: dict, date, n: int, held: list[str], cfg: dict, avoid=()) -> list[str]:
    """Top-n by relative strength; keep a holding while it stays within the top (keep_multiple*n)."""
    rk = I["rs_pct"].loc[date].dropna()
    mv = cfg["momentum"].get("max_volatility")
    if mv:                                       # skip wild stocks (yearly volatility above the cap); tested 2004-2026
        vol = I["vol252"].loc[date].reindex(rk.index)
        rk = rk[~(vol > mv)]
    rk = rk[~rk.index.isin(list(avoid))].sort_values(ascending=False)
    keep_n = cfg["momentum"]["keep_rank_multiple"] * n
    top_keep = set(rk.index[:keep_n])
    keepers = [s for s in held if s in top_keep]
    new = [s for s in rk.index[:n] if s not in keepers]
    return (keepers + new)[:n]


# ---------------- VCP ----------------
def vcp_setups(P: dict, I: dict, date, cfg: dict, market_ok: bool, avoid=()) -> pd.DataFrame:
    """Stocks forming a tight base inside a Stage-2 uptrend. Buy trigger = 10-day high."""
    if not market_ok:
        return pd.DataFrame(columns=["sym", "trigger", "stop", "risk", "lo10", "rs"])
    v = cfg["vcp"]
    h, l, a, tov = P["high"], P["low"], P["adj"], P["tov"]
    win = slice(None, date)
    h, l, a, tov = h.loc[win].iloc[-70:], l.loc[win].iloc[-70:], a.loc[win].iloc[-70:], tov.loc[win].iloc[-70:]
    hi60, lo60 = h.iloc[-60:].max(), l.iloc[-60:].min()
    hi10, lo10 = h.iloc[-10:].max(), l.iloc[-10:].min()
    last = a.iloc[-1]
    depth = (hi60 - lo60) / hi60
    tight = (hi10 - lo10) / hi10
    dry = tov.iloc[-10:].mean() <= v["volume_dry_up"] * I["avgtov50"].loc[date]
    ok = (depth <= v["base_depth_max"]) & (tight <= v["tight_range_max"]) & \
         ((hi10 - lo10) <= 0.5 * (hi60 - lo60)) & dry & (last >= v["near_high_min"] * hi60) & \
         I["trend_template"].loc[date]
    syms = [s for s in ok[ok].index if s not in set(avoid)]
    rows = []
    for s in syms:
        trig = float(hi10[s])
        stop = min(max(float(lo10[s]) * 0.995, trig * (1 - v["max_stop_pct"])), trig * (1 - v["min_stop_pct"]))
        rows.append(dict(sym=s, trigger=trig, stop=stop, risk=1 - stop / trig, lo10=float(lo10[s]), rs=float(I["rs_pct"].loc[date, s])))
    return pd.DataFrame(rows).sort_values("rs", ascending=False) if rows else \
        pd.DataFrame(columns=["sym", "trigger", "stop", "risk", "lo10", "rs"])


# ---------------- market state ----------------
def month_end_closes(s: pd.Series) -> pd.Series:
    return s.groupby([s.index.year, s.index.month]).last().set_axis(
        s.groupby([s.index.year, s.index.month]).apply(lambda x: x.index[-1]))


def crash_rule_on(nifty: pd.Series, cfg: dict) -> bool:
    """True when Nifty's latest month-end close is below the average of the last N month-end closes."""
    me = month_end_closes(nifty)
    n = cfg["crash_rule"]["sma_months"]
    return bool(me.iloc[-1] < me.iloc[-n:].mean())


def market_filter_ok(nifty: pd.Series, cfg: dict) -> bool:
    n = cfg["market_filter"]["sma_days"]
    return bool(nifty.iloc[-1] > nifty.iloc[-n:].mean())


def dual_momentum_choice(nifty: pd.Series, gold: pd.Series, cfg: dict) -> tuple[str, dict]:
    """Month-end choice: 'equity', 'gold' or 'cash'."""
    sc = {}
    for k, s in [("equity", nifty), ("gold", gold)]:
        me = month_end_closes(s)
        sc[k] = 0.5 * (me.iloc[-1] / me.iloc[-7] - 1) + 0.5 * (me.iloc[-1] / me.iloc[-13] - 1)
    best = max(sc, key=sc.get)
    return (best if sc[best] > cfg["dual_momentum"]["threshold"] else "cash"), sc


def legacy_review(P: dict, I: dict, date, holdings: dict) -> list[dict]:
    """Grade stocks held outside the system with the same yardsticks the system uses.
    STRONG: in the top 30% by relative strength and above its 200-day average (what momentum would buy/keep)
    WEAK:   bottom 40% by relative strength and below its 200-day average (what momentum would never hold)
    OK:     everything in between."""
    out = []
    for sym, qty in (holdings or {}).items():
        a = P["adj"].get(sym)
        if a is None or a.loc[:date].dropna().empty:
            out.append(dict(sym=sym, qty=qty, grade="NO DATA", rs=None, above200=None, price=None)); continue
        px = float(a.loc[:date].dropna().iloc[-1])
        rs = I["rs_pct"].loc[date].get(sym, float("nan"))
        sma = I["sma200"].loc[date].get(sym, float("nan"))
        above = bool(px > sma) if sma == sma else None
        if rs != rs or above is None:
            g = "TOO NEW"
        elif rs >= 70 and above:
            g = "STRONG"
        elif rs < 40 and not above:
            g = "WEAK"
        else:
            g = "OK"
        out.append(dict(sym=sym, qty=qty, grade=g, rs=None if rs != rs else round(float(rs)), above200=above, price=px))
    return out
