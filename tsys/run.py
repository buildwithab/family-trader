"""Daily evening run: data -> checks -> fills -> signals -> orders -> messages -> save.

python -m tsys.run                 # live (Yahoo data), sends Telegram/email if secrets are set
python -m tsys.run --offline 2026-11-27 --dry-run   # test on the backtest panel as of a date
"""
from __future__ import annotations
import argparse, json, logging, math, os, sys
import numpy as np, pandas as pd, yaml

from . import strategies as S
from .data import YahooProvider, PanelProvider, health_check
from .portfolio import Ledger, Order, tick, SLEEVES
from . import notify, news as NEWS, hub as HUB, extras as X

log = logging.getLogger("tsys")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_cfg():
    with open(os.path.join(ROOT, "config/strategy.yaml")) as f:
        cfg = yaml.safe_load(f)
    with open(os.path.join(ROOT, "config/members.yaml")) as f:
        mem = yaml.safe_load(f)
    return cfg, mem


def next_weekday(d: pd.Timestamp) -> pd.Timestamp:
    d = d + pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d += pd.Timedelta(days=1)
    return d


def target_weights(profile: dict, crash: bool, vcp_too_small: bool, cfg, total: float = None) -> dict:
    src = profile
    if total is not None and profile.get("small") and total < profile.get("small_below_rs", 0):
        src = profile["small"]                      # small accounts: no VCP, more momentum
    w = {"momentum": src["momentum"], "vcp": src["vcp"], "dual": src["dual_momentum"]}
    if crash:
        cut = w["momentum"] * cfg["crash_rule"]["momentum_cut"]
        w["momentum"] -= cut; w["dual"] += cut
    if vcp_too_small:
        w["dual"] += w["vcp"]; w["vcp"] = 0.0
    return w


# ---------------------------------------------------------------- fills from today's bar
def settle(L: Ledger, P: dict, D, cfg, msgs: list):
    o, h, l = (P[k].loc[D] for k in ("open", "high", "low"))
    still = []
    for od in L.s.get("open_orders", []):
        sym, kind, sl = od["sym"], od["kind"], od["sleeve"]
        op, hi, lo = (float(x.get(sym, np.nan)) if sym in x.index else np.nan for x in (o, h, l))
        if np.isnan(op) and sl == "dual" and od.get("price"):
            if kind == "BUY": L.fill_buy(sl, sym, od["qty"], od["price"], str(D.date()))
            elif sym in L.s["sleeves"][sl]["positions"]: L.fill_sell(sl, sym, od["qty"], od["price"], str(D.date()), od.get("note", ""))
            continue
        if np.isnan(op):
            od["age"] = od.get("age", 0) + 1
            if od["age"] <= 3: still.append(od)
            continue
        if kind == "BUY":
            if lo <= od["price"]:
                L.fill_buy(sl, sym, od["qty"], min(op, od["price"]), str(D.date()))
            else:
                od["age"] = od.get("age", 0) + 1
                msgs.append(f"⚠️ BUY {sym} probably not filled (limit {od['price']}). Re-place it or reply skip.")
                if od["age"] < 3: still.append(od)
        elif kind == "SELL" and sl == "legacy":
            px = od.get("price")
            if px is None or hi >= px:
                fill = op if px is None else max(op, px)
                qty = min(od["qty"], int(L.s.get("legacy", {}).get(sym, od["qty"])))
                cash = qty * fill * (1 - 0.00104) - 15.93
                L.s.setdefault("legacy", {})[sym] = L.s["legacy"].get(sym, qty) - qty
                if L.s["legacy"][sym] <= 0: L.s["legacy"].pop(sym)
                L.s.setdefault("closed", []).append({"sleeve": "legacy", "sym": sym, "qty": qty, "exit": fill, "avg": None,
                                                     "date": str(D.date()), "reason": od.get("note", "")})
                if L.m.get("mode") == "live":
                    L.s.setdefault("deploy_queue", []).append({"due": str(D.date()), "amount": cash, "src": f"sold {sym}"})
                    msgs.append(f"🧹 Old holding {sym} sold (~₹{cash:,.0f}); the money joins the system below.")
                else:
                    msgs.append(f"🧹 Old holding {sym} sold (~₹{cash:,.0f}). Leave the cash in the account: it's part of the ₹1L start.")
            else:
                od["age"] = od.get("age", 0) + 1
                msgs.append(f"⚠️ Old holding SELL {sym} probably not filled (limit {px}). Re-place it.")
                if od["age"] < 5: still.append(od)
        elif kind == "SELL":
            if sym not in L.s["sleeves"][sl]["positions"]:
                continue
            px = od.get("price")
            if px is None or hi >= px:
                L.fill_sell(sl, sym, od["qty"], op if px is None else max(op, px), str(D.date()), od.get("note", ""))
            else:
                od["age"] = od.get("age", 0) + 1
                msgs.append(f"⚠️ SELL {sym} probably not filled (limit {px}). Re-place it.")
                still.append(od)
        elif kind == "GTT_BUY":
            v = cfg["vcp"]
            if op > od["price"] * (1 + v["max_gap_above_pivot"]):
                msgs.append(f"VCP {sym}: opened too far above trigger – delete the buy GTT if it hasn't filled.")
            elif hi >= od["price"]:
                fill = max(op, od["price"])
                stop = min(max(od["stop_ref"] * 0.995, fill * (1 - v["max_stop_pct"])), fill * (1 - v["min_stop_pct"]))
                L.fill_buy("vcp", sym, od["qty"], fill, str(D.date()), stop=round(stop, 2),
                           risk=1 - stop / fill, entry=fill)
                if lo <= stop:
                    L.fill_sell("vcp", sym, od["qty"], stop, str(D.date()), "stop same day")
                    msgs.append(f"VCP {sym}: bought ~₹{fill:.2f} and stopped out same day at ₹{stop:.2f}.")
                else:
                    msgs.append(f"✅ VCP {sym}: buy GTT triggered ~₹{fill:.2f}. SET STOP GTT now (below).")
                    L.s.setdefault("todo", []).append(Order(L.m["id"], "vcp", "GTT_STOP", sym, od["qty"],
                        price=tick(stop, False), note="new position").__dict__)
            else:
                msgs.append(f"VCP {sym}: not triggered today – DELETE this buy GTT in Kite.")
    L.s["open_orders"] = still
    # VCP stops (assumes the stop GTT is in place)
    for sym, p in list(L.s["sleeves"]["vcp"]["positions"].items()):
        op, lo = float(o.get(sym, np.nan)), float(l.get(sym, np.nan))
        if np.isnan(op):
            continue
        if op <= p["stop"]:
            L.fill_sell("vcp", sym, p["qty"], op, str(D.date()), "stop gap"); msgs.append(f"🛑 VCP {sym}: stop hit at open (~₹{op:.2f}).")
        elif lo <= p["stop"]:
            L.fill_sell("vcp", sym, p["qty"], p["stop"], str(D.date()), "stop"); msgs.append(f"🛑 VCP {sym}: stop hit at ₹{p['stop']:.2f}.")


# ---------------------------------------------------------------- monthly / rebalance
def monthly(L: Ledger, P, I, D, nifty, gold, cfg, profile, xprices, orders, msgs, rebalance_all: bool,
            month_end: bool = True, swap_momentum: bool = True):
    """month_end: crash rule + Nifty/Gold choice (last trading day of the month).
    swap_momentum: replace momentum stocks (first trading day on/after the 16th - tested best, see research/timing.py)."""
    m = L.m
    crash = L.s["crash_mode"]
    if month_end:
        crash = S.crash_rule_on(nifty, cfg)
        if crash != L.s["crash_mode"]:
            msgs.append(("🔻 CRASH RULE ON: Nifty below its 10-month average. Half of the momentum money moves to the Nifty/Gold part."
                         if crash else "🟢 Crash rule OFF: Nifty back above its 10-month average. Momentum money restored."))
            rebalance_all = True
            swap_momentum = True                    # money moved: re-pick the right number of stocks now
        L.s["crash_mode"] = crash
    close = P["adj"].loc[D]
    prices = {**close.dropna().to_dict(), **xprices}
    val = L.value(prices)
    vcp_small = val["total"] * profile["vcp"] < cfg["vcp"]["min_sleeve_rs"]
    w = target_weights(profile, crash, vcp_small, cfg, val["total"])
    # Breakout (VCP) stocks are only sold on their own exit signals, so money locked in them can't move.
    tgt = {k: w[k] * val["total"] for k in SLEEVES}
    locked = val["vcp"] - max(L.s["sleeves"]["vcp"]["cash"], 0)
    if tgt["vcp"] < locked:
        rest, wm, wd = val["total"] - locked, w["momentum"], w["dual"]
        tgt = {"vcp": locked, "momentum": rest * wm / ((wm + wd) or 1), "dual": rest * wd / ((wm + wd) or 1)}
    if any(abs(val[k] - tgt[k]) / max(val["total"], 1) > 0.08 for k in SLEEVES):
        rebalance_all = True                        # parts drifted >8 points from target (or the mix changed)
    if L.s.pop("pending_deploy", False):
        rebalance_all = True
    if rebalance_all:
        # bookkeeping transfer between sleeves so each sleeve's value matches its (feasible) target
        for k in SLEEVES:
            L.s["sleeves"][k]["cash"] += tgt[k] - val[k]
        val = L.value(prices)
        rebalance_all = True
    # ---- momentum
    sl = L.s["sleeves"]["momentum"]
    V = val["momentum"]
    n = S.momentum_count(V, cfg)
    held = list(sl["positions"])
    if swap_momentum:
        tg = S.momentum_targets(I, D, n, held, cfg, avoid=m.get("avoid_symbols", [])) if V > 0 else []
    else:
        tg = held                                   # month-end: only resize existing momentum stocks if needed
    buf = cfg["momentum"]["limit_buffer_pct"] / 100
    per = V / (len(tg) if not swap_momentum and tg else n) if (n or tg) else 0   # resize-only: split over what is held
    # Orders are sized within the money actually available: sleeve cash + what today's sells bring in
    # (at their limit price, the worst case). Kept winners can be overweight, so new buys are scaled down to fit.
    budget = sl["cash"]
    buys = []
    for s in held:
        p = sl["positions"][s]
        c = float(close.get(s, np.nan))
        if c != c:                                   # no price today (suspended / missing data)
            if s not in tg:
                orders.append(Order(m["id"], "momentum", "SELL", s, p["qty"], None, note="dropped from top (no price today – sell at market if it trades)"))
                msgs.append(f"⚠️ {s}: no price today (suspended?). Its money isn't counted until it actually sells.")
            continue
        if s not in tg:
            lp = tick(c * (1 - buf), False)
            orders.append(Order(m["id"], "momentum", "SELL", s, p["qty"], lp, note="dropped from top"))
            budget += p["qty"] * lp * (1 - 0.00104) - 15.93
        elif rebalance_all:
            cur = p["qty"] * c
            if cur - per > 0.1 * per:
                q = int((cur - per) // c)
                if q > 0:
                    lp = tick(c * (1 - buf), False)
                    orders.append(Order(m["id"], "momentum", "SELL", s, q, lp, note="trim"))
                    budget += q * lp * (1 - 0.00104) - 15.93
            elif per - cur > 0.1 * per:
                px = tick(c * (1 + buf), True)
                q = int((per - cur) // px)
                if q > 0: buys.append([s, q, px, "top-up"])
    for s in tg:
        if s in held: continue
        c = float(close.get(s, np.nan))
        if c != c: continue
        px = tick(c * (1 + buf), True)
        q = int(per // px)
        if q >= 1:
            buys.append([s, q, px, "new"])
        else:
            msgs.append(f"Momentum: {s} costs more than one slot (₹{per:,.0f}); skipped.")
    need = sum(q * px * 1.0012 for _, q, px, _ in buys)
    scale = min(1.0, max(budget, 0) / need) if need > 0 else 1.0
    for s, q, px, note in buys:
        q2 = int(q * scale)
        if q2 >= 1:
            orders.append(Order(m["id"], "momentum", "BUY", s, q2, px, note=note))
        elif note == "new":
            msgs.append(f"Momentum: not enough cash for {s} today; it's picked up at the next rebalance.")
    # ---- dual momentum
    if not month_end and not rebalance_all:
        return {"crash": crash, "dual_choice": L.s.get("dual_choice"), "dual_scores": {}, "weights": w, "momentum_n": n, "legacy": []}
    choice, sc = S.dual_momentum_choice(nifty, gold, cfg) if month_end or not L.s.get("dual_choice") else (L.s["dual_choice"], {})
    inst = {**cfg["dual_momentum"]["default_instruments"], **m.get("instruments", {})}
    want = inst[choice]
    dsl = L.s["sleeves"]["dual"]
    for s, p in list(dsl["positions"].items()):
        if s != want:
            orders.append(Order(m["id"], "dual", "SELL", s, p["qty"], tick(prices[s] * (1 - buf), False), note=f"switch to {choice}"))
    if want in prices and not np.isnan(prices[want]):
        cur = dsl["positions"].get(want, {}).get("qty", 0) * prices[want]
        need = val["dual"] - cur
        if want not in dsl["positions"] or (rebalance_all and abs(need) > 0.05 * max(val["dual"], 1)):
            px = tick(prices[want] * (1 + buf if need > 0 else 1 - buf), need > 0)
            q = int(abs(need) // px)
            if q > 0:
                orders.append(Order(m["id"], "dual", "BUY" if need > 0 else "SELL", want, q, px, note=f"Nifty/Gold → {choice}"))
    else:
        msgs.append(f"⚠️ No price for {want}; dual-momentum order skipped.")
    L.s["dual_choice"] = choice
    return {"crash": crash, "dual_choice": choice, "dual_scores": sc, "weights": w, "momentum_n": n, "legacy": []}


# ---------------------------------------------------------------- VCP daily
def vcp_daily(L: Ledger, P, I, D, nifty, cfg, orders, msgs):
    v = cfg["vcp"]; m = L.m
    sl = L.s["sleeves"]["vcp"]
    close = P["adj"].loc[D]
    # exits: close below 50-day average -> sell at tomorrow's open; breakeven stop moves
    for s, p in sl["positions"].items():
        c = float(close.get(s, np.nan))
        if np.isnan(c): continue
        if c < float(I["sma50"].loc[D, s]):
            orders.append(Order(m["id"], "vcp", "SELL", s, p["qty"], None, note="closed below 50-day avg – sell at open, then DELETE its stop GTT"))
        elif c >= p["entry"] * (1 + v["breakeven_at_r"] * p["risk"]) and p["stop"] < p["entry"]:
            p["stop"] = round(p["entry"] * 1.005, 2)
            orders.append(Order(m["id"], "vcp", "MODIFY_STOP", s, p["qty"], tick(p["stop"], False), note="raise stop to breakeven"))
    # new setups
    val = L.value(close.dropna().to_dict())["vcp"]
    if val < v["min_sleeve_rs"] * 0.5:
        return
    slots = v["max_positions"] - len(sl["positions"])
    if slots <= 0: return
    setups = S.vcp_setups(P, I, D, cfg, S.market_filter_ok(nifty, cfg), avoid=m.get("avoid_symbols", []))
    cash = sl["cash"]
    for _, r in setups.iterrows():
        if slots <= 0: break
        if r.sym in sl["positions"]: continue
        trig = tick(r.trigger, True)
        size = min(val * v["risk_per_trade"] / r.risk, val * v["max_position"], cash)
        q = int(size // (trig * 1.01))
        if q < 1: continue
        orders.append(Order(m["id"], "vcp", "GTT_BUY", r.sym, q, trig, stop=tick(r.stop, False), stop_ref=float(r.lo10),
                            note=f"limit ₹{tick(trig*1.01, True)}; valid for tomorrow only"))
        cash -= q * trig; slots -= 1


# ---------------------------------------------------------------- main
def run(provider, today=None, dry_run=True, only=None, xprices_override=None, save=True):
    cfg, mem = load_cfg()
    P = provider.stocks()
    if today is None and isinstance(provider, YahooProvider):
        # Never use an unfinished trading day: before 16:30 IST, drop today's partial bar.
        now = pd.Timestamp.now(tz="Asia/Kolkata")
        if now.hour * 60 + now.minute < 16 * 60 + 30:
            today = (now.normalize() - pd.Timedelta(days=1)).tz_localize(None)
            P = {k: v.loc[:today] for k, v in P.items()}
            today = P["adj"].index[-1]
            log.info("before market close: using last completed day %s", today.date())
    D = P["adj"].index[-1] if today is None else pd.Timestamp(today)
    P = {k: v.loc[:D] for k, v in P.items()}
    problems = health_check(P)
    nifty = provider.series(cfg["dual_momentum"]["equity_index"]).loc[:D]
    gold = provider.series(cfg["dual_momentum"]["gold_symbol"]).loc[:D]
    if nifty.index[-1] < D - pd.Timedelta(days=4):
        problems.append(f"Nifty data stale ({nifty.index[-1].date()})")
    I = S.indicators(P, cfg)
    inst = set(cfg["dual_momentum"]["default_instruments"].values())
    for m in mem["members"]:
        inst |= set((m.get("instruments") or {}).values())
    xprices = xprices_override if xprices_override is not None else provider.etf_prices(sorted(inst), D)
    xprices = {k: v for k, v in xprices.items() if v == v}
    is_me = next_weekday(D).month != D.month
    heads = NEWS.headlines(2) if isinstance(provider, YahooProvider) else []
    tip = NEWS.reminder(D.date())
    report = {"date": str(D.date()), "problems": problems, "members": {}}
    online = isinstance(provider, YahooProvider) and not dry_run
    inbox = HUB.inbox() if online else {}
    tg_deposits = inbox.get("deposits", [])                   # money recorded with /add in Telegram
    tg_holdings = inbox.get("holdings", {})                   # Kite holdings files sent to the bot
    snaps = []
    log.info("data date %s, %d stocks, problems: %s", D.date(), P['adj'].shape[1], problems or 'none')
    for m in mem["members"]:
        if not m.get("active") or (only and m["id"] != only): continue
        L = Ledger(m, os.path.join(ROOT, "state", f"{m['id']}.json"))
        profile = mem["profiles"][m["profile"]]
        msgs, orders, info, legacy, rcard = [], [], None, [], None
        if "legacy" not in L.s:
            L.s["legacy"] = {k: int(v) for k, v in (m.get("legacy_holdings") or {}).items()}
        m = {**m, "deposits": list(m.get("deposits") or []) +
             [{"date": d["date"], "amount": d["amount"], "spread_months": d.get("spread_months", 1)}
              for d in tg_deposits if d.get("member") == m["id"]]}
        if L.s.get("last_run") == str(D.date()) and os.environ.get("RUN_EVENT") == "schedule":
            log.info("%s already done for %s (started earlier by hand); scheduled run stands down", m["id"], D.date())
            continue
        if L.s.get("last_run") == str(D.date()):   # already processed this trading day: never process twice
            body = L.s.get("last_text") or "Today's signals were already sent earlier (nothing new). This is a delivery test."
            notify.deliver(m, "🔁 Re-send for " + str(D.date()) + "\n\n" + body,
                           dry_run=dry_run or not (m.get("telegram_chat_id") or m.get("email")))
            continue
        key = None
        if problems:
            msgs.append("❗ DATA PROBLEM – no new signals today:\n- " + "\n- ".join(problems))
        else:
            if L.s["units"] == 0:
                close = P["adj"].loc[D]
                w0 = target_weights(profile, False, float(m["start_capital_rs"]) * profile["vcp"] < cfg["vcp"]["min_sleeve_rs"],
                                    cfg, float(m["start_capital_rs"]))
                L.deposit(float(m["start_capital_rs"]), str(D.date()), close.dropna().to_dict(), w0)
            X.corporate_actions(L, P, D, xprices, msgs)
            settle(L, P, D, cfg, msgs)
            hf = tg_holdings.get(m["id"])
            if hf and hf.get("at") != L.s.get("holdings_file_at"):
                L.s["holdings_file_at"] = hf.get("at")
                try:
                    X.reconcile(L, X.parse_holdings(hf["b64"], hf.get("name", "holdings.csv")), msgs, hf.get("date", str(D.date())))
                except Exception as e:
                    msgs.append(f"⚠️ Couldn't read the Kite holdings file ({e}). Send the CSV from Kite → Holdings → Download.")
            # ---- money added / withdrawn (config: members[].deposits)
            done = set(L.s.setdefault("applied_deposits", []))
            for dp in m.get("deposits") or []:
                k = f"{dp['date']}|{dp['amount']}"
                if k in done or pd.Timestamp(dp["date"]) > D:
                    continue
                parts = int(dp.get("spread_months", 1) or 1)
                amt = float(dp["amount"])
                for i in range(parts):
                    L.s.setdefault("deploy_queue", []).append({"due": str((D + pd.DateOffset(months=i)).date()) if i else str(D.date()),
                                                                "amount": amt / parts})
                L.s["applied_deposits"].append(k)
            queue, keep = L.s.get("deploy_queue", []), []
            for q in queue:
                if pd.Timestamp(q["due"]) <= D:
                    close = P["adj"].loc[D]
                    vnow = L.value({**close.dropna().to_dict(), **xprices})["total"]
                    w0 = target_weights(profile, L.s["crash_mode"], (vnow + q["amount"]) * profile["vcp"] < cfg["vcp"]["min_sleeve_rs"],
                                        cfg, vnow + q["amount"])
                    L.deposit(q["amount"], str(D.date()), {**close.dropna().to_dict(), **xprices}, w0)
                    small = 0 < q["amount"] < 0.05 * vnow     # small top-ups wait for the next scheduled rebalance
                    if small and not L.s.get("deploy_swap"):
                        L.s.pop("pending_deploy", None)
                        msgs.append("💰 Added ₹{:,.0f}: small, so it's invested at the next rebalance (16th / month-end).".format(q["amount"]))
                    else:
                        L.s["deploy_swap"] = L.s.get("deploy_swap", False) or q["amount"] > 0
                        msgs.append(("💰 Added ₹{:,.0f}: orders below put it to work.".format(q["amount"]) if q["amount"] > 0
                                     else "🏧 Withdrawal of ₹{:,.0f}: sell orders below free up the cash.".format(-q["amount"])))
                else:
                    keep.append(q)
            L.s["deploy_queue"] = keep
            info = None
            prev = D.replace(day=1) - pd.Timedelta(days=1)
            key_now, key_prev = f"{D.year}-{D.month:02d}", f"{prev.year}-{prev.month:02d}"
            last = L.s["last_monthly"]
            if is_me and last != key_now:
                key = key_now                      # normal case: last trading day of the month
            elif last is None or last < key_prev:
                key = key_prev                     # catch-up (first run, or month-end was a holiday / run failed)
            else:
                key = None
            # momentum stock swaps: first trading day on/after the 16th (catch up if that run was missed)
            mday = cfg["momentum"].get("rebalance_day", 16)
            lm = L.s.get("last_momentum")
            if lm is None and L.s["last_monthly"] is not None:
                lm = L.s["last_monthly"]            # accounts created before this rule existed
            if D.day >= mday and lm != key_now:
                mkey = key_now
            elif lm is None or lm < key_prev:
                mkey = key_prev if D.day < mday else key_now
            else:
                mkey = None
            deploy = bool(L.s.get("pending_deploy"))
            if key or mkey or deploy:
                annual = bool(key) and key.endswith("-12") and L.s.get("last_annual") != key[:4]
                info = monthly(L, P, I, D, nifty, gold, cfg, profile, xprices, orders, msgs, rebalance_all=annual or deploy,
                               month_end=bool(key), swap_momentum=bool(mkey) or (deploy and L.s.pop("deploy_swap", True)))
                L.s.pop("deploy_swap", None)
                if key: L.s["last_monthly"] = key
                if mkey: L.s["last_momentum"] = mkey
                if annual: L.s["last_annual"] = key[:4]
            vcp_daily(L, P, I, D, nifty, cfg, orders, msgs)
            policy = m.get("legacy_policy", "flag")
            if L.s.get("legacy") and (key or L.s.get("legacy_policy_seen") != policy):
                legacy, lsells = X.legacy_orders(L, P, I, D, cfg, policy)
                orders += lsells
                L.s["legacy_policy_seen"] = policy
            msgs += X.one_year_flags(L, orders, P["adj"].loc[D], D)
            mp = X.march_ping(L, D, P["adj"].loc[D])
            if mp: msgs.append(mp)
            if key and m.get("mode") == "live":
                msgs.append("📎 Monthly check: in Kite open Holdings → Download, and send that file to the bot.")
            L.s["open_orders"] = L.s.get("open_orders", []) + [o.__dict__ for o in orders if o.kind in ("BUY", "SELL", "GTT_BUY")]
        close = P["adj"].loc[D]
        val = L.value({**close.dropna().to_dict(), **xprices})
        nav = val["total"] / L.s["units"] if L.s["units"] else 100.0
        L.s["nav"].append({"date": str(D.date()), "nav": nav, "total": val["total"], "nifty": float(nifty.iloc[-1])})
        if not problems and key:
            rcard = X.report_card(L, nifty, key)
            if rcard:
                L.s.setdefault("reports", []).append({k: v for k, v in rcard.items() if k not in ("best", "worst")})
        if not problems:
            rp = X.rough_patch(L, val["total"] < profile.get("small_below_rs", 0))
            if rp: msgs.append(rp)
        todo = L.s.pop("todo", [])
        all_orders = [o.__dict__ for o in orders] + todo
        use_hub = online and bool(HUB.url())
        text = notify.render(m, D, val, nav, L.s, all_orders, msgs, info, news=heads, tip=tip, hub=use_hub,
                             legacy=legacy, report=X.render_report(rcard) if rcard else None)
        report["members"][m["id"]] = {"value": val, "orders": all_orders, "text": text}
        configured = m.get("telegram_chat_id") or m.get("email")
        kb = HUB.buttons(m["id"], str(D.date()), bool(all_orders)) if use_hub else None
        notify.deliver(m, text, dry_run=dry_run or not configured, buttons=kb)
        if use_hub:
            snaps.append(HUB.snapshot(m, L, D, val, nav, all_orders, text))
        L.s["last_run"] = str(D.date())
        if not problems:
            L.s["last_text"] = text
        if save:
            L.save()
    if online and snaps:
        HUB.push([HUB.member_meta(x) for x in mem["members"] if x.get("active")], snaps)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", help="run on the backtest panel as of this date (YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--member")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    prov = PanelProvider(asof=a.offline) if a.offline else YahooProvider(os.path.join(ROOT, "config/universe.csv"))
    rep = run(prov, today=None, dry_run=a.dry_run, only=a.member)
    if rep["problems"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
