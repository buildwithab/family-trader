"""Momentum rebalance frequency + buffer test on both periods."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *
import graham as G
def load_y():
    p = np.load('/home/claude/work/panel_y.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns'); s = p['syms']
    return {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
rows = []
for per, (P, S, E) in {'2016-26': (load(), pd.Timestamp('2016-01-01'), pd.Timestamp('2026-10-19')),
                       '2007-15': (load_y(), pd.Timestamp('2007-10-01'), pd.Timestamp('2015-12-31'))}.items():
    I = indicators(P); elig = eligible(P, I); rsp = rs_percentile(I, elig)
    dates = P['adj'].index; dates = dates[(dates >= S) & (dates <= E)]
    s = pd.Series(dates, index=dates)
    weekly = [pd.Timestamp(x) for x in s.groupby([dates.isocalendar().year.values, dates.isocalendar().week.values]).last().values]
    monthly = G.month_ends(dates)
    sched = {'weekly': weekly, 'fortnightly': weekly[::2], 'monthly': monthly, 'quarterly': [d for d in monthly if d.month in (3, 6, 9, 12)]}
    held = {}
    def plain(d, n=20):
        return {x: 1.0 / n for x in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index}
    state = {'h': set()}
    def buffered(d, n=20, keep=40):
        rk = rsp.loc[d].dropna().sort_values(ascending=False)
        top = list(rk.index[:keep]); keepers = [x for x in state['h'] if x in top]
        new = [x for x in rk.index[:n] if x not in keepers]
        hold = (keepers + new)[:n]; state['h'] = set(hold)
        return {x: 1.0 / n for x in hold}
    for nm, sc in sched.items():
        for rule, fn in [('top20', plain), ('top20_keep40', buffered)]:
            state['h'] = set()
            Eq, T, B = G.run_rebalance(P, fn, sc, S, E, tax=True, reweight=False)
            m = metrics(Eq, '%s %s %s' % (per, nm, rule))
            yrs = (Eq.index[-1] - Eq.index[0]).days / 365.25
            m.update(trades_per_year=len(T) / yrs, avg_days=T.days.mean(), tax=B.taxpaid, costs=B.costs)
            rows.append(m)
            print(m['name'], 'CAGR %.1f%% DD %.0f%% trades/yr %.0f hold %.0fd costs %.1fL tax %.1fL' % (m['CAGR']*100, m['MaxDD']*100, m['trades_per_year'], m['avg_days'], B.costs/1e5, B.taxpaid/1e5), flush=True)
pd.DataFrame(rows).to_csv('/home/claude/work/freq_results.csv', index=False)
