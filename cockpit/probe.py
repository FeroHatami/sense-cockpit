import json,sys,engine,numpy as np
def probe(d,zoning='mid',texit=40,times=None,verbose=True):
    r=engine.run_design(d,zoning=zoning,texit_ns=texit,keep_dir='../runs/probe',ns_bout=4,dt_bout_ns=0.2)
    o=engine.read_fort10('../runs/probe/fort.10')
    nf={'score':400,'mid':200}.get(zoning,100)
    dyn=o['dyn']; t=dyn['TIME']*1e9; cmi=o['static']['CMI']
    x=dyn['X']; 
    rr=3*cmi[nf]/(4*np.pi*x[:,nf]**2)
    k=int(np.argmax(rr))
    print({a:(round(b,3) if isinstance(b,float) else b) for a,b in r.items() if a not in('series',)})
    if not verbose: return r,o
    # history
    print(' t_ns   P_TW  Rdt_um  Rout_cr  rhoR   rho_c   rho_max  Pmax_Mb  Tc_eV  alpha  absfr')
    dE=np.gradient(dyn['LASER'])/np.maximum(np.gradient(dyn['TIME']),1e-30)*1e-19
    idx=sorted(set(list(np.searchsorted(t,np.arange(0,min(t[-1],25),1.0)))+[k-6,k-3,k,k+3]))
    for i in idx:
        if i<0 or i>=len(t): continue
        print(f"{t[i]:6.2f} {dE[i]:6.1f} {x[i,nf]*1e4:7.1f} {'':7s} {rr[i]:6.3f} {dyn['R'][i,0]:7.2f} {dyn['R'][i,:nf].max():8.2f} {dyn['PT'][i,:nf].max()*1e-12:8.1f} {dyn['TI'][i,0]:7.1f} {dyn['ALPHA'][i]:6.2f} {1-dyn['REF'][i]:5.2f}")
    print('profile at peak t=',t[k])
    sel=np.unique(np.linspace(0,nf-1,25).astype(int))
    for j in sel:
        rho=dyn['R'][k,j]; p=dyn['PT'][k,j]*1e-12
        print(f"  cell {j:4d} m/M {cmi[j+1]/cmi[nf]:5.2f} r_um {dyn['XC'][k,j]*1e4:7.2f} rho {rho:8.2f} P_Mb {p:10.1f} Ti {dyn['TI'][k,j]:8.1f} alpha {p/(2.17*rho**(5/3)):6.2f} v {dyn['V'][k,j]*1e-5:7.1f}")
    return r,o
if __name__=='__main__':
    d=json.load(open(sys.argv[1])); probe(d, sys.argv[2] if len(sys.argv)>2 else 'mid')
