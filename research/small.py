import sys, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/bt')
from engine import *
import graham as G
P=load(); I=indicators(P); elig=eligible(P,I); rsp=rs_percentile(I,elig)
S,E=pd.Timestamp('2016-01-01'),pd.Timestamp('2026-10-19')
dates=P['adj'].index; dates=dates[(dates>=S)&(dates<=E)]; me=G.month_ends(dates)
for cap in [20000,50000,100000,300000,1000000,2000000]:
    out=[]
    for n in [5,10,20]:
        fn=lambda d,n=n:{s:1.0/n for s in rsp.loc[d].dropna().sort_values(ascending=False).head(n).index}
        Eq,T,B=G.run_rebalance(P,fn,me,S,E,tax=True,reweight=False,capital=cap)
        out.append('top%d %.1f%% (costs %.0f%% of start)'%(n,metrics(Eq,'')['CAGR']*100,B.costs/cap*100))
    print('momentum sleeve Rs%s: '%f'{cap:,}',' | '.join(out),flush=True)
