exec(open('/tmp/r2.py').read().split("for check in")[0].split('eval_fn("BH",bh)')[0])
eval_fn("BH",bh); eval_fn("CASH",cashf)
def momw(s,t,lb,start):
    return math.log(C[s][t]/C[s][t-lb]) if t-lb>=start else None
def make(check=6,confirm=1,step=0.35,band=0.1,expo_map=((0.002,1.0),(-0.005,0.75),(-0.02,0.45),(-9,0.15)),tilt=0.1,init=1.0,first=6):
    st={'target':None,'pend':False,'up':0}
    def med12(t,start):
        lb=min(12,max(1,t-start)); return statistics.median([momw(s,t,lb,start) or 0 for s in SYMS])
    def weights(t,start,expo):
        raw={}
        for s in SYMS:
            sc=sum(((momw(s,t,l,start) or 0)/math.sqrt(l)) for l in (6,12,24))/3
            raw[s]=math.exp(tilt*sc/max(vol(s,t),0.004))
        tot=sum(raw.values()); return {s:min(expo*raw[s]/tot,0.25) for s in SYMS}
    def fn(t,start,pos,cash,eq):
        age=t-start
        if age==0: st['target']={s:init/7 for s in SYMS}; return st['target']
        if st['pend']: st['pend']=False; return st['target']
        if age<first or age%check!=0: return None
        med=med12(t,start); expo=expo_map[-1][1]
        for th,v in expo_map:
            if med>th: expo=v; break
        cur=sum(st['target'].values())
        if expo>cur+0.01:
            st['up']+=1
            if st['up']<=confirm: return None
            expo=min(expo,cur+step)
        else: st['up']=0
        if abs(expo-cur)<band: return None
        st['target']=weights(t,start,expo); st['pend']=True; return st['target']
    return fn
eval_fn("final(hist-reset)",make())
for conf in (0,1,2):
 for step in (0.25,0.35,0.5,1.0):
  eval_fn(f"conf{conf} step{step}",make(confirm=conf,step=step))
for check in (4,6,8,12):
  eval_fn(f"check{check}",make(check=check))
for name,em in [("aggro",((0,1.0),(-0.01,0.6),(-9,0.2))),("deep",((0.005,1.0),(0,0.7),(-0.01,0.4),(-9,0.1))),
 ("floor30",((0.002,1.0),(-0.005,0.8),(-0.02,0.55),(-9,0.3))),("binary",((0,1.0),(-9,0.25)))]:
  eval_fn(name,make(expo_map=em))
for init in (0.7,0.85,1.0):
  eval_fn(f"init{init}",make(init=init))
for first in (3,6,12):
  eval_fn(f"first{first}",make(first=first))
print("--- combos ---")
deep=((0.005,1.0),(0,0.7),(-0.01,0.4),(-9,0.1))
mid=((0.003,1.0),(0,0.75),(-0.012,0.45),(-9,0.15))
for nm,em in [("deep",deep),("mid",mid)]:
 for check in (6,12):
  for init in (0.85,1.0):
   eval_fn(f"{nm} check{check} init{init}",make(check=check,expo_map=em,init=init))
print("--- crash guard ---")
def make_crash(thresh=-0.035,check=12):
    base=make(check=check,expo_map=((0.005,1.0),(0,0.7),(-0.01,0.4),(-9,0.1)))
    # wrap: need internal target; instead reimplement via make with first=6 check=6 but band large? simpler: monkey via closure copy
    return base
# direct variant: check6 but only de-risk on non-12 checks if med6<thresh, else skip
def make2(crash=None):
    st={'target':None,'pend':False,'up':0}
    em=((0.005,1.0),(0,0.7),(-0.01,0.4),(-9,0.1))
    def weights(t,start,expo):
        raw={s:math.exp(0.1*sum(((momw(s,t,l,start) or 0)/math.sqrt(l)) for l in (6,12,24))/3/max(vol(s,t),0.004)) for s in SYMS}
        tot=sum(raw.values()); return {s:min(expo*raw[s]/tot,0.25) for s in SYMS}
    def fn(t,start,pos,cash,eq):
        age=t-start
        if age==0: st['target']={s:1/7 for s in SYMS}; return st['target']
        if st['pend']: st['pend']=False; return st['target']
        if age<6: return None
        cur=sum(st['target'].values())
        if crash is not None and age%12!=0:
            med6=statistics.median([momw(s,t,6,start) or 0 for s in SYMS])
            if med6<crash and cur>0.25:
                st['target']=weights(t,start,0.1); st['pend']=True; st['up']=0; return st['target']
            return None
        if age%12!=0: return None
        lb=min(12,age); med=statistics.median([momw(s,t,lb,start) or 0 for s in SYMS])
        expo=em[-1][1]
        for th,v in em:
            if med>th: expo=v; break
        if expo>cur+0.01:
            st['up']+=1
            if st['up']<=1: return None
            expo=min(expo,cur+0.35)
        else: st['up']=0
        if abs(expo-cur)<0.1: return None
        st['target']=weights(t,start,expo); st['pend']=True; return st['target']
    return fn
eval_fn("deep12 nocrash",make2(None))
for th in (-0.025,-0.035,-0.05):
    eval_fn(f"deep12 crash{th}",make2(th))
print("--- baselines approx ---")
def mom_base(t,start,pos,cash,eq):
    age=t-start
    if age==24 or (age>24 and age%24==0):
        ranked=sorted(SYMS,key=lambda s:-(momw(s,t,24,start) or -9))[:3]
        return {s:(0.25 if s in ranked else 0) for s in SYMS}
    return None
eval_fn("BH",bh); eval_fn("momentum24-top3-approx",mom_base)
