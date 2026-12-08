"""The live engine must pick exactly what the backtest picked on the same dates."""
import os, sys, yaml, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "/home/claude/family-trader")
import engine as BT, minervini as BM
from tsys import strategies as S
from tsys.data import PanelProvider

cfg = yaml.safe_load(open("/home/claude/family-trader/config/strategy.yaml"))
P = PanelProvider().stocks()
I_live = S.indicators(P, cfg)
I_bt = BT.indicators(P)
elig = BT.eligible(P, I_bt); rsp = BT.rs_percentile(I_bt, elig)
sig_bt, *_ = BM.build_signals(P, I_bt, "VCP")

dates = [d for d in pd.date_range("2017-01-01", "2026-10-31", freq="BME") if d in P["adj"].index]
bad_m = bad_v = 0; nv = 0
for d in dates:
    live = S.momentum_targets(I_live, d, 20, [], cfg)
    bt = list(rsp.loc[d].dropna().sort_values(ascending=False).head(20).index)
    if set(live) != set(bt):
        bad_m += 1
    lv = set(S.vcp_setups(P, I_live, d, cfg, True).sym)
    bv = set(sig_bt.columns[sig_bt.loc[d].values])
    nv += len(bv)
    if lv != bv:
        bad_v += 1; print("VCP mismatch", d.date(), sorted(lv ^ bv)[:5])
print(f"momentum: {len(dates)-bad_m}/{len(dates)} month-ends identical")
print(f"VCP: {len(dates)-bad_v}/{len(dates)} dates identical ({nv} setups compared)")
assert bad_m == 0 and bad_v == 0
