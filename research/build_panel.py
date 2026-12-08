"""Build survivorship-free daily panel of NSE stocks (2015-2026) from bhavcopy data.
Returns are built from close/prev_close (exchange-adjusted for splits/bonus), so symbol renames chain cleanly.
Output: /home/claude/work/panel.npz with wide matrices (dates x symbols)."""
import sys, glob, numpy as np, pandas as pd

D = '/home/claude/data_dl/Indian_Stocks_Analysis/dataset/'
OUT = '/home/claude/work/'

comp = pd.read_csv(D + 'companies.csv')
etf = set(comp.loc[comp.is_etf == 1, 'nse_symbol'])
ren = dict(zip(comp.nse_symbol, comp.current_symbol))

frames = []
for f in sorted(glob.glob(D + 'nse_daily/*.csv.gz')):
    x = pd.read_csv(f, usecols=['date', 'symbol', 'prev_close', 'open', 'high', 'low', 'close', 'turnover_rs'])
    frames.append(x)
x = pd.concat(frames, ignore_index=True)
x = x[~x.symbol.isin(etf)]
x['sym'] = x.symbol.map(ren).fillna(x.symbol)
# a renamed stock can briefly trade under both names; keep the higher-turnover row
x = x.sort_values('turnover_rs').drop_duplicates(['date', 'sym'], keep='last')
x['date'] = pd.to_datetime(x['date'])
x = x[(x.close > 0) & (x.prev_close > 0)]
x['ret'] = x.close / x.prev_close - 1
dates = np.sort(x.date.unique())
syms = np.sort(x.sym.unique())
def wide(col):
    return x.pivot(index='date', columns='sym', values=col).reindex(index=dates, columns=syms)

ret = wide('ret')
# --- corporate actions: bhavcopy prev_close is NOT adjusted for bonus/split. Fix using Yahoo split-adjusted closes.
Y = '/home/claude/data_raw/all/'
yr = {}
for s in syms:
    try:
        y = pd.read_csv(Y + s + '.NS.csv', usecols=['date', 'close'], parse_dates=['date']).set_index('date').close
    except FileNotFoundError:
        continue
    y = y[~y.index.duplicated()]
    yr[s] = y.pct_change()
yret = pd.DataFrame(yr).reindex(index=dates, columns=syms)
use_y = ((ret - yret).abs() > 0.03) & (yret.abs() < ret.abs())
print('yahoo-corrected cells', int(use_y.sum().sum()), file=sys.stderr)
ret = ret.mask(use_y, yret)
# for symbols without Yahoo history (mostly delisted), detect split/bonus-like drops heuristically
r = ret.values
ratio = 1 + r
cand = np.zeros_like(r, dtype=bool)
for k in [2, 3, 4, 5, 10]:
    cand |= np.abs(ratio - 1.0 / k) < 0.02
for a, b in [(2, 3), (3, 4), (4, 5), (1, 1.5)]:
    cand |= np.abs(ratio - a / b) < 0.01 if b > a else False
noy = np.array([s not in yr for s in syms])
fix = cand & noy[None, :] & (r < -0.2)
print('heuristic split fixes', int(fix.sum()), file=sys.stderr)
r = np.where(fix, 0.0, r)
r = np.where(np.abs(r) > 0.5, 0.0, r)  # residual implausible moves -> treat as data errors
ret = pd.DataFrame(r, index=ret.index, columns=ret.columns).where(ret.notna())
close = wide('close'); opn = wide('open'); high = wide('high'); low = wide('low'); tov = wide('turnover_rs')
# adjusted close index: cumulative product of returns, anchored to raw close on first available day
adj = (1 + ret.fillna(0)).cumprod()
first = close.bfill().iloc[0]
adj = adj.where(close.notna())
# scale so adj matches actual close at the LAST available day (keeps recent prices real)
last_close = close.ffill().iloc[-1]; last_adj = adj.ffill().iloc[-1]
adj = adj * (last_close / last_adj)
fac = adj / close  # adjustment factor per day
np.savez_compressed(OUT + 'panel.npz', dates=dates.astype('datetime64[D]'), syms=syms.astype(str),
                    adj=adj.values.astype('float32'), open=(opn * fac).values.astype('float32'),
                    high=(high * fac).values.astype('float32'), low=(low * fac).values.astype('float32'),
                    close=close.values.astype('float32'), tov=tov.values.astype('float32'),
                    ret=ret.values.astype('float32'))
print('saved', adj.shape, file=sys.stderr)
