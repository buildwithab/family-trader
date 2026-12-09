"""Old-holdings clean-up, Kite holdings check, monthly report card, tax flags, rough-patch note."""
from __future__ import annotations
import base64, io, logging, re
import numpy as np, pandas as pd
from . import strategies as S
from .portfolio import Order, tick, SLEEVES

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ old holdings (outside the system)
def legacy_orders(L, P, I, D, cfg, policy):
    """Grade the old holdings; with policy 'sell_weak', create SELL orders for the weak ones.
    These are REAL orders even while the system itself is in paper mode."""
    grades = S.legacy_review(P, I, D, L.s.get("legacy") or {})
    out = []
    if policy == "sell_weak":
        pending = {o["sym"] for o in L.s.get("open_orders", []) if o.get("sleeve") == "legacy"}
        buf = cfg["momentum"]["limit_buffer_pct"] / 100
        for g in grades:
            if g["grade"] == "WEAK" and g["sym"] not in pending and g["qty"] > 0:
                out.append(Order(L.m["id"], "legacy", "SELL", g["sym"], int(g["qty"]), tick(g["price"] * (1 - buf), False),
                                 note="weak old holding"))
    return grades, out


# ------------------------------------------------------------------ Kite holdings check
def parse_holdings(b64: str, name: str) -> dict:
    """Kite web/app holdings CSV (Instrument, Qty.) or Console holdings XLSX/CSV (Symbol, Quantity Available ...)."""
    raw = base64.b64decode(b64)
    if name.lower().endswith((".xlsx", ".xls")):
        grid = pd.read_excel(io.BytesIO(raw), header=None, dtype=str)
    else:
        grid = pd.read_csv(io.BytesIO(raw), header=None, dtype=str, sep=None, engine="python", on_bad_lines="skip")
    grid = grid.fillna("")
    hdr = None
    for i in range(min(len(grid), 60)):
        cells = [c.strip().lower() for c in grid.iloc[i]]
        if any(c in ("instrument", "symbol", "tradingsymbol", "trading symbol") for c in cells):
            hdr = i; break
    if hdr is None:
        raise ValueError("couldn't find a Symbol/Instrument column")
    cols = [c.strip().lower() for c in grid.iloc[hdr]]
    df = grid.iloc[hdr + 1:].copy(); df.columns = cols
    sym_col = next(c for c in cols if c in ("instrument", "symbol", "tradingsymbol", "trading symbol"))
    qty_cols = [c for c in cols if c in ("qty.", "qty", "quantity", "net qty", "quantity available", "quantity long term", "t1 quantity", "t1 qty")]
    if not qty_cols:
        raise ValueError("couldn't find a quantity column")
    if "quantity available" in qty_cols:     # Console: available + long-term are separate columns
        qty_cols = [c for c in qty_cols if c in ("quantity available", "quantity long term", "t1 quantity")]
    out = {}
    for _, r in df.iterrows():
        sym = re.sub(r"-(EQ|BE|BZ|SM|ST)$", "", str(r[sym_col]).strip().upper())
        if not sym or not re.match(r"^[A-Z0-9&\-]+$", sym):
            continue
        q = 0
        for c in qty_cols:
            try: q += int(float(str(r[c]).replace(",", "") or 0))
            except ValueError: pass
        if q:
            out[sym] = out.get(sym, 0) + q
    if not out:
        raise ValueError("no holdings rows found")
    return out


def reconcile(L, actual: dict, msgs: list, file_date: str):
    """Make the books match Kite. The system's own positions claim shares first; anything extra is an old holding.
    Paper mode: system positions are imaginary, so everything in Kite is an old holding."""
    live = L.m.get("mode") == "live"
    sysq = {}
    for k in SLEEVES:
        for s, p in L.s["sleeves"][k]["positions"].items():
            sysq[s] = sysq.get(s, 0) + p["qty"]
    old_leg = dict(L.s.get("legacy") or {})
    new_leg, fixes = {}, []
    for s in sorted(set(actual) | set(sysq) | set(old_leg)):
        a = actual.get(s, 0)
        if not live:
            if a: new_leg[s] = a
            continue
        mine = sysq.get(s, 0)
        have = min(a, mine)
        if have < mine:                       # Kite has fewer than the system thinks: undo the missing buys at cost
            short = mine - have
            for k in SLEEVES:
                p = L.s["sleeves"][k]["positions"].get(s)
                if not p or short <= 0: continue
                cut = min(short, p["qty"])
                L.s["sleeves"][k]["cash"] += cut * p["avg"]; p["qty"] -= cut; short -= cut
                if p["qty"] <= 0: del L.s["sleeves"][k]["positions"][s]
                fixes.append(f"{s}: system thought {mine}, Kite has {have} – booked as not bought")
        if a - have > 0:
            new_leg[s] = a - have
    leg_changes = [f"{s} {old_leg.get(s,0)}→{new_leg.get(s,0)}" for s in sorted(set(old_leg) | set(new_leg))
                   if old_leg.get(s, 0) != new_leg.get(s, 0)]
    L.s["legacy"] = new_leg
    L.s["last_holdings_check"] = file_date
    line = f"📎 Kite holdings check ({file_date}): "
    if not fixes and not leg_changes:
        msgs.append(line + "everything matches ✅")
    else:
        msgs.append(line + "fixed the books." + "".join(f"\n- {f}" for f in fixes) +
                    ("\n- old holdings: " + ", ".join(leg_changes) if leg_changes else ""))


# ------------------------------------------------------------------ monthly report card
def report_card(L, nifty: pd.Series, month_key: str) -> dict | None:
    nav = pd.DataFrame(L.s["nav"])
    if nav.empty: return None
    nav["date"] = pd.to_datetime(nav["date"]); nav = nav.drop_duplicates("date", keep="last").set_index("date")
    y, m = map(int, month_key.split("-"))
    start_m = pd.Timestamp(y, m, 1)
    end_m = start_m + pd.offsets.MonthEnd(0)
    inside = nav.loc[:end_m]
    if inside.empty: return None
    before = nav.loc[:start_m - pd.Timedelta(days=1)]
    n_end = inside["nav"].iloc[-1]
    n_start = before["nav"].iloc[-1] if len(before) else nav["nav"].iloc[0]
    d0 = before.index[-1] if len(before) else nav.index[0]
    d1 = inside.index[-1]
    nf = nifty.astype(float)
    nx = lambda d: float(nf.loc[:d].iloc[-1])
    first = nav.index[0]
    ystart = nav.loc[:pd.Timestamp(y, 1, 1) - pd.Timedelta(days=1)]
    yd0, yn0 = (ystart.index[-1], ystart["nav"].iloc[-1]) if len(ystart) else (first, nav["nav"].iloc[0])
    closed = [c for c in L.s.get("closed", []) if str(c["date"])[:7] == month_key and c.get("avg")]
    realised = sum(c["qty"] * (c["exit"] - c["avg"]) for c in closed)
    pos = []
    for k in SLEEVES:
        for s, p in L.s["sleeves"][k]["positions"].items():
            pos.append((s, p.get("last", p["avg"]) / p["avg"] - 1))
    pos.sort(key=lambda x: x[1])
    return {"month": month_key, "ret": n_end / n_start - 1, "nifty": nx(d1) / nx(d0) - 1,
            "ytd": n_end / yn0 - 1, "nifty_ytd": nx(d1) / nx(yd0) - 1,
            "since": n_end / nav["nav"].iloc[0] - 1, "nifty_since": nx(d1) / nx(first) - 1, "start": str(first.date()),
            "realised": realised, "trades": len(closed),
            "best": pos[-3:][::-1] if pos else [], "worst": [x for x in pos[:3] if x[1] < 0]}


def render_report(r) -> str:
    pc = lambda x: f"{x*100:+.1f}%"
    month = pd.Timestamp(r["month"] + "-01").strftime("%B %Y")
    L = [f"\n<b>📊 Report card – {month}</b>",
         f"Month: {pc(r['ret'])} (Nifty {pc(r['nifty'])})",
         f"This year: {pc(r['ytd'])} (Nifty {pc(r['nifty_ytd'])})",
         f"Since start ({r['start']}): {pc(r['since'])} (Nifty {pc(r['nifty_since'])})"]
    if r["trades"]:
        L.append(f"Booked this month: ₹{r['realised']:,.0f} on {r['trades']} sale{'s' if r['trades'] > 1 else ''}")
    if r["best"]:
        L.append("Best: " + ", ".join(f"{s} {pc(g)}" for s, g in r["best"]))
    if r["worst"]:
        L.append("Weakest: " + ", ".join(f"{s} {pc(g)}" for s, g in r["worst"]))
    L.append("<i>Judge it over 2–3 years, not months: momentum has long flat and losing stretches.</i>")
    return "\n".join(L)


# ------------------------------------------------------------------ tax
def one_year_flags(L, orders, close, D) -> list[str]:
    """For each sell of a position 10–12 months old and in profit: how much waiting for the 1-year mark saves,
    and how far the stock could fall before waiting stops being worth it."""
    out = []
    for o in orders:
        if o.kind != "SELL" or o.sleeve == "legacy": continue
        p = L.s["sleeves"][o.sleeve]["positions"].get(o.sym)
        if not p or not p.get("date"): continue
        bought = pd.Timestamp(p["date"]); days = (D - bought).days
        px = float(close.get(o.sym, np.nan))
        if not (300 <= days < 365) or px != px: continue
        gain = o.qty * (px - p["avg"])
        if gain <= 0: continue
        save = 0.075 * gain
        val = o.qty * px
        lt = bought + pd.DateOffset(years=1) + pd.Timedelta(days=1)
        out.append(f"⏳ {o.sym}: held {days} days. Selling on/after {lt:%d %b} makes it long-term (tax 12.5% not 20%): "
                   f"saves ~₹{save:,.0f}. Only worth waiting if it won't fall more than {save / val * 100:.1f}% by then – "
                   f"the system's default is to sell now.")
    return out


def march_ping(L, D, close) -> str | None:
    """Once a year (first run on/after 10 March): optional reminder about the ₹1.25L tax-free long-term gain."""
    if not (D.month == 3 and D.day >= 10) or L.s.get("ltcg_ping") == D.year:
        return None
    L.s["ltcg_ping"] = D.year
    gain = 0.0
    for k in SLEEVES:
        for s, p in L.s["sleeves"][k]["positions"].items():
            if p.get("date") and (D - pd.Timestamp(p["date"])).days > 365:
                px = float(close.get(s, p.get("last", p["avg"])))
                gain += max(0.0, p["qty"] * (px - p["avg"]))
    if gain < 5000:
        return None
    return (f"🧾 Optional, before 31 March: you have ~₹{gain:,.0f} of unbooked long-term gains. Up to ₹1.25L a year is tax-free. "
            "If you want, sell and buy back the same stocks the next day to lock that in (costs ~0.25%). Ignore this if unsure.")


# ------------------------------------------------------------------ rough patch
def rough_patch(L, small_mix: bool) -> str | None:
    nav = [x["nav"] for x in L.s["nav"]]
    if len(nav) < 5: return None
    dd = nav[-1] / max(nav) - 1
    step = int(-dd * 100 // 5) * 5            # 15, 20, 25 ... ; message once per new 5-point step
    seen = L.s.get("dd_step", 0)
    if dd > -0.10: L.s["dd_step"] = 0
    if step < 15 or step <= seen: return None
    L.s["dd_step"] = step
    hist = ("In 18 years of backtests this mix fell 15%+ nine times, as deep as −48% (2008, 2022). Every fall recovered – in 3 months to 2½ years."
            if small_mix else
            "In 18 years of backtests this mix fell 15%+ seven times, as deep as −37% (2008). Every fall recovered – in 5 months to 2½ years.")
    return f"🌧 Down {-dd*100:.0f}% from the peak. {hist} The plan's only job now: keep following the rules. Don't stop, don't add new rules."


# ------------------------------------------------------------------ splits / bonus issues
COMMON = [1.25, 4 / 3, 1.5, 2, 2.5, 3, 4, 5, 6, 10, 20, 25, 50, 100]


def corporate_actions(L, P, D, xprices, msgs):
    """A split or bonus makes the price drop overnight while the number of shares grows by the same factor.
    Our records still hold the old share count, so detect it and rescale (qty up, prices down).
    Stocks: confirmed by the adjusted price history (no real fall); ETFs: a >45% overnight fall is never real."""
    adj = P["adj"]
    prev_rows = adj.loc[:D].index
    if len(prev_rows) < 2: return
    prev = prev_rows[-2]
    for k in SLEEVES:
        for s, p in L.s["sleeves"][k]["positions"].items():
            last = p.get("last")
            now = xprices.get(s) if k == "dual" else float(adj.loc[D].get(s, np.nan))
            if not last or now is None or now != now: continue
            r = now / last
            if r > 0.55: continue
            if k != "dual":
                a0, a1 = float(adj.loc[prev].get(s, np.nan)), float(adj.loc[D].get(s, np.nan))
                if not (a0 == a0 and a1 / a0 > 0.75): continue      # a real fall, not a split
            f = min(COMMON, key=lambda c: abs(c - 1 / r) / c)
            if abs(f - 1 / r) / f > 0.12: continue
            oldq = p["qty"]
            p["qty"] = int(round(oldq * f)); p["avg"] /= f; p["last"] = now
            for key in ("stop", "entry"):
                if p.get(key): p[key] = round(p[key] / f, 2)
            for o in L.s.get("open_orders", []):
                if o["sym"] == s:
                    o["qty"] = int(round(o["qty"] * f))
                    if o.get("price"): o["price"] = round(o["price"] / f, 2)
            msgs.append(f"🔀 {s}: split/bonus detected (×{f:g}). Records updated {oldq} → {p['qty']} shares."
                        + (" Re-set its stop GTT in Kite at the new price (stop ₹{:.2f}).".format(p["stop"]) if k == "vcp" else ""))
