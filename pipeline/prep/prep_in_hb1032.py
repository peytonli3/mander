"""Indiana HB 1032 (2025, rejected): the bill's text -> block file. Args: bill text (pypdf extract_text of data/raw/IN/HB1032.03.COMS.pdf), pl94171.zip, output."""
import re,zipfile,io,csv,sys
from collections import defaultdict,Counter
T=open(sys.argv[1]).read().split('\n')
i0=next(i for i,l in enumerate(T) if 'Sec. 1. The First Congressional' in l)
i1=next(i for i,l in enumerate(T) if 'SECTION 8. IC 3-11-1.5-4' in l)
L=[]
for l in T[i0:i1]:
    l=l.strip()
    if not l or 'EH 1032' in l or re.fullmatch(r'\d{1,2}',l): continue
    m=re.match(r'\d{1,2}\s+(.*)',l); assert m,l
    L.append(m[1])
# geography
co={};cs={};vt={};B={}
z=zipfile.ZipFile(sys.argv[2])
for raw in io.TextIOWrapper(z.open('ingeo2020.pl'),'latin-1'):
    f=raw.rstrip('\n').split('|')
    if f[2]=='050': co[f[9]]=f[87]
    elif f[2]=='060': cs[f[9]]=f[87]
    elif f[2]=='700': vt[f[9]]=f[87]
    elif f[2]=='750': B[f[9]]=(f[9][:5],f[17],f[77],int(f[90]))
print(len(co),len(cs),len(vt),len(B),sum(b[3] for b in B.values()))
print(list(co.items())[:2],list(cs.items())[:2],list(vt.items())[:2],list(B.items())[0])
n=lambda s:re.sub(r'[\s.]','',s).upper()
cid={n(v).removesuffix('COUNTY'):k for k,v in co.items()}
A=defaultdict(set);d=0;kind=None;c=None;buf=[];bad=[]
byC=defaultdict(list);byT=defaultdict(list);byV=defaultdict(list)
for g,(cc,t,v,p) in B.items(): byC[cc].append(g);byT[cc+t].append(g);byV[cc+v].append(g)
tn=defaultdict(dict);vn=defaultdict(lambda:defaultdict(list))
for k,v in cs.items(): tn[k[:5]][n(v).removesuffix('TOWNSHIP')]=k
for k,v in vt.items(): vn[k[:5]][n(v)].append(k)
cnt=Counter()
def flush():
    global buf
    for it in [x.strip() for x in ' '.join(buf).split(',')]:
        if not it: continue
        k=n(it);cnt[kind]+=1
        if kind=='C': gs=byC.get(cid.get(k.removesuffix('COUNTY')))
        elif kind=='T': gs=byT.get(tn[c].get(k.removesuffix('TOWNSHIP')))
        elif kind=='P':
            ks=vn[c].get(k,[])
            if not ks: ks=[q for nm,l in vn[c].items() if nm.endswith('-'+k) for q in l]   # Marion: "CENTER-15-01"
            if not ks: ks=vn[c].get(re.sub(r'([A-Z])(\d)$',r'\g<1>0\2',k),[])   # Greene: "RICHLAND 01"
            if len(ks)>1: print('ambiguous',it,ks)
            gs=byV.get(ks[0]) if len(ks)==1 else None
        else: gs=[k] if k in B and k[:5]==c else None
        if not gs: bad.append((d,kind,c,it));continue
        for g in gs: A[g].add(d)
    buf=[]
for l in L:
    if l.startswith('Sec.'):
        flush();d+=1;kind=None;continue
    if l=='following:' : continue
    if l=='COUNTIES:': flush();kind='C';continue
    m=re.fullmatch(r'(.+?) County (TOWNSHIPS|PRECINCTS|CENSUS BLOCKS):',re.sub(r'\s+',' ',l))
    if m: flush();kind={'T':'T','P':'P','C':'B'}[m[2][0]];c=cid[n(m[1])];continue
    assert ':' not in l,l
    buf.append(l)
flush()
print('districts',d,dict(cnt),'unmatched',bad)
mult=[g for g in A if len(A[g])>1];miss=[g for g in B if g not in A]
print('multi',len(mult),sum(B[g][3] for g in mult),Counter(tuple(sorted(A[g])) for g in mult))
print('missing',len(miss),sum(B[g][3] for g in miss),Counter((co[g[:5]],cs.get(g[:5]+B[g][1]),vt.get(g[:5]+B[g][2])) for g in miss))
P=Counter()
# a block the bill leaves out (IC 3-3-4-5 puts it with a neighboring district): the nearest listed block's district; only when nobody lives there
assert all(B[g][3]==0 for g in miss)
xy={}
for raw in io.TextIOWrapper(z.open('ingeo2020.pl'),'latin-1'):
    f=raw.split('|')
    if f[2]=='750' and miss and f[9][:5] in {g[:5] for g in miss}: xy[f[9]]=(float(f[92]),float(f[93])*.76)
for g in miss:
    near=sorted((h for h in xy if h in A and h not in miss),key=lambda h:(xy[h][0]-xy[g][0])**2+(xy[h][1]-xy[g][1])**2)[:6]
    print(g,'nearest',[sorted(A[h]) for h in near]); A[g]=set(A[near[0]])
miss=[]
for g in A:
    if len(A[g])==1:P[min(A[g])]+=B[g][3]
print(sorted(P.items()),sum(P.values()))
if not mult and not miss and not bad:
    with open(sys.argv[3],'w') as f:
        f.write('GEOID,CDFP\n');[f.write(f'{g},{min(A[g]):02d}\n') for g in sorted(B)]
    print('written')
