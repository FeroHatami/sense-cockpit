from batch import *
D=[];L=[]
for r,th in [(250,250),(200,300),(300,200),(150,350),(400,150),(250,400),(350,350),(500,250)]:
    for pm in [327]:
        D.append(mk(351,r,[("Be",th)],dict(p_foot=pm,t_foot=0.3,t_ramp=0.6,k=1,p_main=pm,e_frac=1))); L.append(f"R{r} Be{th} flat{pm}")
for r,th in [(250,250),(350,350),(500,250)]:
    for pm in [150,80]:
        D.append(mk(351,r,[("Be",th)],dict(p_foot=pm,t_foot=0.3,t_ramp=0.6,k=1,p_main=pm,e_frac=1))); L.append(f"R{r} Be{th} flat{pm}")
if __name__=="__main__": run(D,labels=L)
