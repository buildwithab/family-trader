"""Minervini (Trade Like a Stock Market Wizard) strategies on survivorship-free NSE data.
Variants:
  TT_BREAK_VOL : trend template + close breaks 20-day high on 1.5x volume -> buy next open
  TT_PIVOT     : trend template, buy-stop (GTT) at 20-day high pivot next day
  VCP          : trend template + volatility-contraction base + volume dry-up, buy-stop at pivot
  VCP_EPS      : VCP + fundamentals (latest annual EPS growth >= 25%, EPS > 0), point-in-time
Risk: stop max 8% (VCP: below last contraction low, 5-8%), breakeven at 3R, exit on close < 50DMA.
Sizing: 1.25% equity risk per trade, max 20% per position, max 8 positions.
"""
import sys, json, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *

START, END = pd.Timestamp('2016-01-01'), pd.Timestamp('2026-10-19')

def eps_filter(P):
    a = pd.read_csv('/home/claude/data_dl/Indian_Stocks_Analysis/dataset/annual_results.csv')
    a = a[a.exchange == 'NSE'].dropna(subset=['eps']).sort_values(['id', 'period'])
    a['eps_prev'] = a.groupby('id').eps.shift(1)
    a['g'] = (a.eps / a.eps_prev - 1).where(a.eps_prev > 0)
    a['ok'] = (a.eps > 0) & (a.g >= 0.25)
    a['from'] = pd.to_datetime(a.public_from_est)
    idx = P['adj'].index; cols = P['adj'].columns
    ok = pd.DataFrame(np.nan, index=idx, columns=cols)
    for sid, g in a.groupby('id'):
        if sid not in cols: continue
        s = pd.Series(g.ok.astype(float).values, index=g['from'].values)
        s = s[~s.index.duplicated(keep='last')]
        ok[sid] = s.reindex(idx, method='ffill')
    return ok.fillna(0).astype(bool)

def build_signals(P, I, variant):
    elig = eligible(P, I)
    rsp = rs_percentile(I, elig)
    tt = trend_template(P, I, rsp) & elig
    a, h, l, tov = P['adj'], P['high'], P['low'], P['tov']
    hi20 = h.rolling(20).max()
    if variant == 'TT_BREAK_VOL':
        sig = tt & (a > h.shift(1).rolling(20).max()) & (tov >= 1.5 * I['avgtov50'])
        pivot = None; stop_ref = None; mode = 'open'
    elif variant == 'TT_PIVOT':
        sig = tt & (a >= 0.95 * hi20)
        pivot = hi20; stop_ref = None; mode = 'stop'
    else:
        hi60, lo60 = h.rolling(60).max(), l.rolling(60).min()
        hi10, lo10 = h.rolling(10).max(), l.rolling(10).min()
        depth = (hi60 - lo60) / hi60
        tight = (hi10 - lo10) / hi10
        vcp = (depth <= 0.35) & (tight <= 0.10) & ((hi10 - lo10) <= 0.5 * (hi60 - lo60)) & \
              (tov.rolling(10).mean() <= 0.8 * I['avgtov50']) & (a >= 0.90 * hi60)
        sig = tt & vcp
        if variant == 'VCP_EPS':
            sig = sig & eps_filter(P)
        pivot = hi10; stop_ref = lo10; mode = 'stop'
    return sig, rsp, pivot, stop_ref, mode

def run(variant, market_filter=False, slip=0.001, risk=0.0125, maxpos=8, cap=0.20, trail='sma50',
        capital=1_000_000, P=None, I=None, nifty=None, tax=True, skip=0.0, seed=0):
    _rng = np.random.default_rng(seed)
    sig, rsp, pivot, stop_ref, mode = build_signals(P, I, variant)
    dates = P['adj'].index
    dates = dates[(dates >= START) & (dates <= END)]
    syms = P['adj'].columns
    A = {k: P[k].loc[dates].values for k in ['open', 'high', 'low', 'adj']}
    SIG = sig.loc[dates].values; RS = rsp.loc[dates].values
    PIV = pivot.loc[dates].values if pivot is not None else None
    SR = stop_ref.loc[dates].values if stop_ref is not None else None
    TR = I['sma50'].loc[dates].values if trail == 'sma50' else P['adj'].ewm(span=21).mean().loc[dates].values
    mk = None
    if market_filter:
        n = nifty.reindex(P['adj'].index).ffill()
        mk = (n > n.rolling(200).mean()).loc[dates].values
    col = {s: i for i, s in enumerate(syms)}
    _pc = P['adj'].shift(1).loc[dates].values
    _lk = np.abs(A['high'] - A['low']) <= 1e-6 * A['high']
    LUa = _lk & (A['adj'] > _pc); LDa = _lk & (A['adj'] < _pc)
    B = Book(capital, slip, tax)
    eq = []; pending = []; exit_flag = set(); stale = {}; carry = set()
    for t, d in enumerate(dates):
        if t > 0 and d.month == 4 and dates[t - 1].month == 3:
            B.settle_tax(d.year)  # FY ending 31 Mar d.year
        o, hgh, lw, c = A['open'][t], A['high'][t], A['low'][t], A['adj'][t]
        # 1) exits
        for s in list(B.pos):
            j = col[s]; p = B.pos[s]
            if np.isnan(o[j]):
                stale[s] = stale.get(s, 0) + 1
                if stale[s] > 10:  # suspended / delisted: exit at last known price, haircut 30%
                    B.sell(s, p.get('last', p['entry']) * 0.7, d, 'delist')
                continue
            stale[s] = 0
            if LDa[t][j]:  # lower circuit locked: cannot sell today
                if s in exit_flag or lw[j] <= p['stop']: carry.add(s)
                continue
            if s in exit_flag or s in carry:
                B.sell(s, o[j], d, 'trail'); exit_flag.discard(s); carry.discard(s); continue
            if o[j] <= p['stop']:
                B.sell(s, o[j], d, 'stop_gap')
            elif lw[j] <= p['stop']:
                B.sell(s, p['stop'], d, 'stop')
        # 2) entries from yesterday's signals
        if pending:
            eqv = B.equity({s: c[col[s]] for s in B.pos})
            for (j, piv, sref) in pending:
                if len(B.pos) >= maxpos: break
                s = syms[j]
                if s in B.pos or np.isnan(o[j]) or LUa[t][j]: continue
                if skip and _rng.random() < skip: continue
                if mode == 'open':
                    px = o[j]
                else:
                    if hgh[j] < piv or o[j] > piv * 1.05: continue
                    px = max(o[j], piv)
                if sref is not None and not np.isnan(sref):
                    stop = min(max(sref * 0.995, px * 0.92), px * 0.95)
                else:
                    stop = px * 0.92
                rk = 1 - stop / px
                val = min(eqv * risk / rk, eqv * cap)
                if B.buy(s, px, val, d, stop=stop, risk=rk):
                    if lw[j] <= stop:  # stopped out same day (conservative)
                        B.sell(s, stop, d, 'stop_same_day')
        # 3) end-of-day management
        exit_flag = set()
        for s, p in B.pos.items():
            j = col[s]
            if np.isnan(c[j]): continue
            if c[j] >= p['entry'] * (1 + 3 * p['risk']):
                p['stop'] = max(p['stop'], p['entry'] * 1.005)
            if not np.isnan(TR[t][j]) and c[j] < TR[t][j]:
                exit_flag.add(s)
        prices = {s: c[col[s]] for s in B.pos}
        eq.append(B.equity(prices))
        # 4) signals for tomorrow
        pending = []
        if mk is None or mk[t]:
            js = np.nonzero(SIG[t])[0]
            if len(js):
                js = js[np.argsort(-np.nan_to_num(RS[t][js]))]
                pending = [(j, PIV[t][j] if PIV is not None else None, SR[t][j] if SR is not None else None) for j in js]
    E = pd.Series(eq, index=dates)
    return E, pd.DataFrame(B.trades), B

if __name__ == '__main__':
    P = load(); I = indicators(P); nifty = load_index()
    out = {}
    runs = [('TT_BREAK_VOL', False), ('TT_BREAK_VOL', True), ('TT_PIVOT', False), ('TT_PIVOT', True),
            ('VCP', False), ('VCP', True), ('VCP_EPS', False), ('VCP_EPS', True)]
    allm = []
    for v, mf in runs:
        E, T, B = run(v, mf, P=P, I=I, nifty=nifty)
        name = v + ('+MKT' if mf else '')
        m = metrics(E, name)
        m.update(trades=len(T), win_rate=(T.pnl > 0).mean() if len(T) else np.nan,
                 avg_win=T.loc[T.pnl > 0, 'ret'].mean() if len(T) else np.nan,
                 avg_loss=T.loc[T.pnl <= 0, 'ret'].mean() if len(T) else np.nan,
                 avg_days=T.days.mean() if len(T) else np.nan, tax=B.taxpaid, costs=B.costs,
                 exposure=np.nan)
        allm.append(m)
        E.to_csv('/home/claude/work/eq_%s.csv' % name.replace('+', '_'))
        T.to_csv('/home/claude/work/trades_%s.csv' % name.replace('+', '_'), index=False)
        print(name, {k: (round(x, 3) if isinstance(x, float) else x) for k, x in m.items()}, flush=True)
    pd.DataFrame(allm).to_csv('/home/claude/work/minervini_results.csv', index=False)
