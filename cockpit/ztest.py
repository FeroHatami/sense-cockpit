import json, time, engine, verify
from multiprocessing import Pool
def f(a):
    d,z,tx=a; t=time.time(); r=engine.run_design(d,zoning=z,texit_ns=tx,keep_dir='../runs/zt_%s_%d'%(z,d['r_dt_um'])); import re; st=open('../runs/zt_%s_%d/stdout.txt'%(z,d['r_dt_um'])).read(); return (z,tx,round(r['rhoR'],4),round(r['t_peak_ns'],2),round(time.time()-t,1),re.findall(r'istep\s+=\s+(\d+)',st))
if __name__=="__main__":
    c=verify.candidates(351,2,["Au+Al"])[0][2]
    b=verify.candidates(351,1,["Be"])[0][2]
    jobs=[(d,z,tx) for d in (c,b) for z,tx in [('n100_d0.15',20),('n150_d0.15',20),('n200_d0.1',20),('n200_d0.075',20)]]
    with Pool(8) as p:
        for x in p.map(f,jobs): print(x)
