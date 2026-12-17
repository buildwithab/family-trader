"""Momentum-part variants: can a filter or exit rule reduce losses without killing returns?

Test bench (same rules as the live system unless the variant changes them):
- universe: 60-day median turnover >= Rs 3 Cr, price >= Rs 30, 1 year of history
- score: RS = 0.4*3m + 0.2*6m + 0.2*9m + 0.2*12m ; hold top N=10, keep while in top 2N
- rebalance on the first trading day on/after day `rday` of each month; orders fill at next day's open
- prices: panel adj/open/high/low are split-adjusted, close is raw (used only for the Rs 30 price floor)
- costs: buy 0.12% + 0.25% slippage, sell 0.104% + 0.25% slippage; circuit-locked fills are delayed
- idle cash earns 6%/yr (liquid fund); no tax (comparison only)

Usage: python research/momvariants.py [panel|panel_y] > results
"""
import sys, itertools, numpy as np, pandas as pd

PANEL = sys.argv[1] if len(sys.argv) > 1 else "panel"
p = np.load(f"/home/claude/work/{PANEL}.npz")
D = pd.DatetimeIndex(pd.to_datetime(p["dates"]))
S = p["syms"]
A, O, H, L, C, T = (p[k].astype(np.float64) for k in ("adj", "open", "high", "low", "close", "tov"))
for x in (A, O, H, L, C):
    x[~(x > 0)] = np.nan                         # zeros in the raw files are missing prints
O = np.where(np.abs(O / A - 1) > 0.25, np.nan, O)  # opens wildly off the (adjusted) close are bad prints
nd, ns = A.shape
Oa, Ha, La = O, H, L                             # open/high/low in the panel are already split-adjusted; close is raw

def roll(x, n, f, minp):
    return getattr(pd.DataFrame(x).rolling(n, min_periods=minp), f)().values

ret = lambda n: A / np.roll(A, n, axis=0) - 1
R63, R126, R189, R252, R21 = (ret(n) for n in (63, 126, 189, 252, 21))
for r, n in ((R63, 63), (R126, 126), (R189, 189), (R252, 252), (R21, 21)):
    r[:n] = np.nan
RS = 0.4 * R63 + 0.2 * R126 + 0.2 * R189 + 0.2 * R252
dret = np.vstack([np.full((1, ns), np.nan), A[1:] / A[:-1] - 1])
dret[np.abs(dret) > 0.6] = np.nan                                      # data glitches
VOL = roll(dret, 252, "std", 200) * np.sqrt(252)
POS = roll((dret > 0).astype(float) + np.where(np.isnan(dret), np.nan, 0), 252, "mean", 200)   # % up days
MEDTOV = roll(T, 60, "median", 40)
SMA200 = roll(A, 200, "mean", 190)
HI252 = roll(Ha, 252, "max", 240)
HI63, LO63 = roll(Ha, 63, "max", 55), roll(La, 63, "min", 55)
HI250, LO250 = roll(Ha, 250, "max", 240), roll(La, 250, "min", 240)
ELIG = (MEDTOV >= 3e7) & (C >= 30) & ~np.isnan(SMA200) & ~np.isnan(HI252) & ~np.isnan(RS)
breadth = np.nansum((A > SMA200) & ELIG, 1) / np.maximum(ELIG.sum(1), 1)

def zs(x):
    m, s = np.nanmean(x), np.nanstd(x)
    return (x - m) / (s if s > 0 else 1)

def score(t, v):
    e = ELIG[t].copy()
    if v.get("asm"):              # proxy for NSE long-term ASM: extreme price variation
        hl3 = HI63[t] / LO63[t] - 1; hl12 = HI250[t] / LO250[t] - 1
        e &= ~((hl3 > 1.5) | ((R252[t] > 1.0) & (hl12 > 2.0)) | (R21[t] > 0.5))
    if v.get("overext"):          # too far above the 200-day average
        e &= ~(A[t] > v["overext"] * SMA200[t])
    if v.get("hi52"):             # must be near its 52-week high
        e &= A[t] >= v["hi52"] * HI252[t]
    if v.get("maxvol"):
        e &= ~(VOL[t] > v["maxvol"])
    s = v.get("score", "rs")
    if s == "rs":
        x = RS[t].copy()
    elif s == "volnorm":          # RS per unit of volatility
        x = RS[t] / VOL[t]
    elif s == "nse":              # Nifty momentum index style: avg z of 6m/vol and 12m/vol
        x = (zs(R126[t] / VOL[t]) + zs(R252[t] / VOL[t])) / 2
    elif s == "skip1m":           # 12-1 style: ignore the last month
        x = 0.4 * (R63[t] - R21[t]) + 0.2 * R126[t] + 0.2 * R189[t] + 0.2 * R252[t]
    x = np.where(e & ~np.isnan(x), x, np.nan)
    if v.get("fip"):              # among the top 3N by score, prefer smooth climbers (more up days)
        order = np.argsort(-np.nan_to_num(x, nan=-np.inf))
        top = order[: 3 * v["n"]]
        y = np.full(ns, np.nan)
        y[top] = POS[t][top] + (x[top] - np.nanmin(x[top])) * 1e-6
        x = y
    return x


def sim(v, start="2016-01-01", end=None, rday=16):
    n = v.get("n", 10)
    v = {**v, "n": n}
    t0 = D.searchsorted(pd.Timestamp(start)); t1 = len(D) if end is None else D.searchsorted(pd.Timestamp(end), "right")
    cash, pos = 1.0, {}           # pos: sym -> [shares, entry_px, peak]
    pend_buy, pend_sell = {}, set()
    eq = np.empty(t1 - t0); trades = []
    last_m = None
    for k, t in enumerate(range(t0, t1)):
        # 1) execute pending orders at today's open
        for j in list(pend_sell):
            if j not in pos: pend_sell.discard(j); continue
            o = Oa[t, j]
            if np.isnan(o) or (H[t, j] == L[t, j] and dret[t, j] < -0.045): continue   # locked / no price
            sh, ep, _, _ = pos.pop(j); cash += sh * o * (1 - 0.00104 - 0.0025)
            trades.append(o / ep - 1); pend_sell.discard(j)
        if pend_buy:                                         # live re-places unfilled buys for up to 3 days
            budget = cash
            for j, (w, age) in list(pend_buy.items()):
                o = Oa[t, j]
                if np.isnan(o) or (H[t, j] == L[t, j] and dret[t, j] > 0.045):
                    if age >= 2: del pend_buy[j]
                    else: pend_buy[j] = (w, age + 1)
                    continue
                amt = min(w, budget); del pend_buy[j]
                if amt <= 0: continue
                pos[j] = [amt / (o * (1 + 0.0012 + 0.0025)), o, o, o]; cash -= amt; budget -= amt
        # 2) mark to market, stops
        val = cash
        for j, ps in list(pos.items()):
            a = A[t, j]
            if np.isnan(a):
                a = ps[3]                                   # no print today: last known price
            ps[3] = a
            ps[2] = max(ps[2], a)
            val += ps[0] * a
            if v.get("stop") and a < (1 - v["stop"]) * ps[1]: pend_sell.add(j)
            if v.get("trail") and a < (1 - v["trail"]) * ps[2]: pend_sell.add(j)
        cash *= (1 + 0.06) ** (1 / 252)
        eq[k] = val
        # 3) monthly rebalance signal
        m = (D[t].year, D[t].month)
        if m != last_m and D[t].day >= rday and t + 1 < t1:
            last_m = m
            x = score(t, v)
            order = [j for j in np.argsort(-np.nan_to_num(x, nan=-np.inf)) if not np.isnan(x[j])]
            nn = n
            if v.get("breadth") and breadth[t] < v["breadth"]: nn = n // 2
            keep = set(order[: v.get("keep", 2) * nn]); held = [j for j in pos if j in keep and j not in pend_sell]
            tgt = held + [j for j in order[:nn] if j not in held]
            tgt = tgt[:nn]
            pend_buy = {}
            for j in pos:
                if j not in tgt: pend_sell.add(j)
            expo = 1.0
            if v.get("voltarget"):                           # scale exposure by the strategy's own recent volatility
                r = np.diff(np.log(eq[max(0, k - 126):k + 1]))
                rv = r.std() * np.sqrt(252) if len(r) > 60 else v["voltarget"]
                expo = min(1.0, v["voltarget"] / max(rv, 1e-6))
            per = val * expo / max(nn, 1)
            for j in tgt:
                if j not in pos: pend_buy[j] = (per, 0)
    return pd.Series(eq, index=D[t0:t1]), trades


def stats(e, tr=None):
    y = (e.index[-1] - e.index[0]).days / 365.25
    cagr = (e.iloc[-1] / e.iloc[0]) ** (1 / y) - 1
    dd = (e / e.cummax() - 1).min()
    m = e.resample("ME").last().pct_change().dropna()
    r3 = (e.resample("ME").last().pct_change(36).dropna() + 1) ** (1 / 3) - 1
    yr = e.resample("YE").last().pct_change().dropna()
    return dict(cagr=cagr, maxdd=dd, mar=cagr / -dd if dd < 0 else np.nan, vol=m.std() * np.sqrt(12),
                worst_m=m.min(), worst_y=yr.min() if len(yr) else np.nan, r3_min=r3.min() if len(r3) else np.nan,
                r3_med=r3.median() if len(r3) else np.nan, win=np.mean(np.array(tr) > 0) if tr else np.nan)


VARIANTS = {
    "base": {},
    "volnorm": {"score": "volnorm"},
    "nse_style": {"score": "nse"},
    "skip1m": {"score": "skip1m"},
    "fip": {"fip": True},
    "hi52_80": {"hi52": 0.80},
    "hi52_90": {"hi52": 0.90},
    "asm_proxy": {"asm": True},
    "overext_2x": {"overext": 2.0},
    "overext_1.6x": {"overext": 1.6},
    "maxvol_60": {"maxvol": 0.60},
    "stop_15": {"stop": 0.15},
    "stop_25": {"stop": 0.25},
    "trail_20": {"trail": 0.20},
    "trail_30": {"trail": 0.30},
    "breadth_40": {"breadth": 0.40},
    "voltarget_20": {"voltarget": 0.20},
    "voltarget_25": {"voltarget": 0.25},
    "volnorm+asm": {"score": "volnorm", "asm": True},
    "volnorm+hi52_80": {"score": "volnorm", "hi52": 0.80},
    "asm+hi52_80": {"asm": True, "hi52": 0.80},
    "volnorm+asm+hi52_80": {"score": "volnorm", "asm": True, "hi52": 0.80},
    "nse+hi52_80": {"score": "nse", "hi52": 0.80},
    "maxvol_50": {"maxvol": 0.50}, "maxvol_55": {"maxvol": 0.55}, "maxvol_65": {"maxvol": 0.65},
    "maxvol_70": {"maxvol": 0.70}, "maxvol_80": {"maxvol": 0.80},
    "hi52_85": {"hi52": 0.85}, "hi52_95": {"hi52": 0.95},
    "maxvol60+hi52_85": {"maxvol": 0.60, "hi52": 0.85}, "maxvol60+hi52_90": {"maxvol": 0.60, "hi52": 0.90},
    "maxvol60+voltarget20": {"maxvol": 0.60, "voltarget": 0.20},
    "maxvol60_n15": {"maxvol": 0.60, "n": 15}, "base_n15": {"n": 15},
    "maxvol60_keep1": {"maxvol": 0.60, "keep": 1},
}

if __name__ == "__main__":
    start = "2016-01-01" if PANEL == "panel" else "2005-07-01"
    periods = ([("2016-01-01", "2018-12-31"), ("2019-01-01", "2021-12-31"), ("2022-01-01", "2024-12-31"), ("2025-01-01", None)]
               if PANEL == "panel" else [("2005-07-01", "2008-12-31"), ("2009-01-01", "2012-12-31"), ("2013-01-01", "2016-12-30")])
    rows = []
    which = sys.argv[2].split(",") if len(sys.argv) > 2 else list(VARIANTS)
    for name in which:
        v = VARIANTS[name]
        e, tr = sim(v, start)
        st = stats(e, tr); st["name"] = name
        for a, b in periods:                       # each sub-period separately (fresh start)
            ee, _ = sim(v, a, b); st[f"{a[:4]}-{(b or '2026')[:4]}"] = stats(ee)["cagr"]
        for rd in (1, 8, 24):                      # other rebalance days = other "paths"
            ee, _ = sim(v, start, rday=rd); st[f"day{rd}"] = stats(ee)["cagr"]
        rows.append(st)
        print(name, {k: round(x, 3) if isinstance(x, float) else x for k, x in st.items()}, flush=True)
    pd.DataFrame(rows).set_index("name").to_csv(f"/home/claude/work/momvariants_{PANEL}.csv")
