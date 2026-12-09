"""How well can simple signals warn of a coming fall? Tested at every month-end and mid-month, 2006-2026.
'Fall ahead' = Nifty drops >=10% below the signal-day close at some point in the next 3 months (63 trading days)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *
def load_y():
    p = np.load('/home/claude/work/panel_y.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns'); s = p['syms']
    return {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
n50 = load_index('IDX_NSEI'); n500 = load_index('IDX_CRSLDX')
r = n50.pct_change().combine_first(n500.pct_change())
nif = (1 + r.fillna(0)).cumprod()
nif = nif.loc['2005-10':]
# breadth: share of liquid stocks above their 200-day average
br = []
for P, S, E in [(load_y(), '2006-01-01', '2015-12-31'), (load(), '2016-01-01', '2026-10-19')]:
    I = indicators(P); el = eligible(P, I)
    b = ((P['adj'] > I['sma200']) & el).sum(axis=1) / el.sum(axis=1)
    br.append(b.loc[S:E])
breadth = pd.concat(br)
vix = pd.read_csv('/home/claude/data_dl/nsedata/daily/extra/INDIAVIX.csv', parse_dates=['Date']).set_index('Date').close
vix.index = pd.DatetimeIndex(vix.index).as_unit('ns'); vix = vix[~vix.index.duplicated()]
df = pd.DataFrame({'nif': nif}).join(breadth.rename('breadth')).join(vix.rename('vix')).ffill().dropna(subset=['nif'])
df['sma200'] = df.nif.rolling(200).mean()
me = df.nif.groupby([df.index.year, df.index.month]).apply(lambda x: x.index[-1]).values
me_close = df.nif.loc[me]
df['sma10m'] = me_close.rolling(10).mean().reindex(df.index).ffill()
fwd_min = df.nif[::-1].rolling(63, min_periods=20).min()[::-1].shift(-1)
df['fall_ahead'] = (fwd_min / df.nif - 1) <= -0.10
df['fwd3m'] = df.nif.shift(-63) / df.nif - 1
# evaluation dates: month-ends and mid-month (first day >= 15th)
mid = [g.index[g.index.day >= 15][0] for _, g in df.groupby([df.index.year, df.index.month]) if (g.index.day >= 15).any()]
dates = sorted(set(list(me) + mid))
D = df.loc[[d for d in dates if d in df.index]].loc['2006-12':'2026-07'].copy()
sig = {
 'Nifty < 10-month avg (current rule)': D.nif < D.sma10m,
 'Nifty < 200-day avg': D.nif < D.sma200,
 'Breadth < 40% of stocks above 200-day': D.breadth < 0.40,
 'India VIX > 25': D.vix > 25,
 '10-month rule OR breadth<40%': (D.nif < D.sma10m) | (D.breadth < 0.40),
 '200-day AND breadth<50%': (D.nif < D.sma200) & (D.breadth < 0.50),
}
base = D.fall_ahead.mean()
print(f"checks: {len(D)}; base rate of a >=10% fall within 3 months: {base:.0%}; avg 3m Nifty return {D.fwd3m.mean():+.1%}")
rows = []
for k, s in sig.items():
    s = s.fillna(False)
    on, off = D[s], D[~s]
    rows.append(dict(signal=k, on_share=s.mean(), hit_rate=on.fall_ahead.mean(), off_rate=off.fall_ahead.mean(),
                     caught=(s & D.fall_ahead).sum() / D.fall_ahead.sum(), fwd3m_on=on.fwd3m.mean(), fwd3m_off=off.fwd3m.mean()))
R = pd.DataFrame(rows).set_index('signal')
pd.set_option('display.width', 220)
print((R * 100).round(0).astype(int).to_string())
R.to_csv('/home/claude/work2/regime_signals.csv')
df[['nif', 'breadth', 'vix', 'sma200', 'sma10m']].to_csv('/home/claude/work2/regime_daily.csv')
