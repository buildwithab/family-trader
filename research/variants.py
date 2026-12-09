"""Combination stress test on daily sleeve curves, Oct 2007 - Oct 2026 (Yahoo panel to 2015, survivorship-free panel after)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import load_index
W, W2 = '/home/claude/work/', '/home/claude/work2/'
def eq(f):
    e = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0]; e.index = pd.DatetimeIndex(e.index).as_unit('ns'); return e
def chain(a, b):
    ra, rb = eq(a).pct_change().dropna(), eq(b).pct_change().dropna()
    return pd.concat([ra[ra.index < rb.index[0]], rb])
S = {
 'MOM':   chain(W2 + 'mom_A_d01_n20.csv', W2 + 'mom_B_d01_n20.csv'),
 'MOMFN': chain(W2 + 'mom_A_fortnight_n20.csv', W2 + 'mom_B_fortnight_n20.csv'),
 'MOM5':  chain(W2 + 'mom_A_d01_n5.csv', W2 + 'mom_B_d01_n5.csv'),
 'MOM5FN':chain(W2 + 'mom_A_fortnight_n5.csv', W2 + 'mom_B_fortnight_n5.csv'),
 'MOM16': chain(W2 + 'mom_A_d16_n20.csv', W2 + 'mom_B_d16_n20.csv'),
 'MOM10_16': chain(W2 + 'mom_A_d16_n10.csv', W2 + 'mom_B_d16_n10.csv'),
 'MOM10': chain(W2 + 'mom_A_d01_n10.csv', W2 + 'mom_B_d01_n10.csv'),
 'MOM5_16': chain(W2 + 'mom_A_d16_n5.csv', W2 + 'mom_B_d16_n5.csv'),
 'VCP':   chain(W + 'eq_OOS_VCP_MKT.csv', W + 'eq_VCP_MKT.csv'),
 'LV':    chain(W + 'eq_X_2007-15_Low-vol_30_(quarterly).csv', W + 'eq_X_2016-26_Low-vol_30_(quarterly).csv'),
}
# ---- Nifty / Gold (/ Nasdaq) dual momentum, daily, decided at month-end
n50, n500 = load_index('IDX_NSEI'), load_index('IDX_CRSLDX')
nr = n50.pct_change().combine_first(n500.pct_change())
def ser(f, col='close'):
    x = pd.read_csv(f); dc = 'Date' if 'Date' in x else 'date'; x[dc] = pd.to_datetime(x[dc]); s = x.set_index(dc)[col]
    s = s[~s.index.duplicated()]; s.index = pd.DatetimeIndex(s.index).as_unit('ns'); return s
gc, fx = ser('/home/claude/data_dl/nsedata/daily/extra/GC_F.csv'), ser('/home/claude/data_dl/nsedata/daily/extra/INR_X.csv')
gold = (gc * fx.reindex(gc.index).ffill()).dropna()
nq = ser('/home/claude/data_dl/nsedata/daily/indices/IDX_IXIC.csv'); nasdaq = (nq * fx.reindex(nq.index).ffill()).dropna()
idx = S['MOM'].index
px = pd.DataFrame({'n': (1 + nr.fillna(0)).cumprod(), 'g': gold, 'q': nasdaq}).ffill().reindex(idx, method='ffill')
dr = px.pct_change().fillna(0)
cash_d = 1.06 ** (1 / 252) - 1
def dualmom(assets, fee={'n': .001, 'g': .008, 'q': .006}):
    full = pd.DataFrame({'n': (1 + nr.fillna(0)).cumprod(), 'g': gold, 'q': nasdaq}).ffill()
    me = full.groupby([full.index.year, full.index.month]).tail(1)
    sc = 0.5 * me.pct_change(6) + 0.5 * me.pct_change(12)
    hold = pd.Series(index=idx, dtype=object); cur = 'cash'
    mes = set(me.index)
    out = []
    for d in idx:
        r = cash_d if cur == 'cash' else dr.loc[d, cur] - fee[cur] / 252
        out.append(r)
        if d in mes or (d >= me.index[0] and d == idx[idx.get_indexer([d])[0]] and False):
            pass
    # vectorised rebuild: holding for each day = choice at previous month-end
    choice = sc[list(assets)].apply(lambda r: (r.idxmax() if r.max() > 0.03 else 'cash') if r.notna().all() else 'cash', axis=1)
    ch = choice.reindex(idx, method='ffill').shift(1).fillna('cash')
    rets = pd.Series([cash_d if c == 'cash' else dr.loc[d, c] - fee[c] / 252 for d, c in zip(idx, ch)], index=idx)
    return rets, ch
S['NG'], chNG = dualmom(['n', 'g'])
S['NGQ'], chNGQ = dualmom(['n', 'g', 'q'])
S['NIFTY'] = dr['n']
R = pd.DataFrame(S).dropna()
R = R.loc['2007-10-01':'2026-10-16']
TAXED_YEARLY = {'NG': 0.25, 'NGQ': 0.25}   # approx. tax on yearly gains (switches -> mostly short-term)
reg = pd.read_csv(W2 + 'regime_daily.csv', index_col=0, parse_dates=True).reindex(R.index, method='ffill')
mes = set(R.groupby([R.index.year, R.index.month]).tail(1).index)
mids = set(R[R.index.day >= 15].groupby([R[R.index.day >= 15].index.year, R[R.index.day >= 15].index.month]).head(1).index)
def sim(w0, rule='trend', check='monthly', crash_to='NG', cut=0.5, Rr=R):
    keys = list(w0); w0v = np.array([w0[k] for k in keys])
    val = w0v.copy(); out = []; mode = False; ytd_start = val.copy()
    X = Rr[keys].values; dates = Rr.index
    for t, d in enumerate(dates):
        val = val * (1 + X[t])
        # yearly tax on dual-momentum sleeves
        if t + 1 < len(dates) and dates[t + 1].year != d.year:
            for i, k in enumerate(keys):
                if k in TAXED_YEARLY:
                    g = val[i] - ytd_start[i]
                    if g > 0: val[i] -= TAXED_YEARLY[k] * g
            ytd_start = val.copy()
        chk = (d in mes) if check == 'monthly' else (d in mes or d in mids)
        if chk:
            r = reg.loc[d]
            if rule == 'none': on = False
            elif rule == 'trend': on = (r.nif < r.sma10m) if d in mes else mode
            elif rule == 'dma200': on = r.nif < r.sma200
            elif rule == 'breadth': on = r.breadth < 0.40
            elif rule == 'trend_or_breadth': on = ((r.nif < r.sma10m) if d in mes else mode) or r.breadth < 0.40
            tgt = w0v.copy()
            if on:
                mi = keys.index([k for k in keys if k.startswith('MOM')][0]); ci = keys.index(crash_to)
                mv = tgt[mi] * cut; tgt[mi] -= mv; tgt[ci] += mv
            year_end = d in mes and d.month == 12
            if on != mode or year_end:
                tot = val.sum(); moved = np.abs(val / tot - tgt).sum() / 2
                val = tot * (1 - 0.01 * moved * (on != mode)) * tgt
                ytd_start = np.where(np.isin(keys, list(TAXED_YEARLY)), val, ytd_start) if False else ytd_start
            mode = on
        out.append(val.sum())
    return pd.Series(out, index=dates)
def stats(e):
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    cagr = (e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1
    dd = (e / e.cummax() - 1).min()
    win = []
    starts = [pd.Timestamp('2007-10-01')] + [pd.Timestamp(f'{y}-01-01') for y in range(2008, 2017)]
    for s in starts:
        w = e.loc[s: s + pd.DateOffset(years=10)]
        win.append(((w.iloc[-1] / w.iloc[0]) ** (1 / 10) - 1, (w / w.cummax() - 1).min()))
    ep = {}
    for nm, (a, b) in {'2008': ('2008-01-01', '2009-03-09'), '2011': ('2010-11-05', '2011-12-20'), '2015-16': ('2015-03-04', '2016-02-29'),
                       '2018-20': ('2018-01-29', '2020-03-24'), '2024-26': ('2024-09-27', '2026-03-31')}.items():
        w = e.loc[a:b]; ep[nm] = w.iloc[-1] / w.iloc[0] - 1
    return cagr, dd, win, ep
combos = {
 # ---- aggressive (account >= ~5L)
 'A1 current: M50/V30/NG20, monthly, trend rule':      (dict(MOM=.5, VCP=.3, NG=.2), dict()),
 'A1b A1 but momentum trades on the 16th':             (dict(MOM16=.5, VCP=.3, NG=.2), dict()),
 'A1c A1b + crash check every 2 weeks (200-day)':       (dict(MOM16=.5, VCP=.3, NG=.2), dict(rule='dma200', check='biweekly')),
 'A1d A1b with Nifty/Gold/Nasdaq':                      (dict(MOM16=.5, VCP=.3, NGQ=.2), dict(crash_to='NGQ')),
 'A2 A1 + momentum every 2 weeks':                       (dict(MOMFN=.5, VCP=.3, NG=.2), dict()),
 'A3 A1 + crash check every 2 weeks (200-day)':          (dict(MOM=.5, VCP=.3, NG=.2), dict(rule='dma200', check='biweekly')),
 'A4 A2 + A3 (everything every 2 weeks)':                (dict(MOMFN=.5, VCP=.3, NG=.2), dict(rule='dma200', check='biweekly')),
 'A5 A1 with breadth crash rule':                        (dict(MOM=.5, VCP=.3, NG=.2), dict(rule='breadth')),
 'A6 A1 with trend-OR-breadth rule':                     (dict(MOM=.5, VCP=.3, NG=.2), dict(rule='trend_or_breadth')),
 'A7 A1, crash money -> low-vol stocks (not NG)':        (dict(MOM=.5, VCP=.3, NG=.2, LV=0.0), dict(crash_to='LV')),
 'A8 A1 with Nifty/Gold/Nasdaq':                         (dict(MOM=.5, VCP=.3, NGQ=.2), dict(crash_to='NGQ')),
 'A9 A1, crash: ALL momentum -> NG':                     (dict(MOM=.5, VCP=.3, NG=.2), dict(cut=1.0)),
 'A10 A1 without crash rule':                            (dict(MOM=.5, VCP=.3, NG=.2), dict(rule='none')),
 'A11 M50/V30/LV20 (low-vol instead of NG)':             (dict(MOM=.5, VCP=.3, LV=.2), dict(crash_to='LV')),
 'A12 M40/V30/NG20/LV10':                                (dict(MOM=.4, VCP=.3, NG=.2, LV=.1), dict()),
 'A13 A2 with Nifty/Gold/Nasdaq':                        (dict(MOMFN=.5, VCP=.3, NGQ=.2), dict(crash_to='NGQ')),
 # ---- small account (< ~5L: VCP off, 5 momentum stocks)
 'S1 M50/NG50 5 stocks, monthly':                        (dict(MOM5=.5, NG=.5), dict()),
 'S1b M50/NG50 10 stocks, 16th':                        (dict(MOM10_16=.5, NG=.5), dict()),
 'S2b M60/NG40 10 stocks, 16th':                        (dict(MOM10_16=.6, NG=.4), dict()),
 'S2c M60/NG40 10 stocks, 1st':                         (dict(MOM10=.6, NG=.4), dict()),
 'S2d M60/NG40 5 stocks, 16th':                         (dict(MOM5_16=.6, NG=.4), dict()),
 'S2e M60/NGQ40 10 stocks, 16th':                       (dict(MOM10_16=.6, NGQ=.4), dict(crash_to='NGQ')),
 'S2 M60/NG40 5 stocks, monthly':                        (dict(MOM5=.6, NG=.4), dict()),
 'S3 M60/NG40 5 stocks, every 2 weeks':                  (dict(MOM5FN=.6, NG=.4), dict(rule='dma200', check='biweekly')),
 'S4 M60/NG40 20 stocks, monthly (if ~10k/stock ok)':    (dict(MOM=.6, NG=.4), dict()),
 'S5 M60/NGQ40 5 stocks, monthly':                       (dict(MOM5=.6, NGQ=.4), dict(crash_to='NGQ')),
 'S6 M60/NGQ40 20 stocks, every 2 weeks':                (dict(MOMFN=.6, NGQ=.4), dict(crash_to='NGQ', rule='dma200', check='biweekly')),
 # ---- conservative (dad)
 'C1 current: M20/V40/NG40, trend rule':                 (dict(MOM=.2, VCP=.4, NG=.4), dict()),
 'C1b C1 but momentum on the 16th':                     (dict(MOM16=.2, VCP=.4, NG=.4), dict()),
 'C2 C1 with Nifty/Gold/Nasdaq':                         (dict(MOM=.2, VCP=.4, NGQ=.4), dict(crash_to='NGQ')),
 'C3 M20/V40/NG20/LV20':                                 (dict(MOM=.2, VCP=.4, NG=.2, LV=.2), dict()),
 'C4 C1, everything every 2 weeks':                      (dict(MOMFN=.2, VCP=.4, NG=.4), dict(rule='dma200', check='biweekly')),
 # ---- references
 'Nifty buy & hold (pre-tax)':                           (dict(NIFTY=1.0), dict(rule='none')),
}
rows = []; curves = {}
for name, (w, kw) in combos.items():
    e = sim(w, **kw); curves[name] = e
    cagr, dd, win, ep = stats(e)
    wc = [x[0] for x in win]; wd = [x[1] for x in win]
    rows.append(dict(combo=name, CAGR=cagr, MaxDD=dd, win10_min=min(wc), win10_med=np.median(wc), win10_max=max(wc),
                     win10_worstDD=min(wd), **{'crash_' + k: v for k, v in ep.items()}))
T = pd.DataFrame(rows).set_index('combo')
pd.DataFrame(curves).to_csv(W2 + 'combo_curves.csv')
T.to_csv(W2 + 'combos.csv')
pd.set_option('display.width', 260); pd.set_option('display.max_colwidth', 50)
print((T * 100).round(1).to_string())
# 10-year windows table for key combos
print()
for name in ['A1 current: M50/V30/NG20, monthly, trend rule', 'A1b A1 but momentum trades on the 16th', 'A4 A2 + A3 (everything every 2 weeks)', 'S1 M50/NG50 5 stocks, monthly', 'S2b M60/NG40 10 stocks, 16th', 'S1b M50/NG50 10 stocks, 16th', 'C1 current: M20/V40/NG40, trend rule', 'C1b C1 but momentum on the 16th', 'Nifty buy & hold (pre-tax)']:
    e = curves[name]; line = []
    for s in [pd.Timestamp('2007-10-01')] + [pd.Timestamp(f'{y}-01-01') for y in range(2008, 2017)]:
        w = e.loc[s: s + pd.DateOffset(years=10)]; line.append(f"{s.year}:{100*((w.iloc[-1]/w.iloc[0])**0.1-1):.0f}%")
    print(name[:45].ljust(46), ' '.join(line))
