"""Weights x crash-rules grid, 19y history + 10y block bootstrap (common random numbers)."""
import numpy as np, pandas as pd, itertools, sys
sys.path.insert(0,'/home/claude/bt')
from engine import load_index
W='/home/claude/work/'
def mret(f):
    e=pd.read_csv(W+f,index_col=0,parse_dates=True).iloc[:,0]; return e.resample('ME').last().pct_change().dropna()
def chain(a,b):
    a=mret(a); b=mret(b); return pd.concat([a[a.index<b.index[0]],b])
mom=chain('eq_OOS_MOM_TOP20.csv','eq_MOM_TOP20_ME.csv'); vcp=chain('eq_OOS_VCP_MKT.csv','eq_VCP_MKT.csv')
dm=pd.read_csv(W+'eq_X_dualmom_spliced.csv',index_col=0,parse_dates=True).iloc[:,0].pct_change().dropna()
yr=(1+dm).groupby(dm.index.year).prod()-1
for y,v in yr.items():
    if v>0:
        m=dm.index.year==y; n=m.sum(); dm[m]=(1+dm[m])*((1+0.75*v)/(1+v))**(1/n)-1
n50=load_index('IDX_NSEI').resample('ME').last(); n500=load_index('IDX_CRSLDX').resample('ME').last()
nr=n50.pct_change().combine_first(n500.pct_change())
R=pd.concat([mom.rename('mom'),vcp.rename('vcp'),dm.rename('dm'),nr.rename('nif')],axis=1,sort=True).dropna().loc['2007-12':]
X=R.values  # months x 4
SW=0.01  # cost+tax drag per unit moved between sleeves on tactical shifts
def sim(paths, w0, rule):
    """paths: (B,T,4). returns wealth (B,T)."""
    B,T,_=paths.shape; w0=np.array(w0,float)
    val=np.tile(w0,(B,1)).astype(float)  # sleeve values, start total 1
    nif=np.ones(B); hist=[np.ones(B)]; peak=np.ones(B); out=np.empty((B,T)); mode=np.zeros(B,bool)
    for t in range(T):
        r=paths[:,t,:3]; val*= (1+r); nif=nif*(1+paths[:,t,3]); hist.append(nif.copy()); peak=np.maximum(peak,nif)
        tot=val.sum(1)
        if rule=='static':
            if t%12==11: val=tot[:,None]*w0
        elif rule=='band10':
            if np.any(True):
                off=np.abs(val/tot[:,None]-w0).max(1)>0.10; tt=t%12==11
                reb=off|tt; val[reb]=tot[reb,None]*w0
        elif rule in ('trend','crashbuy'):
            if rule=='trend':
                sma=np.mean(np.stack(hist[-10:]),0) if len(hist)>=10 else nif
                new=nif<sma
            else:
                dd=nif/peak-1
                new=np.where(mode, dd<-0.10, dd<-0.20)  # enter at -20%, leave when back within 10%
            if rule=='trend':
                wt=np.where(new[:,None], w0*np.array([0.5,1,1])+np.array([0,0,w0[0]*0.5]), w0)
            else:
                shift=min(0.15,w0[2]); wt=np.where(new[:,None], w0+np.array([shift,0,-shift]), w0)
            changed=new!=mode; mode=new
            doreb=changed|(t%12==11)
            moved=np.abs(val/tot[:,None]-wt).sum(1)/2
            val=np.where(doreb[:,None], (tot*(1-np.where(changed,SW*moved,0)))[:,None]*wt, val)
        out[:,t]=val.sum(1)
    return out
rng=np.random.default_rng(42); B=10000; T=120; n=len(X)
starts=rng.integers(0,n-12,size=(B,10))
P=np.stack([X[s:s+12] for s in starts.ravel()]).reshape(B,T,4)
H=X[None,:,:]
rows=[]
grid=[(m,v,100-m-v) for m in range(20,80,10) for v in range(0,60,10) if 100-m-v>=0 and 100-m-v<=50]
for (m,v,d) in grid:
    w=(m/100,v/100,d/100)
    for rule in ['static','band10','trend','crashbuy']:
        if rule=='crashbuy' and d==0: continue
        h=sim(H,w,rule)[0]; yrs=len(h)/12; hp=np.concatenate([[1],h])
        cagr=h[-1]**(1/yrs)-1; mdd=(hp/np.maximum.accumulate(hp)-1).min()
        g=sim(P,w,rule); fin=g[:,-1]*10; gp=np.concatenate([np.ones((B,1)),g],1); dd=(gp/np.maximum.accumulate(gp,1)-1).min(1)
        rows.append(dict(mom=m,vcp=v,dm=d,rule=rule,hist_CAGR=cagr,hist_maxDD=mdd,p5=np.percentile(fin,5),p10=np.percentile(fin,10),p50=np.percentile(fin,50),p90=np.percentile(fin,90),
                         p_loss=(fin<10).mean(),p_dd30=(dd<-0.3).mean(),p_dd40=(dd<-0.4).mean(),med_dd=np.median(dd)))
T_=pd.DataFrame(rows); T_.to_csv(W+'grid_results.csv',index=False)
pd.set_option('display.width',250)
print('combos',len(T_))
print('--- rule comparison at 40/30/30 and 50/25/25 and 50/50/0')
print(T_[((T_.mom==40)&(T_.vcp==30))|((T_.mom==50)&(T_.vcp==30)&(T_.dm==20))|((T_.mom==50)&(T_.vcp==50))].round(3).to_string())
c=T_[(T_.p_dd30<=0.15)].sort_values('p10',ascending=False); print('--- CONSERVATIVE (P(DD>30%)<=15%), best p10'); print(c.head(10).round(3).to_string())
a=T_[(T_.p_dd40<=0.20)].sort_values('p50',ascending=False); print('--- AGGRESSIVE (P(DD>40%)<=20%), best median'); print(a.head(10).round(3).to_string())
