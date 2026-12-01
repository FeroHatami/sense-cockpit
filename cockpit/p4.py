import json, agent
from batch import *
if __name__=="__main__":
    base=agent.champion(351)
    D=[];L=[]
    for r in [650,700,750,800,850,900,1000,1100]:
        D.append(agent.edit(base,{"r_dt_um":r})); L.append(f"R{r}")
    run(D,zoning="n200_d0.15",texit=24,labels=L,tag="351_Rscan_fine")
