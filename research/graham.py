"""Graham (The Intelligent Investor) strategies + monthly trend-template momentum + benchmarks.
All on survivorship-free NSE prices; fundamentals point-in-time via public_from_est (~1 July after FY end).
"""
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/bt')
from engine import *

START, END = pd.Timestamp('2016-01-01'), pd.Timestamp('2026-10-19')
DEBT = 0.065  # assumed pre-tax return on the bond/debt sleeve (short-term debt / FD-like), 2016-2026

# ---------- generic rebalance simulator ----------
def run_rebalance(P, select, reb_dates, start, end, slip=0.001, tax=True, cash_rate=0.0,
                  reweight=True, capital=1_000_000, band=0.02):
    """select(date) -> dict sym->weight (weights sum <= 1; remainder stays in cash/debt).
    Decision on close of reb date, trades at next open."""
    dates = P['adj'].index; dates = dates[(dates >= start) & (dates <= end)]
    O = P['open'].loc[dates]; C = P['adj'].loc[dates]
    B = Book(capital, slip, tax, cash_rate); B.min_buy = min(5000, capital * 0.01)
    reb = set(reb_dates)
    Hh = P['high'].loc[dates]; Ll = P['low'].loc[dates]
    prevc = P['adj'].shift(1).loc[dates]
    lk = (Hh - Ll).abs() <= 1e-6 * Hh
    LU = (lk & (C > prevc)); LD = (lk & (C < prevc))
    target = None; eq = []; stale = {}; prev = None
    pend_sell = set(); pend_buy = {}; age = 0
    for t, d in enumerate(dates):
        if prev is not None:
            B.accrue((d - prev).days)
            if d.month >= 4 and prev.month <= 3 and d.year == prev.year:
                B.settle_tax(d.year)
        prev = d
        o = O.iloc[t]; c = C.iloc[t]; lu = LU.iloc[t]; ld = LD.iloc[t]
        for s in list(B.pos):
            if np.isnan(o.get(s, np.nan)):
                stale[s] = stale.get(s, 0) + 1
                if stale[s] > 10:
                    B.sell(s, B.pos[s].get('last', B.pos[s]['entry']) * 0.7, d, 'delist'); pend_sell.discard(s)
            else:
                stale[s] = 0
        if target is not None:
            pend_sell = {s for s in B.pos if s not in target}
            pend_buy = {}
            px = {s: (o[s] if not np.isnan(o.get(s, np.nan)) else c.get(s, np.nan)) for s in B.pos}
            eqv = B.equity({k: v for k, v in px.items() if not np.isnan(v)})
            if reweight:
                for s, w in target.items():
                    if s in B.pos and not np.isnan(o.get(s, np.nan)) and not ld.get(s, False):
                        cur = B.pos[s]['sh'] * o[s]; diff = cur - w * eqv
                        if diff > band * eqv:
                            B.sell(s, o[s], d, 'trim', frac=diff / cur)
            for s, w in target.items():
                cur = B.pos[s]['sh'] * o[s] if (s in B.pos and not np.isnan(o.get(s, np.nan))) else 0.0
                if s in B.pos and (not reweight or w * eqv - cur < band * eqv): continue
                pend_buy[s] = w * eqv - cur
            target = None; age = 0
        # execute pending sells (blocked if lower-circuit locked)
        for s in list(pend_sell):
            if s not in B.pos: pend_sell.discard(s); continue
            if np.isnan(o.get(s, np.nan)) or ld.get(s, False): continue
            B.sell(s, o[s], d, 'rebalance'); pend_sell.discard(s)
        # execute pending buys (blocked if upper-circuit locked); give up after 5 days
        if pend_buy:
            for s, val in sorted(pend_buy.items(), key=lambda kv: -kv[1]):
                if np.isnan(o.get(s, np.nan)) or lu.get(s, False): continue
                if val > 0: B.buy(s, o[s], val, d)
                del pend_buy[s]
            age += 1
            if age > 5: pend_buy = {}
        prices = {s: c.get(s, np.nan) for s in B.pos}
        eq.append(B.equity({s: v for s, v in prices.items() if not np.isnan(v)}))
        if d in reb:
            target = select(d)
    return pd.Series(eq, index=dates), pd.DataFrame(B.trades), B

def month_ends(dates):
    s = pd.Series(dates, index=dates)
    return [pd.Timestamp(x) for x in s.groupby([dates.year, dates.month]).last().values]

def july_dates(dates):
    out = []
    for y in range(2016, 2027):
        c = dates[dates >= pd.Timestamp('%d-07-03' % y)]
        if len(c): out.append(c[0])
    return out

# ---------- fundamentals ----------
def fundamentals():
    a = pd.read_csv('/home/claude/data_dl/Indian_Stocks_Analysis/dataset/annual_results.csv')
    a = a[a.exchange == 'NSE'].copy()
    a['from'] = pd.to_datetime(a.public_from_est)
    a = a.sort_values(['id', 'period'])
    return a

def graham_table(a, d, P, I):
    """Point-in-time Graham metrics for all companies at date d."""
    a = a[a['from'] <= d]
    rows = []
    adj = P['adj'].loc[:d].iloc[-1]
    medtov = I['medtov'].loc[:d].iloc[-1]
    for sid, g in a.groupby('id'):
        if sid not in adj.index or np.isnan(adj[sid]): continue
        g = g.tail(10)
        if len(g) < 3 or g.eps.isna().any(): continue
        last = g.iloc[-1]
        if (d - last['from']).days > 450: continue  # stale results
        eps = g.eps.values
        avg3 = eps[-3:].mean()
        if len(eps) >= 6:
            growth = avg3 / eps[:3].mean() - 1 if eps[:3].mean() > 0 else np.nan
        else:
            growth = eps[-1] / eps[0] - 1 if eps[0] > 0 else np.nan
        price = float(adj[sid])
        shares = last.net_profit_cr / last.eps if last.eps not in (0,) and last.net_profit_cr * last.eps > 0 else np.nan
        bvps = last.equity_cr / shares if shares and not np.isnan(shares) and not np.isnan(last.equity_cr) else np.nan
        de = last.borrowings_cr / last.equity_cr if last.equity_cr and last.equity_cr > 0 else np.nan
        n = len(eps)
        cagr = (eps[-1] / eps[0]) ** (1 / (n - 1)) - 1 if eps[0] > 0 and eps[-1] > 0 else np.nan
        rows.append(dict(sym=sid, price=price, eps=eps[-1], avg3=avg3, all_pos=(eps > 0).all(), years=n,
                         growth=growth, pe3=price / avg3 if avg3 > 0 else np.nan,
                         pe=price / eps[-1] if eps[-1] > 0 else np.nan,
                         pb=price / bvps if bvps and bvps > 0 else np.nan, de=de, sales=last.sales_cr,
                         fin=last.bank_or_nbfc, cagr=cagr, medtov=medtov.get(sid, np.nan)))
    return pd.DataFrame(rows).set_index('sym')

if __name__ == '__main__':
    P = load(); I = indicators(P)
    dates = P['adj'].index; dates = dates[(dates >= START) & (dates <= END)]
    res = []
    def record(E, T, B, name):
        m = metrics(E, name); m.update(trades=len(T), tax=B.taxpaid, costs=B.costs)
        res.append(m); E.to_csv('/home/claude/work/eq_%s.csv' % name); T.to_csv('/home/claude/work/trades_%s.csv' % name, index=False)
        print(name, {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in m.items()}, flush=True)

    # ---- benchmarks ----
    for nm, idx in [('NIFTY50', 'IDX_NSEI'), ('NIFTY500', 'IDX_CRSLDX')]:
        x = load_index(idx).reindex(dates).ffill().bfill()
        E = 1_000_000 * x / x.iloc[0]
        m = metrics(E, nm + '_BH_pretax'); res.append(m); E.to_csv('/home/claude/work/eq_%s.csv' % nm)
        gain = E.iloc[-1] - 1_000_000
        post = E.iloc[-1] - 0.125 * max(0, gain - 125000) - E.iloc[-1] * 0.002
        yrs = (dates[-1] - dates[0]).days / 365.25
        print(nm, {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in m.items()},
              'post-tax CAGR', round((post / 1e6) ** (1 / yrs) - 1, 4), flush=True)

    # ---- Graham G1: 50/50 and 75/25 Nifty/debt, rebalance when drift > 5 pts (checked monthly) ----
    nif = load_index('IDX_NSEI').reindex(dates).ffill().bfill()
    for eqw in [0.5, 0.75, 0.25]:
        v_e, v_d = 1e6 * eqw, 1e6 * (1 - eqw); out = []; taxed = 0
        me = set(month_ends(dates))
        for t, d in enumerate(dates):
            if t:
                v_e *= nif.iloc[t] / nif.iloc[t - 1]
                v_d *= (1 + DEBT * 0.7) ** ((d - dates[t - 1]).days / 365)  # debt post 30% slab tax
            tot = v_e + v_d
            if d in me and abs(v_e / tot - eqw) > 0.05:
                v_e, v_d = tot * eqw * 0.999, tot * (1 - eqw)  # small cost/tax drag on switch
            out.append(v_e + v_d)
        E = pd.Series(out, index=dates)
        m = metrics(E, 'GRAHAM_ALLOC_%d_%d' % (eqw * 100, 100 - eqw * 100)); res.append(m)
        E.to_csv('/home/claude/work/eq_%s.csv' % m['name'])
        print(m['name'], {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in m.items()}, flush=True)

    a = fundamentals()
    jd = july_dates(dates)
    cache = {d: graham_table(a, d, P, I) for d in jd}
    for d in jd:
        print(d.date(), 'companies with fundamentals', len(cache[d]), flush=True)

    # ---- Graham G2: defensive investor stock selection (adapted) ----
    def sel_defensive(d, nmax=30, nmin=10):
        g = cache[d]
        g = g[(g.fin == 0) & (g.sales >= 1000) & (g.medtov >= 3e7) & g.all_pos & (g.years >= 3) &
              (g.growth >= 0.33) & (g.de <= 1.0) & (g.pe3 <= 15) & ((g.pb <= 1.5) | (g.pe * g.pb <= 22.5))]
        g = g.assign(score=g.pe * g.pb).sort_values('score').head(nmax)
        if len(g) == 0: return {}
        w = 1.0 / max(len(g), nmin)
        return {s: w for s in g.index}
    # ---- Graham G3: enterprising bargains (Graham number discount), smaller companies allowed ----
    def sel_bargain(d, n=20):
        g = cache[d]
        g = g[(g.fin == 0) & (g.sales >= 200) & (g.medtov >= 1e7) & g.all_pos & (g.years >= 5 if d.year >= 2020 else g.years >= 3) &
              (g.de <= 1.1) & (g.pe * g.pb <= 22.5)]
        g = g.assign(gn=np.sqrt(22.5 * g.eps * (g.price / g.pb)) / g.price).sort_values('gn', ascending=False).head(n)
        return {s: 1.0 / max(len(g), 10) for s in g.index}
    # ---- Graham G4: intrinsic value formula V = EPS*(8.5+2g), buy biggest margin of safety ----
    def sel_formula(d, n=20):
        g = cache[d]
        g = g[(g.fin == 0) & (g.sales >= 500) & (g.medtov >= 2e7) & g.all_pos & (g.de <= 1.0) & g.cagr.notna()]
        gr = (g.cagr.clip(0, 0.15) * 100)
        V = g.eps * (8.5 + 2 * gr) * 4.4 / 7.5  # Graham's bond-yield adjustment, Indian AAA ~7.5%
        g = g.assign(mos=V / g.price)
        g = g[g.mos >= 1.0].sort_values('mos', ascending=False).head(n)
        return {s: 1.0 / max(len(g), 10) for s in g.index}

    s0 = jd[0]
    for name, fn in [('GRAHAM_DEFENSIVE', sel_defensive), ('GRAHAM_BARGAIN', sel_bargain), ('GRAHAM_FORMULA', sel_formula)]:
        for d in jd:
            print(name, d.date(), 'n=', len(fn(d)), sorted(fn(d))[:12])
        for tx in [True, False]:
            E, T, B = run_rebalance(P, fn, jd, s0, END, tax=tx, cash_rate=DEBT)
            record(E, T, B, name + ('' if tx else '_pretax'))
        # benchmark over same window
    x = load_index('IDX_NSEI').reindex(dates).ffill().bfill().loc[s0:]
    record_m = metrics(1e6 * x / x.iloc[0], 'NIFTY50_from_%s' % s0.date()); res.append(record_m)
    print(record_m)

    # ---- Monthly trend-template momentum (like the user's monthly baskets) ----
    elig = eligible(P, I); rsp = rs_percentile(I, elig); tt = trend_template(P, I, rsp) & elig
    me = month_ends(dates)
    def sel_tt(d, n=10):
        row = tt.loc[d]; r = rsp.loc[d][row].sort_values(ascending=False).head(n)
        return {s: 1.0 / n for s in r.index}
    def sel_mom(d, n=10):  # plain 12-1 style momentum on RS score, no trend template
        r = rsp.loc[d].dropna().sort_values(ascending=False).head(n)
        return {s: 1.0 / n for s in r.index}
    for name, fn, rw in [('TT_MONTHLY_TOP10', sel_tt, False), ('MOM_MONTHLY_TOP10', sel_mom, False)]:
        for tx in [True, False]:
            E, T, B = run_rebalance(P, fn, me, START, END, tax=tx, reweight=rw)
            record(E, T, B, name + ('' if tx else '_pretax'))
    pd.DataFrame(res).to_csv('/home/claude/work/graham_results.csv', index=False)
