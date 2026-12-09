"""Momentum rebalance-day test: decision on first trading day on/after day d of each month (d=1,4,..,28),
plus fortnightly (days 1 & 15). Top-N with keep-within-2N buffer (live rule). Both periods; saves equity curves."""
import sys, numpy as np, pandas as pd, multiprocessing as mp
sys.path.insert(0, '/home/claude/bt')
from engine import *
import graham as G
OUT = '/home/claude/work2/'
def load_y():
    p = np.load('/home/claude/work/panel_y.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns'); s = p['syms']
    return {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
PER = {'A': (pd.Timestamp('2007-10-01'), pd.Timestamp('2015-12-31')), 'B': (pd.Timestamp('2016-01-01'), pd.Timestamp('2026-10-19'))}
def sched(dates, days):
    out = []
    for (y, m), g in pd.Series(dates, index=dates).groupby([dates.year, dates.month]):
        for d in days:
            c = g[g.index.day >= d]
            if len(c): out.append(pd.Timestamp(c.iloc[0]))
    return sorted(set(out))
def job(args):
    per, label, days, n = args
    P = load() if per == 'B' else load_y()
    I = indicators(P); elig = eligible(P, I); rsp = rs_percentile(I, elig)
    S, E = PER[per]
    dates = P['adj'].index; dates = dates[(dates >= S) & (dates <= E)]
    st = {'h': set()}
    def fn(d):
        rk = rsp.loc[d].dropna().sort_values(ascending=False)
        top = set(rk.index[:2 * n]); keep = [x for x in st['h'] if x in top]
        new = [x for x in rk.index[:n] if x not in keep]
        hold = (keep + new)[:n]; st['h'] = set(hold)
        return {x: 1.0 / n for x in hold}
    Eq, T, B = G.run_rebalance(P, fn, sched(dates, days), S, E, tax=True, reweight=False)
    Eq.to_csv(OUT + f'mom_{per}_{label}_n{n}.csv')
    return per, label, n, metrics(Eq, '')['CAGR'], len(T)
if __name__ == '__main__':
    jobs = []
    for per in ['A', 'B']:
        for n in [20, 5]:
            for d in range(1, 29, 3):
                jobs.append((per, f'd{d:02d}', [d], n))
            jobs.append((per, 'fortnight', [1, 15], n))
    with mp.Pool(2) as pool:
        for r in pool.imap_unordered(job, jobs):
            print(r, flush=True)
