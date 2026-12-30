// Repair and smoothing for hull_polish.py: single-precinct border moves by simulated annealing. Populations over the
// limits and seats short of their vote floor are penalties here (the caller only keeps maps that meet them exactly);
// contiguity is a hard rule on every move: no district gets more pieces, over land or over all its links.
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
typedef int32_t i32;
static uint64_t s0, s1;
static inline uint64_t rnd(void){uint64_t a=s0,b=s1;s0=b;a^=a<<23;s1=a^b^(a>>17)^(b>>26);return s1+b;}
static inline double ru(void){return (rnd()>>11)*(1.0/9007199254740992.0);}
static i32 *mark=0,*queue=0,stamp=0,cap_n=0;
static void room(i32 n){if(n>cap_n){free(mark);free(queue);mark=calloc(n,4);queue=malloc(4*(size_t)n);cap_n=n;stamp=0;}}
// u's neighbors in district d (over these links) still meet without u; need1: u must have one
static int holds(const i32*x,const i32*adj,const i32*a,i32 u,i32 d,int need1){
  i32 first=-1,want=0;
  for(i32 e=x[u];e<x[u+1];e++)if(a[adj[e]]==d){if(first<0)first=adj[e];want++;}
  if(want==0)return !need1; if(want==1)return 1;
  stamp+=2; i32 W=stamp-1,S=stamp; // W: wanted, S: seen
  for(i32 e=x[u];e<x[u+1];e++)if(a[adj[e]]==d)mark[adj[e]]=W;
  mark[u]=S; mark[first]=S; want--; i32 h=0,t=0; queue[t++]=first;
  while(h<t&&want){i32 v=queue[h++];for(i32 e=x[v];e<x[v+1];e++){i32 w=adj[e];
    if(a[w]!=d||mark[w]==S)continue; if(mark[w]==W)want--; mark[w]=S; queue[t++]=w;}}
  return want==0;}
int pieces(i32 n,const i32*x,const i32*adj,const i32*a,i32 d){room(n);stamp+=2;i32 S=stamp;int c=0;
  for(i32 s=0;s<n;s++)if(a[s]==d&&mark[s]!=S){c++;i32 h=0,t=0;queue[t++]=s;mark[s]=S;
    while(h<t){i32 v=queue[h++];for(i32 e=x[v];e<x[v+1];e++){i32 w=adj[e];if(a[w]==d&&mark[w]!=S){mark[w]=S;queue[t++]=w;}}}}
  return c;}
static double WP=20,WP2=2000,WV=20,WV2=2000;
// splits over the cap (user, 2026-12-18: may be crossed along the way; finished maps must meet it): each costs what a
// district 1% of the ideal population out of range costs
static inline double f_spl(i32 s,i32 cap){return cap>=0&&s>cap?(s-cap)*(WP*0.01+WP2*0.0001):0;}
// even population (metrics.tidy_terms "pop"): W per district at the limit (TOL), in proportion below it
static double WE=0,TOL=1; void set_pop(double w,double tol){WE=w;TOL=tol;}
static inline double f_pop(double P,double lo,double hi,double id){double b=WE>0?WE*fmin(fabs(P/id-1)/TOL,1):0,e=P>hi?(P-hi)/id:P<lo?(lo-P)/id:0;return b+WP*e+WP2*e*e;}
static inline double f_vote(double D,double V,double thr,double top){double t=D/V,e=t>top?t-top:thr-t;return e>0?WV*e+WV2*e*e:0;}
// the ranking's seat term (2026-12-19, user: the repair rewards safer seats as the site's ranking does): span 0 ("Any", and
// +5..+20's small safety part): a won seat's margin / (margin + 10 points) (metrics.seat_safety); span < 0: win chance on the normal curve of width -span centered on c
// (In reach, 2026-12-24: the margin is counted from its own line, set_line)
static double LINE=0.5; void set_line(double t){LINE=t;}
// every setting but "Any" (user, 2026-12-24, metrics.line_safety): full credit up to AT, CUSH times that beyond it (set_cushion)
static double AT=1,CUSH=1; void set_cushion(double at,double c){AT=at;CUSH=c;}
static inline double safe(double D,double V,double span,double c){double t=D/V;
  if(span<0)return 0.5*(1+erf((t-c)/(-span)*M_SQRT1_2)); double m=t-LINE;if(m<=0)return 0;
  double q=m/(m+0.05); return q<=AT?q:AT+CUSH*(q-AT);}
// compactness as metrics.tidy_terms: cap (1 - e^(-c/cap)), a straight line below ZERO (0% on the site's scale; set_zero)
static double ZERO=0; void set_zero(double z){ZERO=z;}
static inline double f_comp(double S,i32 k,double w,double cap,double floor){double c=k/S;
  return -w*(cap>0?cap*(1-exp(-fmax(c,ZERO)/cap))+fmin(c-ZERO,0)*exp(-ZERO/cap):c)+(c<floor?100*(floor-c)+0.01:0);}
// a: districts 0..k-1. nx/nadj/nlen: all links (lengths); lx/ladj: land links; jx/jadj: links that count for staying joined.
double anneal(i32 n,i32 k,const i32*nx,const i32*nadj,const double*nlen,const i32*lx,const i32*ladj,const i32*jx,const i32*jadj,
  const double*pop,const double*dem,const double*tp,const double*area,const double*outer,const i32*county,i32 nc,i32 split_cap,
  double lo,double hi,const double*thr,const double*top,double wsafe,double zbase,double span,double wcomp,double ccap,double floor,
  const unsigned char*active,i32*a,int64_t steps,double T0,double T1,uint64_t seed,double pen,double wsafe2){
  room(n); s0=seed*0x9E3779B97F4A7C15ULL+1; s1=seed^0xD1B54A32D192ED03ULL; for(int i=0;i<20;i++)rnd();
  WP=WV=20*pen; WP2=WV2=2000*pen;
  double id=(lo+hi)/2,*P=calloc(5*(size_t)k,8),*D=P+k,*V=D+k,*A=V+k,*R=A+k; i32*cc=calloc((size_t)k*nc,4),*pr=calloc(nc,4);
  for(i32 u=0;u<n;u++){i32 d=a[u];P[d]+=pop[u];D[d]+=dem[u];V[d]+=tp[u];A[d]+=area[u];R[d]+=outer[u];
    if(cc[(size_t)d*nc+county[u]]++==0)pr[county[u]]++;
    for(i32 e=nx[u];e<nx[u+1];e++)if(a[nadj[e]]!=d)R[d]+=nlen[e];}
  i32 spl=0; for(i32 c=0;c<nc;c++)if(pr[c]>1)spl+=pr[c]-1;
  // wsafe2 (+5..+20, user 2026-12-20): "Any"'s safety curve for every seat won, on top of the win chances
  double S=0,Z=0,Z2=0; for(i32 d=0;d<k;d++){S+=R[d]*R[d]/(4*M_PI*A[d]);Z+=safe(D[d],V[d],span,zbase);Z2+=safe(D[d],V[d],0,0);}
  // the land links between two active districts (both directions), kept up to date: only those are drawn
  i32 M=lx[n],*pos=malloc(4*(size_t)M+4),*lst=malloc(4*(size_t)M+4),*own=malloc(4*(size_t)M+4),*rev=malloc(4*(size_t)M+4),m=0;
  for(i32 u=0;u<n;u++)for(i32 e=lx[u];e<lx[u+1];e++){own[e]=u;pos[e]=-1;rev[e]=-1;i32 v=ladj[e];
    for(i32 f=lx[v];f<lx[v+1];f++)if(ladj[f]==u){rev[e]=f;break;}
    if(a[u]!=a[v]&&active[a[u]]&&active[a[v]]){pos[e]=m;lst[m++]=e;}}
  double lam=steps>1?pow(T1/T0,1.0/steps):1,T=T0; int64_t acc=0;
  for(int64_t it=0;it<steps&&m;it++,T*=lam){
    i32 q=lst[rnd()%m],u=own[q],s=a[u],t=a[ladj[q]];
    double rs=-outer[u],rt=outer[u];
    for(i32 e=nx[u];e<nx[u+1];e++){i32 w=a[nadj[e]];double l=nlen[e];if(w==s){rs+=l;rt+=l;}else if(w==t){rs-=l;rt-=l;}else{rs-=l;rt+=l;}}
    double As=A[s]-area[u],At=A[t]+area[u]; if(As<=0||V[s]-tp[u]<=0)continue;
    double Rs=R[s]+rs,Rt=R[t]+rt;
    double Sn=S+(Rs*Rs/As-R[s]*R[s]/A[s]+Rt*Rt/At-R[t]*R[t]/A[t])/(4*M_PI);
    i32 c=county[u],dp=0; if(split_cap>=0){i32 np=pr[c]-(cc[(size_t)s*nc+c]==1)+(cc[(size_t)t*nc+c]==0);
      dp=(np>1?np-1:0)-(pr[c]>1?pr[c]-1:0);}
    double dE=f_comp(Sn,k,wcomp,ccap,floor)-f_comp(S,k,wcomp,ccap,floor)+f_spl(spl+dp,split_cap)-f_spl(spl,split_cap);
    dE+=f_pop(P[s]-pop[u],lo,hi,id)+f_pop(P[t]+pop[u],lo,hi,id)-f_pop(P[s],lo,hi,id)-f_pop(P[t],lo,hi,id);
    double Ds=D[s]-dem[u],Dt=D[t]+dem[u],Vs=V[s]-tp[u],Vt=V[t]+tp[u];
    dE+=f_vote(Ds,Vs,thr[s],top[s])+f_vote(Dt,Vt,thr[t],top[t])-f_vote(D[s],V[s],thr[s],top[s])-f_vote(D[t],V[t],thr[t],top[t]);
    double Zn=Z; if(wsafe>0){Zn+=safe(Ds,Vs,span,zbase)+safe(Dt,Vt,span,zbase)-safe(D[s],V[s],span,zbase)-safe(D[t],V[t],span,zbase);dE-=wsafe*(Zn-Z);}
    double Z2n=Z2; if(wsafe2>0){Z2n+=safe(Ds,Vs,0,0)+safe(Dt,Vt,0,0)-safe(D[s],V[s],0,0)-safe(D[t],V[t],0,0);dE-=wsafe2*(Z2n-Z2);}
    if(dE>0&&ru()>=exp(-dE/T))continue;
    if(!holds(lx,ladj,a,u,s,1)||!holds(jx,jadj,a,u,s,1))continue;
    a[u]=t;P[s]-=pop[u];P[t]+=pop[u];D[s]=Ds;D[t]=Dt;V[s]=Vs;V[t]=Vt;A[s]=As;A[t]=At;R[s]=Rs;R[t]=Rt;S=Sn;Z=Zn;Z2=Z2n;acc++;
    if(--cc[(size_t)s*nc+c]==0)pr[c]--; if(cc[(size_t)t*nc+c]++==0)pr[c]++; spl+=dp;
    for(i32 e=lx[u];e<lx[u+1];e++){i32 w=a[ladj[e]],on=w!=t&&active[w]; for(int z=0;z<2;z++){i32 g=z?rev[e]:e; if(g<0)continue;
      if(on&&pos[g]<0){pos[g]=m;lst[m++]=g;}else if(!on&&pos[g]>=0){i32 l=lst[--m];lst[pos[g]]=l;pos[l]=pos[g];pos[g]=-1;}}}
  }
  free(P);free(cc);free(pr);free(pos);free(lst);free(own);free(rev);return (double)acc;}
