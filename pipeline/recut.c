// Redraw two neighboring districts from scratch (ReCom's move): a random spanning tree over both, cut where the two
// sides have legal populations; of all tries, the cut that scores best (vote floors first, then compactness) is kept.
// lw: added weight of a link (water links last: used only where land cannot join the two). Links inside a county are drawn into the tree first with weight cw, so cuts tend to follow county lines.
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
typedef int32_t i32;
typedef struct{double w;i32 u,v;}E;
static int cmp(const void*a,const void*b){double x=((const E*)a)->w,y=((const E*)b)->w;return x<y?-1:x>y;}
static i32 find(i32*p,i32 x){while(p[x]!=x){p[x]=p[p[x]];x=p[x];}return x;}
static double vf(double D,double V,double thr){double e=thr-D/V;return e>0?20*e+2000*e*e:0;}
// a: districts; p,q: the two; returns 1 and the new a, or 0 if no legal cut was found
int recut(i32 n,const i32*lx,const i32*ladj,const double*lw,const i32*nx,const i32*nadj,const double*nlen,const double*pop,const double*own,
  const double*tp,const double*area,const double*outer,const i32*county,double lo,double hi,double thrp,double thrq,double cw,
  i32*a,i32 p,i32 q,i32 tries,uint64_t seed){
  uint64_t s0=seed*0x9E3779B97F4A7C15ULL+7,s1=seed^0xD1B54A32D192ED03ULL;
  #define RN ({uint64_t x=s0,y=s1;s0=y;x^=x<<23;s1=x^y^(x>>17)^(y>>26);((s1+y)>>11)*(1.0/9007199254740992.0);})
  for(int i=0;i<20;i++)(void)RN;
  i32*id=malloc(4*(size_t)n),*nd=malloc(4*(size_t)n),m=0; for(i32 u=0;u<n;u++){id[u]=-1;if(a[u]==p||a[u]==q){id[u]=m;nd[m++]=u;}}
  size_t ne=0; for(i32 i=0;i<m;i++){i32 u=nd[i];for(i32 e=lx[u];e<lx[u+1];e++)if(ladj[e]>u&&id[ladj[e]]>=0)ne++;}
  E*ed=malloc(sizeof(E)*(ne+1)); i32*par=malloc(4*(size_t)m),*hd=malloc(4*(size_t)m),*nxt=malloc(8*(size_t)m+8),*to=malloc(8*(size_t)m+8);
  i32*ord=malloc(4*(size_t)m),*pa=malloc(4*(size_t)m),*tin=malloc(4*(size_t)m),*sz=malloc(4*(size_t)m);
  double*sp=malloc(8*(size_t)m); unsigned char*best=malloc(m),*side=malloc(m); double bs=1e300,T=0; int got=0;
  for(i32 i=0;i<m;i++)T+=pop[nd[i]];
  for(int t=0;t<tries;t++){
    size_t k=0; for(i32 i=0;i<m;i++){i32 u=nd[i];for(i32 e=lx[u];e<lx[u+1];e++){i32 v=ladj[e];if(v>u&&id[v]>=0){ed[k].u=i;ed[k].v=id[v];
      ed[k++].w=RN+lw[e]+(county[u]!=county[v]?cw:0);}}}
    qsort(ed,k,sizeof(E),cmp); for(i32 i=0;i<m;i++){par[i]=i;hd[i]=-1;}
    i32 c=0,x=0; for(size_t e=0;e<k&&c<m-1;e++){i32 A=find(par,ed[e].u),B=find(par,ed[e].v);if(A==B)continue;par[A]=B;c++;
      to[x]=ed[e].v;nxt[x]=hd[ed[e].u];hd[ed[e].u]=x++;to[x]=ed[e].u;nxt[x]=hd[ed[e].v];hd[ed[e].v]=x++;}
    if(c<m-1)break; // not joined over land
    // order the tree (depth first, so a subtree is a stretch of ord)
    i32 top=0,o=0,*st=par; st[top++]=0;pa[0]=-1; while(top){i32 u=st[--top];tin[u]=o;ord[o++]=u;for(i32 e=hd[u];e>=0;e=nxt[e])if(to[e]!=pa[u]){pa[to[e]]=u;st[top++]=to[e];}}
    for(i32 i=0;i<m;i++){sp[i]=pop[nd[i]];sz[i]=1;} for(i32 i=m-1;i>0;i--){i32 u=ord[i];sp[pa[u]]+=sp[u];sz[pa[u]]+=sz[u];}
    i32 nc=0; for(i32 i=0;i<m;i++)if(i!=0&&sp[i]>=lo&&sp[i]<=hi&&T-sp[i]>=lo&&T-sp[i]<=hi)nc++;
    if(!nc)continue; i32 pick=(i32)(RN*nc),r=-1; for(i32 i=1;i<m;i++)if(sp[i]>=lo&&sp[i]<=hi&&T-sp[i]>=lo&&T-sp[i]<=hi&&pick--==0){r=i;break;}
    if(r<0)continue; memset(side,0,m); for(i32 i=tin[r];i<tin[r]+sz[r];i++)side[ord[i]]=1;
    double D[2]={0,0},V[2]={0,0},A[2]={0,0},R[2]={0,0};
    for(i32 i=0;i<m;i++){i32 u=nd[i],s=side[i];D[s]+=own[u];V[s]+=tp[u];A[s]+=area[u];R[s]+=outer[u];
      for(i32 e=nx[u];e<nx[u+1];e++){i32 w=id[nadj[e]];if(w<0||side[w]!=s)R[s]+=nlen[e];}}
    if(V[0]<=0||V[1]<=0||A[0]<=0||A[1]<=0)continue;
    double f0=vf(D[0],V[0],thrp)+vf(D[1],V[1],thrq),f1=vf(D[1],V[1],thrp)+vf(D[0],V[0],thrq); int flip=f1<f0;
    double s=(flip?f1:f0)*50+(R[0]*R[0]/A[0]+R[1]*R[1]/A[1])/(4*M_PI);
    if(s<bs){bs=s;got=1;for(i32 i=0;i<m;i++)best[i]=side[i]^flip;}
  }
  if(got)for(i32 i=0;i<m;i++)a[nd[i]]=best[i]?q:p;
  free(id);free(nd);free(ed);free(par);free(hd);free(nxt);free(to);free(ord);free(pa);free(tin);free(sz);free(sp);free(best);free(side);
  return got;}
