"""Extra strategy candidates on both periods: quality-momentum, low-vol, 52w-high momentum, gold/Nifty dual momentum."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *
import graham as G
def load_y():
    p = np.load('/home/claude/work/panel_y.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns'); s = p['syms']
    return {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
W = '/home/claude/work/'
rows = []
def rec(E, name):
    m = metrics(E, name); rows.append(m); E.to_csv(W + 'eq_X_%s.csv' % name.replace(' ', '_').replace('/', '-'))
    print('%-34s CAGR %5.1f%%  DD %5.0f%%  upM %3.0f%%  upQ %3.0f%%  worst12m %5.0f%%' % (name, m['CAGR']*100, m['MaxDD']*100, m['pos_months']*100, m['pos_quarters']*100, m['worst_12m']*100), flush=True)

# quality flags from point-in-time annual results (2016+ only)
def quality_mask(P):
    a = pd.read_csv('/home/claude/data_dl/Indian_Stocks_Analysis/dataset/annual_results.csv')
    a = a[a.exchange == 'NSE'].sort_values(['id', 'period'])
    a['de'] = a.borrowings_cr / a.equity_cr
    a['ok'] = (a.roce_pct >= 15) & (a.eps > 0) & ((a.de <= 1) | (a.bank_or_nbfc == 1))
    a['from'] = pd.to_datetime(a.public_from_est)
    idx = P['adj'].index; out = {}
    for sid, g in a.groupby('id'):
        if sid not in P['adj'].columns: continue
        s = pd.Series(g.ok.astype(float).values, index=g['from'].values); s = s[~s.index.duplicated(keep='last')]
        out[sid] = s.reindex(idx, method='ffill')
    return pd.DataFrame(out).reindex(columns=P['adj'].columns).fillna(0).astype(bool)

for per, (P, S, E) in {'2016-26': (load(), pd.Timestamp('2016-01-01'), pd.Timestamp('2026-10-19')),
                       '2007-15': (load_y(), pd.Timestamp('2007-10-01'), pd.Timestamp('2015-12-31'))}.items():
    I = indicators(P); elig = eligible(P, I); rsp = rs_percentile(I, elig)
    dates = P['adj'].index; dates = dates[(dates >= S) & (dates <= E)]
    me = G.month_ends(dates)
    vol = P['adj'].pct_change(fill_method=None).rolling(252, min_periods=200).std()
    hi = (P['adj'] / I['hi252']).where(elig)
    big = elig & (I['medtov'] >= 1e8)
    if per == '2016-26':
        q = quality_mask(P)
        fn = lambda d: {s: 0.05 for s in rsp.loc[d][q.loc[d]].dropna().sort_values(ascending=False).head(20).index}
        Eq, T, B = G.run_rebalance(P, fn, me, S, E, tax=True, reweight=False); rec(Eq, per + ' Quality-momentum top20')
    fn = lambda d: {s: 1/30 for s in vol.loc[d][big.loc[d]].dropna().sort_values().head(30).index}
    qe = [d for d in me if d.month in (3, 6, 9, 12)]
    Eq, T, B = G.run_rebalance(P, fn, qe, S, E, tax=True, reweight=True); rec(Eq, per + ' Low-vol 30 (quarterly)')
    fn = lambda d: {s: 0.05 for s in hi.loc[d].dropna().sort_values(ascending=False).head(20).index}
    Eq, T, B = G.run_rebalance(P, fn, me, S, E, tax=True, reweight=False); rec(Eq, per + ' 52w-high momentum top20')
    # momentum ranked only among low-vol half (volatility-filtered momentum)
    def vm(d):
        v = vol.loc[d][elig.loc[d]].dropna(); low = v[v <= v.median()].index
        return {s: 0.05 for s in rsp.loc[d][low].dropna().sort_values(ascending=False).head(20).index}
    Eq, T, B = G.run_rebalance(P, vm, me, S, E, tax=True, reweight=False); rec(Eq, per + ' Low-vol-half momentum top20')

# gold / nifty dual momentum, monthly, 2007-10 .. 2026-10
gc = pd.read_csv('/home/claude/data_dl/nsedata/daily/extra/GC_F.csv', parse_dates=['Date']).set_index('Date').close
fx = pd.read_csv('/home/claude/data_dl/nsedata/daily/extra/INR_X.csv', parse_dates=['Date']).set_index('Date').close
gold = (gc * fx.reindex(gc.index).ffill()).dropna().resample('ME').last()
nif = load_index('IDX_NSEI').resample('ME').last()
df = pd.concat([nif.rename('n'), gold.rename('g')], axis=1).dropna()
df = df.loc['2006-09':'2026-10']
r = df.pct_change(); mom = df.pct_change(12) * 0.5 + df.pct_change(6) * 0.5
cash = (1.06) ** (1/12) - 1
out = []
for i in range(1, len(df)):
    prev = mom.iloc[i - 1]
    if np.isnan(prev).any(): out.append(np.nan); continue
    best = prev.idxmax()
    ret = r.iloc[i][best] if prev[best] > 0.06 * 0.5 else cash  # absolute momentum vs ~cash
    ret = ret - (0.008 / 12 if best == 'g' else 0.001 / 12)
    out.append(ret)
dm = pd.Series(out, index=df.index[1:]).dropna().loc['2007-10':]
Edm = (1 + dm).cumprod() * 1e6
Edm.index = pd.DatetimeIndex(Edm.index)
rec(Edm, '2007-26 Nifty/Gold dual momentum')
Eg = 1e6 * (1 + r['g'].loc['2007-10':] - 0.008/12).cumprod(); rec(Eg, '2007-26 Gold buy&hold')
Enf = 1e6 * (1 + r['n'].loc['2007-10':]).cumprod(); rec(Enf, '2007-26 Nifty buy&hold')
pd.DataFrame(rows).to_csv(W + 'extra_results.csv', index=False)
