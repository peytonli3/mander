"""(2026-12-25: regain.py for the states whose precincts were split along more maps, maps_add2.sh: backup before-maps, ported by parent.)
(2026-12-24) Settings that lost 0.1+ seats past the line in a state's polish (a more compact map raised the levels' minimums): search only
those, from the state's nearest maps, at the new minimum: up to 3 starts, 2 one-minute searches each. usage: regain.py ST
Maps before the polish: data/backup/before-maps/<ST>; before this: data/backup/regain/<ST>."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import sys,json,gzip,tempfile,shutil,subprocess,os,numpy as np
import optimize as o
from metrics import PlanContext,plan_metrics,tidy_from_meta,reach_count
ST=sys.argv[1];w=Path(f"data/trial/{ST}");F=("optimized_congress.json","optimized_congress.bin.gz");p=json.load(open(w/"precincts.json"));E=json.load(open(w/"graph.json"));n=p["n"];ctx=PlanContext(p,E)
def load(d):
    m=json.load(open(Path(d)/F[0]));k=m.get("n_precincts",n);x=np.frombuffer(gzip.open(Path(d)/F[1]).read(),np.uint8).reshape(len(m["plans"]),k)
    for u in p["split_pieces"]["parent"][len(p["split_pieces"]["parent"])-(n-k):] if n>k else []: x=np.concatenate([x,x[:,[u]]],axis=1)  # (pieces split off since)
    return m,x.copy()
def table(m,P):
    r={};k=m["seats"]
    for i,(e,a) in enumerate(zip(m["plans"],P)):
        if e["kind"]!="gerrymander" or e.get("rank"): continue
        t=np.bincount(a,ctx.dem,k+1)[1:]/np.bincount(a,ctx.tp,k+1)[1:];t=t if e["target"]=="dem" else 1-t;won=int((t>.5).sum())
        L=m["pp_floor_levels"]["county" if e["county"] else "off"];r[e["target"],e["margin"],bool(e["county"]),min(range(len(L)),key=lambda j:abs(L[j]-(e["pp_floor"] or 0)))]=((float(reach_count(t,e["margin"])-.05*won)/.95 if e["margin"] else won),i)
    return r
m0,P0=load(f"data/backup/{os.environ.get('MAPS_BACKUP','before-maps')}/{ST}/web");m,P=load(w);A,Z=table(m0,P0),table(m,P);k=m["seats"]
lost=[q for q in A if A[q][0]-(Z[q][0] if q in Z else 0)>.1]
if not lost: print(ST,"nothing lost",flush=True);sys.exit()
B=Path(f"data/backup/regain-maps/{ST}");B.mkdir(parents=True,exist_ok=True);[shutil.copy2(w/x,B/x) for x in F]
st=o.STATES[ST];cfg=st["optimize"];tw=tidy_from_meta(cfg,m,P,ctx);bf=w/"piece_land_edges.json";tmp=tempfile.mkdtemp(prefix="mander-regain-");jobs=[]
for q in lost:
    tg,mg,c,lv=q;fl=m["pp_floor_levels"]["county" if c else "off"][lv];S=[P0[A[q][1]]]+[P[Z[x][1]] for x in ((tg,mg,c,lv-1),q) if x in Z];S=[np.frombuffer(b,np.uint8) for b in dict.fromkeys(s.tobytes() for s in S)]
    for a in S:
        for r in range(4):
            obj={"objective":"mander","goal":"seats","target":tg,"margin":mg,"pp_floor":fl*1.0002,"safety_weight":tw["safety"],"line_safety":1,"safety_per_seat":0,"pp_weight":tw["pp_mean"],"pp_cap":tw.get("pp_cap",0.),"pp_zero":tw.get("pp_zero",0.),
                 "water_weight":tw.get("water",0.) if o.has_water(cfg,p,E) else 0.,"water_cap":tw.get("water_cap",1.),"water_cap_min":tw.get("water_cap_min",0.)}
            obj.update({f"{x}_weight":cfg["seat_weights"][x] for x in("progress","safety","packing")})
            j=dict(p=p,edges=E,blocked=json.loads(bf.read_text()) if bf.exists() else [],tol=st["chambers"]["congress"]["pop_tolerance"],seats=k,burst_length=cfg["burst_length"],binary=o.rustrecom_binary(),tmp=tmp,chunk_steps=500,level_max_steps=10**6,min_improvement=cfg["min_improvement"],patience=10**6,seconds=int(os.environ.get("REGAIN_SECONDS",60)),id=f"g{len(jobs)}",objective=obj,region_weight=0,start=a.copy(),max_steps=10**6,seed=82000+100*len(jobs))
            if c: obj["county_col"]="county";j.update(max_splits=m["county_split_cap"],region_weight=cfg["county_region_weight"])
            jobs.append(j)
res=o.run_all(jobs,"regain");out=np.stack([np.asarray(res[j["id"]][0][1]).astype(np.uint8) for j in jobs]);T=Path(tempfile.mkdtemp())
(T/F[0]).write_text(json.dumps({**m,"plans":[m["plans"][Z[lost[0]][1] if lost[0] in Z else 0]]*len(out)}))
with gzip.open(T/F[1],"wb") as f:f.write(out.tobytes())
o.merge(ST,"congress",[w,T],w);shutil.rmtree(T);shutil.rmtree(tmp,ignore_errors=True);Y=table(*load(w))
for q in lost: print("RES",ST,*q,f"before {A[q][0]:.2f}, after polish {Z[q][0] if q in Z else 0:.2f}, now {Y[q][0] if q in Y else 0:.2f}",flush=True)
subprocess.run([sys.executable,"-W","ignore","pipeline/build/coarse_shapes.py",str(w)],stdout=subprocess.DEVNULL)
