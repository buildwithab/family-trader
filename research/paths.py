"""Path ensemble: each candidate vs base on 10 rebalance days x 2 datasets. Win = better on that same path."""
import sys, numpy as np, pandas as pd
PANEL = sys.argv[1]
sys.argv = ["x", PANEL]
exec(open("research/momvariants.py").read().split("if __name__")[0])
C = {k: VARIANTS[k] for k in ["base", "maxvol_60", "maxvol_65", "maxvol_70", "hi52_90", "maxvol60+hi52_90", "maxvol60+voltarget20", "voltarget_20", "base_n15"]}
start = "2016-01-01" if PANEL == "panel" else "2005-07-01"
rows = []
for rd in (1, 4, 7, 10, 13, 16, 19, 22, 25, 28):
    for name, v in C.items():
        e, tr = sim(v, start, rday=rd); st = stats(e, tr)
        rows.append(dict(path=rd, name=name, cagr=st["cagr"], maxdd=st["maxdd"], worst_y=st["worst_y"], r3_min=st["r3_min"]))
    print(rd, flush=True)
d = pd.DataFrame(rows); d.to_csv(f"/home/claude/work/paths_{PANEL}.csv", index=False)
