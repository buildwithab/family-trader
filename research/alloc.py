import numpy as np, pandas as pd
W='/home/claude/work/'
def mret(f):
    e = pd.read_csv(W+f, index_col=0, parse_dates=True).iloc[:, 0]
    return e.resample('ME').last().pct_change().dropna()
def chain(a, b):
    a = mret(a); b = mret(b); return pd.concat([a[a.index < b.index[0]], b])
mom = chain('eq_OOS_MOM_TOP20.csv', 'eq_MOM_TOP20_ME.csv')
vcp = chain('eq_OOS_VCP_MKT.csv', 'eq_VCP_MKT.csv')
nif = chain('eq_OOS_NIFTY50.csv', 'eq_NIFTY50.csv')
dm = pd.read_csv(W+'eq_X_dualmom_spliced.csv', index_col=0, parse_dates=True).iloc[:,0].pct_change().dropna()
# post-tax approximation for dual momentum: 25% of positive calendar-year return in years with a switch (assume ~every year)
dm_y = (1+dm).groupby(dm.index.year).prod()-1
adj = {y: (1 - 0.25) if v > 0 else 1.0 for y, v in dm_y.items()}
dm_pt = dm.copy()
for y in dm_y.index:
    m = dm.index.year == y
    if dm_y[y] > 0:  # scale monthly returns so yearly gain shrinks by 25%
        target = dm_y[y] * 0.75; f = (1+target)**(1/m.sum()) / ((1+dm_y[y])**(1/m.sum()))
        dm_pt[m] = (1+dm[m])*f - 1
R = pd.concat([mom.rename('mom'), vcp.rename('vcp'), dm_pt.rename('dm'), nif.rename('nifty')], axis=1, sort=True).dropna()
R = R.loc['2007-11':]
print('months', len(R), R.index[0].date(), R.index[-1].date())
print('correlations (monthly):'); print(R.corr().round(2))
def blend(ws):
    out=[]; w=dict(ws)
    for d,row in R.iterrows():
        if d.month==1: w=dict(ws)
        out.append(sum(w[k]*row[k] for k in w)); tot=sum(w[k]*(1+row[k]) for k in w); w={k:w[k]*(1+row[k])/tot for k in w}
    return pd.Series(out,index=R.index)
combos = {
 'Nifty only': {'nifty':1}, 'Momentum only': {'mom':1}, 'VCP only': {'vcp':1}, 'Gold/Nifty dual-mom only': {'dm':1},
 'Mom/VCP 35/65': {'mom':.35,'vcp':.65}, 'Mom/VCP 50/50': {'mom':.5,'vcp':.5}, 'Mom/VCP 65/35': {'mom':.65,'vcp':.35}, 'Mom/VCP 80/20': {'mom':.8,'vcp':.2},
 'Mom/VCP/DM 40/30/30': {'mom':.4,'vcp':.3,'dm':.3}, 'Mom/VCP/DM 50/25/25': {'mom':.5,'vcp':.25,'dm':.25},
 'Mom/VCP/DM 34/33/33': {'mom':.34,'vcp':.33,'dm':.33}, 'Mom/VCP/DM 60/20/20': {'mom':.6,'vcp':.2,'dm':.2},
 'Mom/DM 50/50': {'mom':.5,'dm':.5}, 'Mom/DM 65/35': {'mom':.65,'dm':.35},
}
crash = {'2008 GFC': ('2007-11','2009-03'), '2018-20 smallcap+COVID': ('2018-01','2020-03'), 'COVID only': ('2020-02','2020-03'), '2024-26 momentum slump': ('2024-10','2026-03')}
rng = np.random.default_rng(11); rows=[]
for name, ws in combos.items():
    r = blend(ws); eq=(1+r).cumprod(); yrs=len(r)/12
    row = dict(combo=name, CAGR=eq.iloc[-1]**(1/yrs)-1, MaxDD=(eq/eq.cummax()-1).min())
    for nm,(a,b) in crash.items(): row[nm]=(1+r.loc[a:b]).prod()-1
    for yrs_ in (5,10):
        roll=(eq.pct_change(12*yrs_).dropna()+1)**(1/yrs_)-1; row['worst_%dy'%yrs_]=roll.min(); row['median_%dy'%yrs_]=roll.median()
    v=r.values; n=len(v); B=20000
    st=rng.integers(0,n-12,size=(B,10)); paths=np.stack([v[s:s+12] for s in st.ravel()]).reshape(B,120)
    cum=np.cumprod(1+paths,axis=1); fin=cum[:,-1]*10; dd=(cum/np.maximum.accumulate(cum,axis=1)-1).min(axis=1)
    f5=cum[:,59]*10
    row.update(p10_5y=np.percentile(f5,10), p50_5y=np.percentile(f5,50), p90_5y=np.percentile(f5,90),
               p10_10y=np.percentile(fin,10), p50_10y=np.percentile(fin,50), p90_10y=np.percentile(fin,90),
               ploss_10y=(fin<10).mean(), p_dd30_10y=(dd<-0.3).mean(), p_dd40_10y=(dd<-0.4).mean(), p_dd50_10y=(dd<-0.5).mean(), med_maxdd_10y=np.median(dd))
    rows.append(row)
T=pd.DataFrame(rows).set_index('combo'); pd.set_option('display.width',300)
print(T[['CAGR','MaxDD','worst_5y','median_5y','worst_10y','median_10y']].round(3).to_string())
print(T[list(crash)].round(3).to_string())
print(T[['p10_5y','p50_5y','p90_5y','p10_10y','p50_10y','p90_10y','ploss_10y','p_dd30_10y','p_dd40_10y','p_dd50_10y','med_maxdd_10y']].round(2).to_string())
T.to_csv(W+'alloc_results.csv')
print()
for name in ['Nifty only','Momentum only','Mom/VCP 50/50','Mom/VCP/DM 40/30/30','Mom/VCP/DM 34/33/33']:
    r=blend(combos[name]); eq=(1+r).cumprod(); dd=eq/eq.cummax()-1
    out=[]
    for a,b in [('2007-12','2010-12'),('2017-12','2021-12'),('2024-06','2026-10')]:
        e=eq.loc[a:b]; pk=e.idxmax() if False else None
        seg=eq.loc[:b]; start=eq.loc[a:b]; peak_date=eq.loc[:a].idxmax() if len(eq.loc[:a]) else start.index[0]
        # find trough within window and recovery date
        w=eq.loc[a:b]; pk_val=max(eq.loc[:a].max() if len(eq.loc[:a]) else 0, 0); pk_date=eq.loc[:w.idxmin()].idxmax(); pk_val=eq[pk_date]
        tr=w.idxmin(); rec=eq.loc[tr:][eq.loc[tr:]>=pk_val]
        out.append('%s->%s %.0f%%, recovered %s'%(pk_date.strftime('%b%y'),tr.strftime('%b%y'),(eq[tr]/pk_val-1)*100, rec.index[0].strftime('%b%y') if len(rec) else 'not yet'))
    print(name,'|',' ; '.join(out))
