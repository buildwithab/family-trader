import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import load_index, metrics
gc = pd.read_csv('/home/claude/data_dl/nsedata/daily/extra/GC_F.csv', parse_dates=['Date']).set_index('Date').close
fx = pd.read_csv('/home/claude/data_dl/nsedata/daily/extra/INR_X.csv', parse_dates=['Date']).set_index('Date').close
gold = (gc * fx.reindex(gc.index).ffill()).dropna().resample('ME').last()
n50 = load_index('IDX_NSEI').resample('ME').last(); n500 = load_index('IDX_CRSLDX').resample('ME').last()
rn = n50.pct_change(); r5 = n500.pct_change()
rn = rn.combine_first(r5)  # Nifty 500 returns before Nifty 50 history starts (Sep 2007)
nif = (1 + rn.fillna(0)).cumprod()
df = pd.concat([nif.rename('n'), gold.rename('g')], axis=1, sort=True).dropna().loc['2005-10':'2026-10']
r = df.pct_change(); mom = 0.5 * df.pct_change(12) + 0.5 * df.pct_change(6)
cash = 1.06 ** (1/12) - 1; out = []; hold = []
for i in range(1, len(df)):
    p = mom.iloc[i-1]
    if p.isna().any(): out.append(np.nan); hold.append(None); continue
    b = p.idxmax(); ok = p[b] > 0.03
    h = b if ok else 'cash'; hold.append(h)
    out.append((r.iloc[i][b] - (0.008/12 if b == 'g' else 0.001/12)) if ok else cash)
s = pd.Series(out, index=df.index[1:]).loc['2007-11':]
hs = pd.Series(hold, index=df.index[1:]).loc['2007-11':]
print('switches per year', round((hs != hs.shift()).sum() / (len(hs)/12), 2), hs.value_counts(normalize=True).round(2).to_dict())
E = 1e6 * (1 + s).cumprod(); E.to_csv('/home/claude/work/eq_X_dualmom_spliced.csv')
m = metrics(E, 'dm'); print({k: round(float(v), 3) for k, v in m.items() if k != 'name'})
print('2008 (Nov07-Mar09):', round((1+s.loc['2007-11':'2009-03']).prod()-1, 3))
