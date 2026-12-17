"""End-to-end test: replay history day by day through the real nightly code (tsys.run.run) and check the books.

Covers: first deposit, daily fills, momentum swaps on the 16th, month-end crash rule + Nifty/Gold, VCP once the
account passes Rs 5L, money added (lump + 3-part spread), withdrawal, Telegram /add, old-holdings weak sells
(paper: no deposit; live: proceeds join the system), Kite holdings file check, missed nightly runs (catch-up),
same-day re-runs (must not process twice), report card, tax flags, rough-patch note, message rendering, hub push.

python research/e2e_sim.py 2019-01-01 2023-06-30 live
"""
import base64, copy, json, os, random, shutil, sys, tempfile, time
import numpy as np, pandas as pd, yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tsys import run as R, strategies as S, data as DATA
from tsys.portfolio import SLEEVES

start, end, mode = (sys.argv[1:4] + ["2019-01-01", "2023-06-30", "live"][len(sys.argv) - 1:])[:3]
random.seed(7)

# ---------------- fast offline provider that looks "online" (exercises the hub + inbox code paths)
panel = DATA.PanelProvider()
FULL = panel.stocks()
NIFTY, GOLD = panel.series("^NSEI"), panel.series("GOLDBEES.NS")
def _extend(base, etf):
    """index files stop earlier than the stock panel: continue them with the ETF's daily moves"""
    x = pd.concat(pd.read_csv(f"/home/claude/data_dl/Indian_Stocks_Analysis/dataset/nse_daily/{y}.csv.gz") for y in (2025, 2026))
    e = x[x.symbol == etf].assign(date=lambda d: pd.to_datetime(d.date)).set_index("date").close.sort_index()
    e.index = pd.DatetimeIndex(e.index).as_unit("ns"); e = e[~e.index.duplicated()]
    last = base.index[-1]
    if last not in e.index or e.index[-1] <= last: return base
    ext = e.loc[last:] / e.loc[last] * base.iloc[-1]
    return pd.concat([base, ext.iloc[1:]])
NIFTY, GOLD = _extend(NIFTY, "NIFTYBEES"), _extend(GOLD, "GOLDBEES")
print("index data to", NIFTY.index[-1].date(), GOLD.index[-1].date())
ETF = {}


class SimProvider(DATA.YahooProvider):
    def __init__(self): pass
    def stocks(self, symbols=None): return {k: v.loc[:self.D] for k, v in FULL.items()}
    def series(self, t): return (NIFTY if t.startswith("^") else GOLD).loc[:self.D]
    def etf_prices(self, syms, date):
        y = pd.Timestamp(date).year
        if y not in ETF:
            x = pd.read_csv(f"/home/claude/data_dl/Indian_Stocks_Analysis/dataset/nse_daily/{y}.csv.gz")
            ETF[y] = x[x.symbol.isin(["SETFNIF50", "GOLDBEES", "LIQUIDBEES", "NIFTYBEES"])]
        x = pd.concat([ETF.get(y - 1, pd.DataFrame()), ETF[y]])
        x = x[x.symbol.isin(syms) & (x.date <= str(pd.Timestamp(date).date()))]
        out = x.sort_values("date").groupby("symbol").close.last().to_dict()
        if "SETFNIF50" not in out and "NIFTYBEES" in out: out["SETFNIF50"] = out["NIFTYBEES"]
        return out


_sc = yaml.safe_load(open("config/strategy.yaml"))
FULL_I = S.indicators(FULL, _sc)
R.S.indicators = lambda P, cfg: {k: v.loc[:P["adj"].index[-1]] for k, v in FULL_I.items()}
R.NEWS.headlines = lambda n=2: ["Test headline one", "Test headline two"]

# ---------------- sandbox copy of the repo config + state
tmp = tempfile.mkdtemp()
os.makedirs(f"{tmp}/config"); os.makedirs(f"{tmp}/state")
for f in ("strategy.yaml", "members.yaml", "universe.csv"):
    shutil.copy(f"config/{f}", f"{tmp}/config/{f}")
if os.environ.get("MAXVOL") is not None:
    sc = yaml.safe_load(open(f"{tmp}/config/strategy.yaml"))
    sc["momentum"]["max_volatility"] = float(os.environ["MAXVOL"]) or None
    yaml.safe_dump(sc, open(f"{tmp}/config/strategy.yaml", "w"), sort_keys=False)
mem = yaml.safe_load(open(f"{tmp}/config/members.yaml"))
a = mem["members"][0]
a["mode"] = mode
a["deposits"] = json.loads(os.environ["DEPOSITS"]) if os.environ.get("DEPOSITS") else [
                 {"date": "2017-09-11", "amount": 100000},
                 {"date": "2020-06-05", "amount": 450000, "spread_months": 3},     # crosses Rs 5L -> VCP switches on
                 {"date": "2022-03-01", "amount": -150000}]                       # withdrawal
if os.environ.get("NO_LEGACY"): a["legacy_holdings"] = {}
if os.environ.get("CAPITAL"): a["start_capital_rs"] = int(os.environ["CAPITAL"])
if os.environ.get("MIX"):     # e.g. MIX=1,0,0 -> momentum only (also for small accounts)
    mm, vv, dd = map(float, os.environ["MIX"].split(","))
    for pr in mem["profiles"].values():
        pr.update(momentum=mm, vcp=vv, dual_momentum=dd); pr["small"] = {"momentum": mm, "vcp": 0.0 if mm + dd else vv, "dual_momentum": dd}
mem["members"] = [a]
yaml.safe_dump(mem, open(f"{tmp}/config/members.yaml", "w"), sort_keys=False)
R.ROOT = tmp

INBOX = {"deposits": [], "holdings": {}}
PUSHED, SENT = [], []
R.HUB.inbox = lambda: copy.deepcopy(INBOX)
R.HUB.url = lambda: "https://test.workers.dev"
R.HUB.push = lambda members, snaps: PUSHED.append(snaps)
R.notify.deliver = lambda member, text, dry_run=True, buttons=None: SENT.append((member["id"], text, buttons))

days = FULL["adj"].loc[start:end].index
statef = f"{tmp}/state/aparna.json"
problems, seen = [], {"legacy_sold": 0, "recon": 0, "report": 0, "crash_on": 0, "vcp_gtt": 0, "tax": 0, "rough": 0,
                      "tg_add": 0, "missed": 0, "rerun_ok": 0, "deploy_msgs": 0}
t0 = time.time()
prov = SimProvider()
recon_day = days[len(days) // 2]
for i, D in enumerate(days):
    if not os.environ.get("NO_CHAOS") and random.random() < 0.03 and i > 5:          # nightly run failed / GitHub skipped it
        seen["missed"] += 1; continue
    if not os.environ.get("NO_CHAOS") and D.strftime("%Y-%m-%d") == "2021-01-12":     # money added through Telegram /add
        INBOX["deposits"].append({"member": "aparna", "date": "2021-01-12", "amount": 40000, "spread_months": 1})
        seen["tg_add"] += 1
    if D == recon_day and not os.environ.get("NO_CHAOS"):                             # Kite holdings file: one system stock missing, one extra stock
        st = json.load(open(statef))
        held = {}
        for k in SLEEVES:
            for s_, p in st["sleeves"][k]["positions"].items(): held[s_] = held.get(s_, 0) + p["qty"]
        for s_, q in st.get("legacy", {}).items(): held[s_] = held.get(s_, 0) + q
        drop = sorted(st["sleeves"]["momentum"]["positions"])[0]
        held.pop(drop); held["ZZEXTRA"] = 5
        csv = "Instrument,Qty.,Avg. cost,LTP\n" + "".join(f"{k},{v},1,1\n" for k, v in held.items())
        INBOX["holdings"]["aparna"] = {"name": "holdings.csv", "b64": base64.b64encode(csv.encode()).decode(),
                                       "date": str(D.date()), "at": str(D)}
        recon_expect = (drop, st["sleeves"]["momentum"]["positions"][drop]["qty"])
    prov.D = D
    before = open(statef).read() if os.path.exists(statef) else None
    n_sent = len(SENT)
    try:
        R.run(prov, today=D, dry_run=False)
    except Exception as e:
        import traceback; traceback.print_exc()
        problems.append(f"{D.date()}: CRASH {type(e).__name__}: {e}"); break
    if len(SENT) != n_sent + 1:
        problems.append(f"{D.date()}: expected exactly 1 message, got {len(SENT) - n_sent}")
    text = SENT[-1][1]
    # same-day re-run must not change anything
    if not os.environ.get("NO_CHAOS") and random.random() < 0.05:
        snap = open(statef).read()
        R.run(prov, today=D, dry_run=False)
        if open(statef).read() != snap: problems.append(f"{D.date()}: re-run changed the books")
        elif "Re-send" not in SENT[-1][1]: problems.append(f"{D.date()}: re-run did not say re-send")
        else: seen["rerun_ok"] += 1
    st = json.load(open(statef))
    tot = st["nav"][-1]["total"]
    for k in SLEEVES:
        c = st["sleeves"][k]["cash"]
        pend = any(o["sleeve"] == k and o["kind"] == "SELL" for o in st["open_orders"])
        if c < -max(3000, 0.03 * tot) and not pend: problems.append(f"{D.date()}: {k} cash {c:,.0f} (total {tot:,.0f})")
        for s_, p in st["sleeves"][k]["positions"].items():
            if p["qty"] <= 0: problems.append(f"{D.date()}: {k} {s_} qty {p['qty']}")
    if not np.isfinite(st["nav"][-1]["nav"]) or st["units"] <= 0: problems.append(f"{D.date()}: bad NAV/units")
    if len(st["nav"]) >= 2:
        jump = st["nav"][-1]["nav"] / st["nav"][-2]["nav"] - 1
        if abs(jump) > 0.15: problems.append(f"{D.date()}: NAV jumped {jump:+.1%} in a day")
    seen["legacy_sold"] += text.count("Old holding ") and ("sold" in text)
    seen["report"] += "Report card" in text
    seen["crash_on"] += "CRASH RULE ON" in text
    seen["vcp_gtt"] += "set buy GTTs" in text
    seen["tax"] += "makes it long-term" in text
    seen["rough"] += "from the peak" in text
    seen["deploy_msgs"] += "💰 Added" in text
    if "Kite holdings check" in text and mode == "live":
        seen["recon"] += 1
        stq = sum(st["sleeves"][k]["positions"].get(recon_expect[0], {}).get("qty", 0) for k in SLEEVES)
        if stq != 0: problems.append(f"{D.date()}: reconcile left {recon_expect[0]} qty {stq}")
        if st["legacy"].get("ZZEXTRA") != 5: problems.append(f"{D.date()}: reconcile didn't add ZZEXTRA to old holdings")

st = json.load(open(statef))
invested = sum(f["amount"] for f in st["flows"])
navs = pd.DataFrame(st["nav"]).set_index("date")
yrs = (pd.Timestamp(navs.index[-1]) - pd.Timestamp(navs.index[0])).days / 365.25
nf = NIFTY.loc[navs.index[0]:navs.index[-1]]
print(f"\n{len(days)} trading days {start}..{end}, mode={mode}, {time.time()-t0:.0f}s")
print(f"invested {invested:,.0f} → value {navs.total.iloc[-1]:,.0f}; NAV {navs.nav.iloc[0]:.1f}→{navs.nav.iloc[-1]:.1f} "
      f"({(navs.nav.iloc[-1]/navs.nav.iloc[0])**(1/yrs)-1:+.1%}/yr) vs Nifty {(nf.iloc[-1]/nf.iloc[0])**(1/yrs)-1:+.1%}/yr; "
      f"worst fall {(navs.nav/navs.nav.cummax()-1).min():.1%}")
print("legacy left:", st.get("legacy"))
print("events:", seen)
print("hub pushes:", len(PUSHED), "| last snapshot keys:", sorted(PUSHED[-1][0].keys()) if PUSHED else None)
print("PROBLEMS:", len(problems)); print("\n".join(problems[:40]))
with open(f"{tmp}/sample_messages.txt", "w") as f:
    for mid, t, b in SENT:
        if any(x in t for x in ("Report card", "Old holdings", "holdings check", "💰", "🏧", "long-term", "peak", "CRASH")):
            f.write(t + "\n" + json.dumps(b) + "\n" + "=" * 60 + "\n")
print("samples:", f"{tmp}/sample_messages.txt")
print("STATE:", statef)
