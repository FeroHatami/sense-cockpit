from batch import *
D=[];L=[]
for au in [2,5,10,20]:
    for al in [20,60]:
        for name,kid in [("K14",dict(shape='kidder',p_foot=1.0,t0=1.5,tc=14.5,q=3.0,p_main=324,e_frac=1.0)),
                         ("K10",dict(shape='kidder',p_foot=5.0,t0=0.5,tc=10,q=2.0,p_main=324,e_frac=1.0)),
                         ("flat80",dict(p_foot=80,t_foot=0.3,t_ramp=0.6,k=1,p_main=80,e_frac=1)),
                         ("ramp",dict(p_foot=3,t_foot=1.0,t_ramp=8,k=1.0,p_main=150,e_frac=1))]:
            D.append(mk(351,450,[("Au",au),("Al",al)],kid)); L.append(f"R450 Au{au} Al{al} {name}")
if __name__=="__main__": run(D,labels=L,tag="351_AuAl_probe")
