"""Robustness checks + short-side test."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *
import minervini as M
import graham as G

W = '/home/claude/work/'
P = load(); I = indicators(P); nifty = load_index()
dates = P['adj'].index; dates = dates[(dates >= M.START) & (dates <= M.END)]
rows = []
def rec(E, T, name, B=None):
    m = metrics(E, name)
    if T is not None and len(T):
        m.update(trades=len(T), win_rate=(T.pnl > 0).mean(), avg_days=T.days.mean())
        top = T.pnl.nlargest(5).sum()
        yrs = (E.index[-1] - E.index[0]).days / 365.25
        m['CAGR_ex_top5'] = ((E.iloc[-1] - top) / E.iloc[0]) ** (1 / yrs) - 1 if E.iloc[-1] > top else -1
        m['top5_share_of_profit'] = top / max(1, T.pnl.sum())
    rows.append(m); E.to_csv(W + 'eq_%s.csv' % name)
    print(name, {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in m.items()}, flush=True)

# 1) slippage stress (0.25%/side) and pre-tax for the daily Minervini variants
for v in ['TT_PIVOT', 'TT_BREAK_VOL', 'VCP']:
    for slip, tax, tag in [(0.001, True, ''), (0.0025, True, '_slip25'), (0.001, False, '_pretax')]:
        E, T, B = M.run(v, True, slip=slip, tax=tax, P=P, I=I, nifty=nifty)
        rec(E, T, v + '_MKT' + tag)

# 2) momentum breadth & timing sensitivity (monthly rebalance), post-tax
elig = eligible(P, I); rsp = rs_percentile(I, elig); tt = trend_template(P, I, rsp) & elig
me = G.month_ends(dates)
mid = [dates[dates >= pd.Timestamp(d.year, d.month, 15)][0] for d in me if len(dates[dates >= pd.Timestamp(d.year, d.month, 15)])]
for n in [10, 20, 30]:
    for lab, rd in [('ME', me), ('MID', mid)]:
        fn = lambda d, n=n: {s: 1.0 / n for s in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index}
        for slip in [0.001, 0.0025]:
            E, T, B = G.run_rebalance(P, fn, rd, M.START, M.END, slip=slip, tax=True, reweight=False)
            rec(E, T, 'MOM_TOP%d_%s%s' % (n, lab, '_slip25' if slip > 0.001 else ''))
# momentum with market filter: go to cash when Nifty < 200DMA
nf = nifty.reindex(P['adj'].index).ffill(); mkt = nf > nf.rolling(200).mean()
for n in [10, 20]:
    fn = lambda d, n=n: ({s: 1.0 / n for s in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index} if mkt.loc[d] else {})
    E, T, B = G.run_rebalance(P, fn, me, M.START, M.END, tax=True, reweight=False)
    rec(E, T, 'MOM_TOP%d_ME_MKT' % n)

# 3) short side: Stage-4 breakdowns on liquid (F&O-like, median turnover >= Rs50cr) stocks via futures
def run_short(bear_only):
    a, h, l = P['adj'], P['high'], P['low']
    liquid = (I['medtov'] >= 5e8) & (P['close'] >= 50) & I['sma200'].notna() & I['hi252'].notna()
    rsl = I['rsraw'].where(eligible(P, I)).rank(axis=1, pct=True) * 100
    sig = liquid & (a < I['sma50']) & (I['sma50'] < I['sma150']) & (I['sma150'] < I['sma200']) & \
          (I['sma200'] < I['sma200'].shift(21)) & (a <= 1.25 * I['lo252']) & (a <= 0.70 * I['hi252']) & \
          (rsl <= 30) & (a < l.shift(1).rolling(20).min())
    mk = (nf < nf.rolling(200).mean()) if bear_only else pd.Series(True, index=nf.index)
    S = sig.loc[dates].values; MK = mk.loc[dates].values; RS = rsl.loc[dates].values
    O, H, L, C = [P[k].loc[dates].values for k in ['open', 'high', 'low', 'adj']]
    S50 = I['sma50'].loc[dates].values
    syms = P['adj'].columns
    cash = 1e6; pos = {}; eq = []; trades = []; fy_pnl = {}; pend = []; flag = set()
    cost = 0.0003 + 0.0005
    for t, d in enumerate(dates):
        if t and d.month == 4 and dates[t - 1].month == 3:
            p = fy_pnl.get(d.year, 0.0)
            if p > 0: cash -= 0.30 * p   # F&O = business income, 30% slab
        fy = d.year + (1 if d.month >= 4 else 0)
        def close(j, px, why):
            p = pos.pop(j); px = px * (1 + 0.0005)
            pnl = p['sh'] * (p['e'] - px) - p['sh'] * px * 0.0003
            nonlocal_cash[0] += pnl
            fy_pnl[fy] = fy_pnl.get(fy, 0.0) + pnl
            trades.append(dict(sym=syms[j], ret=p['e'] / px - 1, pnl=pnl, days=(d - p['d']).days, reason=why))
        nonlocal_cash = [cash]
        for j in list(pos):
            p = pos[j]
            if np.isnan(O[t][j]): continue
            if j in flag: close(j, O[t][j], 'trail'); continue
            if O[t][j] >= p['st']: close(j, O[t][j], 'stop_gap')
            elif H[t][j] >= p['st']: close(j, p['st'], 'stop')
        cash = nonlocal_cash[0]
        eqv = cash + sum(p['sh'] * (p['e'] - C[t][j]) for j, p in pos.items() if not np.isnan(C[t][j]))
        for j in pend:
            if len(pos) >= 8: break
            if j in pos or np.isnan(O[t][j]): continue
            e = O[t][j] * (1 - 0.0005); st = e * 1.08
            sh = min(eqv * 0.0125 / 0.08, eqv * 0.20) / e
            cash -= sh * e * 0.0003
            pos[j] = dict(sh=sh, e=e, st=st, d=d)
            if H[t][j] >= st:
                nonlocal_cash = [cash]; close(j, st, 'stop_same_day'); cash = nonlocal_cash[0]
        flag = set()
        for j, p in pos.items():
            if np.isnan(C[t][j]): continue
            if C[t][j] <= p['e'] * (1 - 0.24): p['st'] = min(p['st'], p['e'] * 0.995)
            if C[t][j] > S50[t][j]: flag.add(j)
        eq.append(cash + sum(p['sh'] * (p['e'] - C[t][j]) for j, p in pos.items() if not np.isnan(C[t][j])))
        pend = []
        if MK[t]:
            js = np.nonzero(S[t])[0]
            pend = list(js[np.argsort(np.nan_to_num(RS[t][js]))])
    return pd.Series(eq, index=dates), pd.DataFrame(trades)
for bo in [False, True]:
    E, T = run_short(bo)
    rec(E, T, 'SHORT_STAGE4' + ('_BEARONLY' if bo else ''))

pd.DataFrame(rows).to_csv(W + 'robust_results.csv', index=False)
