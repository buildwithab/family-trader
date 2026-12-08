import numpy as np, pandas as pd
def mret(f):
    e = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0]
    return e.resample('ME').last().pct_change().dropna()
def chain(oos, main):
    a = mret('eq_OOS_%s.csv' % oos); b = mret('eq_%s.csv' % main)
    a = a[a.index < b.index[0]]
    return pd.concat([a, b])
S = {
 'Nifty 50': chain('NIFTY50', 'NIFTY50'),
 'VCP+mkt': chain('VCP_MKT', 'VCP_MKT'),
 'Trend+pivot+mkt': chain('TT_PIVOT_MKT', 'TT_PIVOT_MKT'),
 'Momentum20': chain('MOM_TOP20', 'MOM_TOP20_ME'),
 'Momentum20+mkt': chain('MOM_TOP20_MKT', 'MOM_TOP20_ME_MKT'),
}
# nifty is pre-tax; approximate post-tax by deferring: leave as is but note
R = pd.DataFrame(S).dropna()
def blend(ws):
    # annual (January) rebalance
    out = []; w = dict(ws)
    for d, row in R.iterrows():
        if d.month == 1: w = dict(ws)
        r = sum(w[k] * row[k] for k in w); out.append(r)
        tot = sum(w[k] * (1 + row[k]) for k in w); w = {k: w[k] * (1 + row[k]) / tot for k in w}
    return pd.Series(out, index=R.index)
R['50 Mom / 50 VCP'] = blend({'Momentum20': .5, 'VCP+mkt': .5})
R['50 Mom / 50 Nifty'] = blend({'Momentum20': .5, 'Nifty 50': .5})
R['1/3 Mom, VCP, Nifty'] = blend({'Momentum20': 1/3, 'VCP+mkt': 1/3, 'Nifty 50': 1/3})
R['40 Mom/30 VCP/30 Mom+mkt'] = blend({'Momentum20': .4, 'VCP+mkt': .3, 'Momentum20+mkt': .3})
print('period', R.index[0].date(), R.index[-1].date(), len(R), 'months')
rng = np.random.default_rng(7)
rows = []
for k in R:
    r = R[k].values; eq = np.cumprod(1 + r)
    yrs = len(r) / 12; cagr = eq[-1] ** (1 / yrs) - 1
    dd = (eq / np.maximum.accumulate(eq) - 1).min()
    roll = pd.Series(eq).pct_change(60).dropna()  # rolling 5y total return
    roll_cagr = (1 + roll) ** (1 / 5) - 1
    # block bootstrap: 12-month blocks, 5 years, 20000 paths, with/without 5% yearly withdrawal
    n = len(r); B = 20000
    starts = rng.integers(0, n - 12, size=(B, 5))
    paths = np.stack([r[s:s + 12] for s in starts.ravel()]).reshape(B, 60)
    v = np.cumprod(1 + paths, axis=1)
    fin = v[:, -1] * 10
    pdd = (v / np.maximum.accumulate(v, axis=1) - 1).min(axis=1)
    # withdrawal: take 5% of value at end of each year (bonus)
    val = np.full(B, 10.0); taken = np.zeros(B)
    for y in range(5):
        val = val * np.prod(1 + paths[:, 12 * y:12 * y + 12], axis=1)
        if y < 4:
            w = 0.05 * val; val -= w; taken += w
    rows.append(dict(strategy=k, CAGR_19y=cagr, maxDD_19y=dd,
        roll5_min=roll_cagr.min(), roll5_med=roll_cagr.median(), roll5_max=roll_cagr.max(), roll5_pct_below_nifty=None,
        boot_p10=np.percentile(fin, 10), boot_p25=np.percentile(fin, 25), boot_p50=np.percentile(fin, 50), boot_p75=np.percentile(fin, 75), boot_p90=np.percentile(fin, 90),
        p_loss=(fin < 10).mean(), p_double=(fin >= 20).mean(), med_worst_dd=np.median(pdd), p_dd_over40=(pdd < -0.4).mean(),
        wd_p50_final=np.percentile(val, 50), wd_p50_taken=np.percentile(taken, 50), wd_p10_final=np.percentile(val, 10)))
T = pd.DataFrame(rows).set_index('strategy')
nroll = (pd.DataFrame({k: (1 + R[k]).cumprod() for k in R}).pct_change(60).dropna())
T['roll5_pct_beat_nifty'] = [(nroll[k] > nroll['Nifty 50']).mean() for k in T.index]
pd.set_option('display.width', 250)
print(T.drop(columns=['roll5_pct_below_nifty']).round(3).to_string())
