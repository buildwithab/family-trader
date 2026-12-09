"""(1) 40/30/30 vs 50/30/20; (2) how to add new money: lump sum now vs spread over 3/6 months vs wait for next rebalance;
(3) regular additions (Rs 1L every 2-3 months) - outcomes over 10 years."""
import sys, io, contextlib, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
with contextlib.redirect_stdout(io.StringIO()):
    import variants as V
mix = {
 '50/30/20 aggressive': dict(MOM16=.5, VCP=.3, NG=.2),
 '40/30/30 balanced':   dict(MOM16=.4, VCP=.3, NG=.3),
 '20/40/40 conservative': dict(MOM16=.2, VCP=.4, NG=.4),
}
curves = {}
for k, w in mix.items():
    e = V.sim(w); curves[k] = e
    cagr, dd, win, ep = V.stats(e)
    wc = [x[0] for x in win]
    print(f"{k:24s} {100*cagr:5.1f}%/yr  worst fall {100*dd:4.0f}%  10y windows min/med {100*min(wc):4.1f}/{100*np.median(wc):4.1f}%  2008 {100*ep['2008']:4.0f}%  2018-20 {100*ep['2018-20']:4.0f}%  2024-26 {100*ep['2024-26']:4.0f}%")
m = curves['50/30/20 aggressive'].resample('ME').last().pct_change().dropna()
cash = 1.06 ** (1/12) - 1
print("\nAdding a lump sum (aggressive mix), every start month 2007-2023, value after 3 years:")
res = {}
for label, months in [('all at once', 1), ('over 3 months', 3), ('over 6 months', 6), ('over 12 months', 12)]:
    finals = []
    for i in range(len(m) - 36):
        val_in, val_cash = 0.0, 1.0
        for t in range(36):
            if t < months:
                put = 1.0 / months; val_cash -= put; val_in += put
            val_in *= 1 + m.iloc[i + t]; val_cash *= 1 + cash
        finals.append(val_in + val_cash)
    res[label] = np.array(finals)
base = res['all at once']
for k, v in res.items():
    print(f"  {k:15s} median {np.median(v):.2f}x  worst {v.min():.2f}x  best {v.max():.2f}x" + ("" if k == 'all at once' else f"  | all-at-once ahead in {100*(base > v).mean():.0f}% of start dates"))
print("\nRegular additions, aggressive mix, every 10-year window 2007-2016 starts (Rs 1L start):")
for label, every, amt in [('no additions', 0, 0), ('+1L every 3 months', 3, 1e5), ('+1L every 2 months', 2, 1e5)]:
    outs, invested = [], []
    for s in [pd.Timestamp('2007-10-31')] + [pd.Timestamp(f'{y}-01-31') for y in range(2008, 2017)]:
        mm = m.loc[s:].iloc[:120]; v = 1e5; inv = 1e5
        for t, r in enumerate(mm):
            v *= 1 + r
            if every and (t + 1) % every == 0 and t < 119: v += amt; inv += amt
        outs.append(v); invested.append(inv)
    print(f"  {label:22s} put in Rs {invested[0]/1e5:.0f}L -> worst Rs {min(outs)/1e5:.0f}L, median Rs {np.median(outs)/1e5:.0f}L, best Rs {max(outs)/1e5:.0f}L")
