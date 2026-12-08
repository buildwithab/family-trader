"""Backtest engine for NSE cash-equity strategies with Indian costs and taxes.
Two modes:
  run_trades():    signal -> entry (next-day open or buy-stop at pivot) -> stop / trailing exit (Minervini style)
  run_rebalance(): periodic portfolio selection (Graham screens, monthly momentum)
"""
import numpy as np, pandas as pd

W = '/home/claude/work/'

# ---------------- data ----------------
def load():
    p = np.load(W + 'panel.npz')
    d = pd.DatetimeIndex(pd.to_datetime(p['dates'])).as_unit('ns')
    s = p['syms']
    P = {k: pd.DataFrame(p[k], index=d, columns=s) for k in ['adj', 'open', 'high', 'low', 'close', 'tov']}
    return P

def load_index(name='IDX_NSEI'):
    x = pd.read_csv('/home/claude/data_dl/nsedata/daily/indices/%s.csv' % name, parse_dates=['date']).set_index('date').close
    x = x[~x.index.duplicated()]
    x.index = pd.DatetimeIndex(x.index).as_unit('ns')
    return x

# ---------------- costs & tax ----------------
BUY_STAT = 0.00119   # STT 0.1% + stamp 0.015% + exchange/SEBI/GST ~0.004%
SELL_STAT = 0.00104  # STT 0.1% + exchange/SEBI/GST
DP = 15.93           # Zerodha DP charge per scrip per sell day (incl GST)

class Book:
    def __init__(self, capital, slip, tax=True, cash_rate=0.0):
        self.cash = capital; self.pos = {}; self.slip = slip; self.tax = tax
        self.cash_rate = cash_rate
        self.realised = {}  # FY -> {'st':x, 'lt':y}
        self.trades = []; self.cf_st = 0.0; self.cf_lt = 0.0; self.taxpaid = 0.0; self.costs = 0.0

    def buy(self, sym, px, value, date, **meta):
        px_eff = px * (1 + self.slip)
        value = min(value, self.cash / (1 + BUY_STAT))
        if value < getattr(self, 'min_buy', 5000): return False
        sh = value / px_eff
        cost = value * BUY_STAT
        self.cash -= value + cost; self.costs += cost + value * self.slip / (1 + self.slip)
        if sym in self.pos:  # top-up
            p = self.pos[sym]; tot = p['sh'] + sh
            p['basis'] = (p['basis'] * p['sh'] + (value + cost) / sh * sh) / tot; p['sh'] = tot
        else:
            self.pos[sym] = dict(sh=sh, basis=(value + cost) / sh, entry=px_eff, date=date, **meta)
        return True

    def sell(self, sym, px, date, reason='', frac=1.0):
        p = self.pos[sym]; sh = p['sh'] * frac
        px_eff = px * (1 - self.slip)
        gross = sh * px_eff; cost = gross * SELL_STAT + DP
        self.cash += gross - cost; self.costs += cost + sh * px * self.slip
        gain = gross - cost - p['basis'] * sh
        fy = date.year + (1 if date.month >= 4 else 0)
        r = self.realised.setdefault(fy, {'st': 0.0, 'lt': 0.0})
        r['lt' if (date - p['date']).days >= 365 else 'st'] += gain
        self.trades.append(dict(sym=sym, entry_date=p['date'], exit_date=date, entry=p['entry'], exit=px_eff,
                                ret=px_eff / p['entry'] - 1, pnl=gain, reason=reason, days=(date - p['date']).days))
        if frac >= 0.999: del self.pos[sym]
        else: p['sh'] -= sh

    def settle_tax(self, fy):
        """Indian capital gains tax for FY (post-July-2024 rates applied throughout for simplicity):
        STCG 20%, LTCG 12.5% above 1.25L; losses carried forward (ST loss offsets ST/LT, LT loss only LT)."""
        if not self.tax: return 0.0
        r = self.realised.get(fy, {'st': 0.0, 'lt': 0.0})
        st = r['st'] + self.cf_st; lt = r['lt'] + self.cf_lt
        self.cf_st = self.cf_lt = 0.0
        if st < 0 and lt > 0:
            lt += st; st = 0.0
            if lt < 0: self.cf_lt = lt; lt = 0.0  # keep as LT carry
        if st < 0: self.cf_st = st; st = 0.0
        if lt < 0: self.cf_lt = lt; lt = 0.0
        t = 0.20 * st + 0.125 * max(0.0, lt - 125000)
        t += 0.30 * getattr(self, 'interest', 0.0)  # debt/interest taxed at slab (assume 30%)
        self.interest = 0.0
        self.cash -= t; self.taxpaid += t
        return t

    def accrue(self, days=1):
        if self.cash_rate and self.cash > 0:
            i = self.cash * ((1 + self.cash_rate) ** (days / 365.0) - 1)
            self.cash += i; self.interest = getattr(self, 'interest', 0.0) + i

    def equity(self, prices):
        v = self.cash
        for s, p in self.pos.items():
            px = prices.get(s, np.nan)
            if np.isnan(px): px = p.get('last', p['entry'])
            p['last'] = px
            v += p['sh'] * px
        return v

# ---------------- indicators ----------------
def indicators(P):
    a = P['adj']
    I = {}
    I['sma50'] = a.rolling(50, min_periods=45).mean()
    I['sma150'] = a.rolling(150, min_periods=140).mean()
    I['sma200'] = a.rolling(200, min_periods=190).mean()
    I['hi252'] = P['high'].rolling(252, min_periods=240).max()
    I['lo252'] = P['low'].rolling(252, min_periods=240).min()
    I['medtov'] = P['tov'].rolling(60, min_periods=40).median()
    I['avgtov50'] = P['tov'].rolling(50, min_periods=40).mean()
    # IBD-style relative strength: weighted 3/6/9/12-month returns, percentile across stocks each day
    r = lambda n: a / a.shift(n) - 1
    rs = 0.4 * r(63) + 0.2 * r(126) + 0.2 * r(189) + 0.2 * r(252)
    I['rsraw'] = rs
    return I

def trend_template(P, I, rs_pct):
    a = P['adj']
    tt = ((a > I['sma150']) & (a > I['sma200']) & (I['sma150'] > I['sma200']) &
          (I['sma200'] > I['sma200'].shift(21)) & (I['sma50'] > I['sma150']) & (I['sma50'] > I['sma200']) &
          (a > I['sma50']) & (a >= 1.30 * I['lo252']) & (a >= 0.75 * I['hi252']) & (rs_pct >= 70))
    return tt

def eligible(P, I, min_tov=3e7, min_px=30):
    return (I['medtov'] >= min_tov) & (P['close'] >= min_px) & I['sma200'].notna() & I['hi252'].notna()

def rs_percentile(I, elig):
    rs = I['rsraw'].where(elig)
    return rs.rank(axis=1, pct=True) * 100

# ---------------- metrics ----------------
def metrics(eq, name=''):
    eq = eq.dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1
    dd = eq / eq.cummax() - 1
    m = eq.resample('ME').last().pct_change().dropna()
    q = eq.resample('QE').last().pct_change().dropna()
    y = eq.resample('YE').last().pct_change().dropna()
    dr = eq.pct_change().dropna()
    sharpe = (dr.mean() * 252 - 0.065) / (dr.std() * np.sqrt(252)) if dr.std() > 0 else np.nan
    r12 = eq.resample('ME').last().pct_change(12).dropna()
    # longest stretch below previous peak (months)
    under = (dd < 0).astype(int)
    grp = (under != under.shift()).cumsum()
    longest = under.groupby(grp).sum().max() / 21 if under.any() else 0
    return dict(name=name, CAGR=cagr, MaxDD=dd.min(), Sharpe=sharpe,
                pos_months=(m > 0).mean(), pos_quarters=(q > 0).mean(), pos_years=(y > 0).mean(),
                worst_month=m.min(), best_month=m.max(), median_month=m.median(),
                worst_12m=r12.min(), pos_12m=(r12 > 0).mean(), longest_underwater_m=longest,
                final=eq.iloc[-1])
