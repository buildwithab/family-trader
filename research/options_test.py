"""Monthly Nifty option-selling tests 2016-2026 (hold to expiry):
 PS  = put credit spread: sell ~5% OTM put, buy ~10% OTM put (defined risk; capital = spread width)
 NP  = naked short put ~5% OTM (capital = 15% of notional, roughly SPAN+exposure margin)
 CC  = covered call: long Nifty, sell ~3% OTM call (capital = notional)
Prices: settlement prices on the first trading day of each month; expiry = last expiry in that month.
Costs: 1 index point slippage per leg + statutory; tax: F&O income at 30% slab on yearly net profit."""
import glob, io, re, zipfile, numpy as np, pandas as pd
R = '/home/claude/data_dl/nsedata/options/bhavcopy/'
nif = pd.read_csv('/home/claude/data_dl/nsedata/daily/indices/IDX_NSEI.csv', parse_dates=['date']).set_index('date').close
nif = nif[~nif.index.duplicated()]
rows = []
for f in sorted(glob.glob(R + '*/*/*.zip')):
    z = zipfile.ZipFile(f); x = pd.read_csv(z.open(z.namelist()[0]))
    if 'INSTRUMENT' in x.columns:
        x = x[(x.INSTRUMENT == 'OPTIDX') & (x.SYMBOL == 'NIFTY')]
        x = pd.DataFrame({'date': pd.to_datetime(x.TIMESTAMP, format='%d-%b-%Y'), 'exp': pd.to_datetime(x.EXPIRY_DT, format='%d-%b-%Y'),
                          'k': x.STRIKE_PR.astype(float), 'typ': x.OPTION_TYP, 'px': x.SETTLE_PR.astype(float), 'oi': x.OPEN_INT})
    else:
        x = x[(x.FinInstrmTp == 'IDO') & (x.TckrSymb == 'NIFTY')]
        x = pd.DataFrame({'date': pd.to_datetime(x.TradDt), 'exp': pd.to_datetime(x.XpryDt), 'k': x.StrkPric.astype(float),
                          'typ': x.OptnTp, 'px': x.SttlmPric.astype(float), 'oi': x.OpnIntrst})
    if x.empty: continue
    d = x.date.iloc[0]
    exps = sorted(x.exp.unique())
    same = [e for e in exps if e.year == d.year and e.month == d.month and (e - d).days >= 10]
    e = same[-1] if same else [e for e in exps if (e - d).days >= 10][0]
    o = x[(x.exp == e) & (x.oi > 0)]
    if d not in nif.index or e > nif.index[-1]: continue
    S = nif.loc[d]; ST = nif.loc[:e].iloc[-1]
    def pick(typ, target):
        c = o[o.typ == typ]; c = c.iloc[(c.k - target).abs().argsort()]
        return c.iloc[0]
    p1, p2, c1 = pick('PE', S * 0.95), pick('PE', S * 0.90), pick('CE', S * 1.03)
    slip = 1.0
    cr = (p1.px - slip) - (p2.px + slip)
    width = p1.k - p2.k
    ps = cr - (max(p1.k - ST, 0) - max(p2.k - ST, 0))
    np_ = (p1.px - slip) - max(p1.k - ST, 0)
    cc = (ST - S) + (c1.px - slip) - max(ST - c1.k, 0)
    rows.append(dict(date=d, exp=e, S=S, ST=ST, mkt=ST / S - 1, PS=ps / width, NP=np_ / (0.15 * S), CC=cc / S,
                     credit_pct=cr / width, k1=p1.k, k2=p2.k))
T = pd.DataFrame(rows).set_index('date')
T.to_csv('/home/claude/work2/options_monthly.csv')
for c in ['PS', 'NP', 'CC', 'mkt']:
    r = T[c]
    # yearly 30% tax on positive F&O income (CC long leg: treat whole thing as F&O-ish for simplicity)
    eq = (1 + r).cumprod()
    yrs = len(r) / 12
    yr = (1 + r).groupby(r.index.year).prod() - 1
    post = ((1 + yr.where(yr < 0, yr * 0.7)).prod()) ** (1 / yrs) - 1 if c != 'mkt' else np.nan
    dd = (eq / eq.cummax() - 1).min()
    print(f"{c:4s} months {len(r)}  win% {100*(r>0).mean():.0f}  avg {100*r.mean():+.2f}%  worst month {100*r.min():+.1f}%  "
          f"CAGR pre-tax {100*(eq.iloc[-1]**(1/yrs)-1):.1f}%  post-tax {100*post if post==post else float('nan'):.1f}%  maxDD {100*dd:.0f}%")
print(T.sort_values('PS').head(6)[['exp', 'mkt', 'PS', 'NP']].round(3))
