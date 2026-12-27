"""(2026-12-25) First rescue after a state's precincts were split along more maps (maps_add2.sh): each U.S. House gerrymander setting whose old map
now misses its compactness limit by a hair gets that map back with a few border precincts moved. usage: nudge_maps.py ST (then regain_maps.py)"""
import sys,json,gzip,tempfile,shutil,numpy as np
src=open("pipeline/archive/regain_maps.py").read().split("lost=[q")[0]; exec(src[src.index("import sys"):])
import networkx as nx
lost=[q for q in A if A[q][0]-(Z[q][0] if q in Z else 0)>.02]
if not lost: print(ST,"nothing lost",flush=True);sys.exit()
bl=set(json.load(open(w/"piece_land_edges.json"))) if (w/"piece_land_edges.json").exists() else set()
G=nx.Graph((x[0],x[1]) for i,x in enumerate(E) if i not in bl);pop=np.array(p["pop"],float);tol=o.STATES[ST]["chambers"]["congress"]["pop_tolerance"];ideal=pop.sum()/k;co=np.array(p["county"])
pp=lambda s:float(np.asarray(plan_metrics(s[None].astype(np.uint8),k,ctx)["pp_mean"])[0])
splits=lambda s:float(np.asarray(plan_metrics(s[None].astype(np.uint8),k,ctx)["county_splits"])[0])
out=[]
for q in lost:
    tg,mg,c,lv=q;a=P0[A[q][1]].astype(int);lim=m["pp_floor_levels"]["county" if c else "off"][lv]
    def val(s):
        t=np.bincount(s,ctx.dem,k+1)[1:]/np.bincount(s,ctx.tp,k+1)[1:];t=t if tg=="dem" else 1-t;won=int((t>.5).sum())
        return (reach_count(t,mg)-.05*won)/.95 if mg else won
    base,v0,sp=pp(a),val(a),splits(a)
    for _ in range(12):
        if base>lim+.00006: break
        best=None
        for u in range(n):
            for d in {a[x] for x in (G.neighbors(u) if u in G else ())}-{a[u]}:
                s=a.copy();s[u]=d
                if abs(np.bincount(s,pop)[1:]/ideal-1).max()>tol or val(s)<v0-.01: continue
                y=pp(s)
                if y>base and (best is None or y>best[0]) and (not c or splits(s)<=sp) and nx.is_connected(G.subgraph(np.flatnonzero(s==a[u]))): best=(y,s)
        if not best: break
        base,a=best
    if base>lim: out.append(a.astype(np.uint8))
if out:
    T=Path(tempfile.mkdtemp());(T/F[0]).write_text(json.dumps({**m,"plans":[m["plans"][0]]*len(out)}))
    with gzip.open(T/F[1],"wb") as f: f.write(np.stack(out).tobytes())
    o.merge(ST,"congress",[w,T],w);shutil.rmtree(T)
Y=table(*load(w))
for q in lost: print("NUDGED",ST,*q,f"before {A[q][0]:.2f}, after the split {Z[q][0] if q in Z else 0:.2f}, now {Y[q][0] if q in Y else 0:.2f}",flush=True)
