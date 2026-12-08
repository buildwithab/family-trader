"""Older-period check 2007-2015 on Yahoo data (survivorship-biased upward: delisted stocks missing)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
import engine
from engine import *
import minervini as M, graham as G
def load_y():
    p = np.load('/home/claude/work/panel_y.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns'); s = p['syms']
    return {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
P = load_y(); I = indicators(P)
nifty = load_index('IDX_NSEI')
S, E_ = pd.Timestamp('2007-10-01'), pd.Timestamp('2015-12-31')
M.START, M.END = S, E_
dates = P['adj'].index; dates = dates[(dates >= S) & (dates <= E_)]
rows = []
def rec(E, T, name):
    m = metrics(E, name); m['trades'] = len(T) if T is not None else np.nan
    rows.append(m); E.to_csv('/home/claude/work/eq_OOS_%s.csv' % name)
    print(name, {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in m.items()}, flush=True)
x = nifty.reindex(dates).ffill().bfill(); rec(1e6 * x / x.iloc[0], None, 'NIFTY50')
for v in ['TT_PIVOT', 'TT_BREAK_VOL', 'VCP']:
    E, T, B = M.run(v, True, P=P, I=I, nifty=nifty); rec(E, T, v + '_MKT')
elig = eligible(P, I); rsp = rs_percentile(I, elig)
me = G.month_ends(dates)
for n in [10, 20, 30]:
    fn = lambda d, n=n: {s: 1.0 / n for s in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index}
    E, T, B = G.run_rebalance(P, fn, me, S, E_, tax=True, reweight=False); rec(E, T, 'MOM_TOP%d' % n)
pd.DataFrame(rows).to_csv('/home/claude/work/oos_results.csv', index=False)
nf = nifty.reindex(P['adj'].index).ffill(); mkt = (nf > nf.rolling(200, min_periods=150).mean()) | nf.rolling(200, min_periods=150).mean().isna()
for n in [10, 20]:
    fn = lambda d, n=n: ({s: 1.0 / n for s in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index} if mkt.loc[d] else {})
    E, T, B = G.run_rebalance(P, fn, me, S, E_, tax=True, reweight=False); rec(E, T, 'MOM_TOP%d_MKT' % n)
pd.DataFrame(rows).to_csv('/home/claude/work/oos_results.csv', index=False)
