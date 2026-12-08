import sys, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/bt')
from engine import *
import minervini as M, graham as G
P=load(); I=indicators(P); nifty=load_index()
res=[]
for sk in [0.0,0.1,0.25]:
    c=[]
    for seed in range(8 if sk else 1):
        E,T,B=M.run('VCP',True,P=P,I=I,nifty=nifty,skip=sk,seed=seed); c.append(metrics(E,'')['CAGR'])
    print('VCP skip %d%% of signals: CAGR min %.1f%% median %.1f%% max %.1f%%'%(sk*100,min(c)*100,np.median(c)*100,max(c)*100),flush=True)
elig=eligible(P,I); rsp=rs_percentile(I,elig)
dates=P['adj'].index; dates=dates[(dates>=M.START)&(dates<=M.END)]
me=G.month_ends(dates)
for lag in [0,1,3,5]:
    rd=[dates[min(dates.get_loc(d)+lag,len(dates)-1)] for d in me]
    sig={d2: d for d,d2 in zip(me,rd)}  # rank on month-end, execute lag days later
    fn=lambda d: {s:0.05 for s in rsp.loc[sig[d]].dropna().sort_values(ascending=False).head(20).index}
    E,T,B=G.run_rebalance(P,fn,rd,M.START,M.END,tax=True,reweight=False)
    print('Momentum executed %d trading days late: CAGR %.1f%%'%(lag,metrics(E,'')['CAGR']*100),flush=True)
