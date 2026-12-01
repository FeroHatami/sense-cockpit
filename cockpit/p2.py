from batch import *
D=[];L=[]
kid=dict(shape='kidder',p_foot=0.48,t0=2.56,tc=13.99,q=3.28,p_main=269,e_frac=0.87)
for lay in [[("Be",32)],[("Al",5)],[("Al",10)],[("Al",20)],[("Al",40)],[("Al",80)],[("Be",15)],[("Be",50)]]:
    D.append(mk(351,477,lay,kid)); L.append("R477 "+str(lay))
if __name__=="__main__": run(D,labels=L)
