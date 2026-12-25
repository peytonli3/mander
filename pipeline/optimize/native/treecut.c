// One cut for county_groups.py: a random spanning tree over a set of units that joins each county before crossing county
// lines, cut where one side holds t districts' worth of people and the other m - t. Each cut divides at most one county.
#include <stdlib.h>
#include <stdint.h>
typedef int32_t i32; typedef struct{double w;i32 u,v;}E;
static int cmp(const void*a,const void*b){double x=((const E*)a)->w,y=((const E*)b)->w;return x<y?-1:x>y;}
static i32 find(i32*p,i32 x){while(p[x]!=x){p[x]=p[p[x]];x=p[x];}return x;}
// m units, k links (u,v, cross: 1 if it crosses a county line); side out; returns t, or 0
int treecut(i32 m,i32 k,const i32*u,const i32*v,const double*cross,const double*pop,i32 d,double lo,double hi,i32 tries,uint64_t seed,i32*side){
  uint64_t s0=seed*0x9E3779B97F4A7C15ULL+7,s1=seed^0xD1B54A32D192ED03ULL;
  #define RN ({uint64_t x=s0,y=s1;s0=y;x^=x<<23;s1=x^y^(x>>17)^(y>>26);((s1+y)>>11)*(1.0/9007199254740992.0);})
  for(int i=0;i<20;i++)(void)RN;
  E*ed=malloc(sizeof(E)*(k+1)); i32*W=malloc(4*(size_t)(9*m+9)),*par=W,*hd=W+m,*pa=W+2*m,*tin=W+3*m,*sz=W+4*m,*ord=W+5*m,*st=W+6*m; i32*nx=malloc(8*(size_t)m+8),*to=malloc(8*(size_t)m+8);
  double*sp=malloc(8*(size_t)m),T=0; int got=0; for(i32 i=0;i<m;i++)T+=pop[i];
  for(i32 z=0;z<tries&&!got;z++){
    for(i32 e=0;e<k;e++){ed[e].u=u[e];ed[e].v=v[e];ed[e].w=RN+cross[e];} qsort(ed,k,sizeof(E),cmp);
    for(i32 i=0;i<m;i++){par[i]=i;hd[i]=-1;} i32 c=0,x=0;
    for(i32 e=0;e<k&&c<m-1;e++){i32 A=find(par,ed[e].u),B=find(par,ed[e].v);if(A==B)continue;par[A]=B;c++;
      to[x]=ed[e].v;nx[x]=hd[ed[e].u];hd[ed[e].u]=x++;to[x]=ed[e].u;nx[x]=hd[ed[e].v];hd[ed[e].v]=x++;}
    if(c<m-1)break;
    i32 top=0,o=0; st[top++]=0;pa[0]=-1; while(top){i32 a=st[--top];tin[a]=o;ord[o++]=a;for(i32 e=hd[a];e>=0;e=nx[e])if(to[e]!=pa[a]){pa[to[e]]=a;st[top++]=to[e];}}
    for(i32 i=0;i<m;i++){sp[i]=pop[i];sz[i]=1;} for(i32 i=m-1;i>0;i--){i32 a=ord[i];sp[pa[a]]+=sp[a];sz[pa[a]]+=sz[a];}
    i32 n=0,bi=-1,bt=0; for(i32 i=1;i<m;i++)for(i32 t=1;t<d;t++)if(sp[i]>=t*lo&&sp[i]<=t*hi&&T-sp[i]>=(d-t)*lo&&T-sp[i]<=(d-t)*hi){n++;if(RN*n<1){bi=i;bt=t;}}
    if(bi>=0){got=bt;for(i32 i=0;i<m;i++)side[i]=0;for(i32 i=tin[bi];i<tin[bi]+sz[bi];i++)side[ord[i]]=1;}
  }
  free(ed);free(W);free(nx);free(to);free(sp);return got;}
