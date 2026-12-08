"""Panel from Yahoo daily data (current NSE listings only -> survivorship-biased), 2005-2016, for an older out-of-sample check."""
import glob, os, sys, numpy as np, pandas as pd
fr = {}
for f in glob.glob('/home/claude/data_raw/all/*.NS.csv'):
    s = os.path.basename(f)[:-7]
    x = pd.read_csv(f, parse_dates=['date']).set_index('date')
    x = x[~x.index.duplicated()]
    x = x.loc['2004-06-01':'2016-12-31']
    if len(x) < 100: continue
    fr[s] = x
dates = sorted(set().union(*[x.index for x in fr.values()]))
dates = pd.DatetimeIndex(dates)
dates = dates[dates.dayofweek < 5]
def wide(col):
    return pd.DataFrame({s: x[col] for s, x in fr.items()}).reindex(dates)
c = wide('close'); o = wide('open'); h = wide('high'); l = wide('low'); v = wide('volume')
# drop days where almost nothing traded (holidays in Yahoo)
n = c.notna().sum(axis=1); keep = n >= 0.5 * n.rolling(20, min_periods=1).median()
c, o, h, l, v = [m[keep] for m in (c, o, h, l, v)]
r = c.pct_change(fill_method=None)
bad = r.abs() > 0.5
c = c.mask(bad.cumsum() > 0, c)  # keep, but zero those returns below
r = r.mask(bad, 0.0)
adj = (1 + r.fillna(0)).cumprod().where(c.notna())
adj = adj * (c.ffill().iloc[-1] / adj.ffill().iloc[-1])
fac = adj / c
tov = c * v
np.savez_compressed('/home/claude/work/panel_y.npz', dates=np.array(c.index.values, dtype='datetime64[D]'), syms=np.array(c.columns, dtype=str),
    adj=adj.values.astype('float32'), open=(o*fac).values.astype('float32'), high=(h*fac).values.astype('float32'),
    low=(l*fac).values.astype('float32'), close=c.values.astype('float32'), tov=tov.values.astype('float32'), ret=r.values.astype('float32'))
print(c.shape, file=sys.stderr)
