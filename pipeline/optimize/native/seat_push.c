// The seat push (seats.py push): single-precinct border moves that move a party's votes out of the districts it gives up
// and into the ones it wants to win. hull_polish.c's move and hard rules, with other goals: every wanted district
// reaches its vote floor; votes in given-up districts cost wl per share point of 1, votes over a wanted district's floor
// cost ws (less), so votes flow from given-up to wanted districts and on to the ones still short.
#include "hull_polish.c"
// A compactness level to hold (seats.py add, user, 2026-12-28; 0: none): what the map is under it costs WLEV per point of 1.
static double LEV=0,WLEV=0;
void set_level(double level,double w){LEV=level;WLEV=w;}
static inline double f_lev(double c){return c<LEV?WLEV*(LEV-c):0;}
static inline double f_want(double D,double V,double thr,int want,double wl,double ws){double t=D/V; if(!want)return wl*t;
  double e=thr-t; return e>0?WV*e:-ws*e;}
double push(i32 n,i32 k,const i32*nx,const i32*nadj,const double*nlen,const i32*lx,const i32*ladj,const i32*jx,const i32*jadj,
  const double*pop,const double*own_,const double*tp,const double*area,const double*outer,const i32*county,i32 nc,i32 split_cap,
  double lo,double hi,const double*thr,const unsigned char*want,double wl,double ws,double wcomp,
  const unsigned char*active,i32*a,int64_t steps,double T0,double T1,uint64_t seed){
  room(n); s0=seed*0x9E3779B97F4A7C15ULL+1; s1=seed^0xD1B54A32D192ED03ULL; for(int i=0;i<20;i++)rnd();
  WV=40; WP=400; WP2=2000; // (straight in the votes, and populations far dearer: else districts far short push others over the limits)
  double id=(lo+hi)/2,*P=calloc(5*(size_t)k,8),*D=P+k,*V=D+k,*A=V+k,*R=A+k; i32 m=0;
  // county splits (split_cap >= 0: no move may take them over the cap; as in anneal)
  i32*cc=calloc((size_t)k*nc,4),*pr=calloc(nc,4);
  for(i32 u=0;u<n;u++){i32 d=a[u];P[d]+=pop[u];D[d]+=own_[u];V[d]+=tp[u];A[d]+=area[u];R[d]+=outer[u];
    if(cc[(size_t)d*nc+county[u]]++==0)pr[county[u]]++;
    for(i32 e=nx[u];e<nx[u+1];e++)if(a[nadj[e]]!=d)R[d]+=nlen[e];}
  i32 spl=0; for(i32 c=0;c<nc;c++)if(pr[c]>1)spl+=pr[c]-1;
  double S=0; for(i32 d=0;d<k;d++)S+=R[d]*R[d]/(4*M_PI*A[d]);
  i32 M=lx[n],*pos=malloc(4*(size_t)M+4),*lst=malloc(4*(size_t)M+4),*own=malloc(4*(size_t)M+4),*rev=malloc(4*(size_t)M+4);
  for(i32 u=0;u<n;u++)for(i32 e=lx[u];e<lx[u+1];e++){own[e]=u;pos[e]=-1;rev[e]=-1;i32 v=ladj[e];
    for(i32 f=lx[v];f<lx[v+1];f++)if(ladj[f]==u){rev[e]=f;break;}
    if(a[u]!=a[v]&&active[a[u]]&&active[a[v]]){pos[e]=m;lst[m++]=e;}}
  double lam=steps>1?pow(T1/T0,1.0/steps):1,T=T0; int64_t acc=0;
  #define FW(D_,V_,d) f_want(D_,V_,thr[d],want[d],wl,ws)
  for(int64_t it=0;it<steps&&m;it++,T*=lam){
    i32 q=lst[rnd()%m],u=own[q],s=a[u],t=a[ladj[q]];
    double rs=-outer[u],rt=outer[u];
    for(i32 e=nx[u];e<nx[u+1];e++){i32 w=a[nadj[e]];double l=nlen[e];if(w==s){rs+=l;rt+=l;}else if(w==t){rs-=l;rt-=l;}else{rs-=l;rt+=l;}}
    double As=A[s]-area[u],At=A[t]+area[u]; if(As<=0||V[s]-tp[u]<=0)continue;
    double Rs=R[s]+rs,Rt=R[t]+rt;
    double Sn=S+(Rs*Rs/As-R[s]*R[s]/A[s]+Rt*Rt/At-R[t]*R[t]/A[t])/(4*M_PI);
    i32 c=county[u],dp=0; if(split_cap>=0){i32 np=pr[c]-(cc[(size_t)s*nc+c]==1)+(cc[(size_t)t*nc+c]==0);
      dp=(np>1?np-1:0)-(pr[c]>1?pr[c]-1:0);}
    double Ds=D[s]-own_[u],Dt=D[t]+own_[u],Vs=V[s]-tp[u],Vt=V[t]+tp[u];
    double dE=-wcomp*(k/Sn-k/S)+f_lev(k/Sn)-f_lev(k/S)+f_spl(spl+dp,split_cap)-f_spl(spl,split_cap);
    dE+=f_pop(P[s]-pop[u],lo,hi,id)+f_pop(P[t]+pop[u],lo,hi,id)-f_pop(P[s],lo,hi,id)-f_pop(P[t],lo,hi,id);
    dE+=FW(Ds,Vs,s)+FW(Dt,Vt,t)-FW(D[s],V[s],s)-FW(D[t],V[t],t);
    if(dE>0&&ru()>=exp(-dE/T))continue;
    if(!holds(lx,ladj,a,u,s,1)||!holds(jx,jadj,a,u,s,1))continue;
    a[u]=t;P[s]-=pop[u];P[t]+=pop[u];D[s]=Ds;D[t]=Dt;V[s]=Vs;V[t]=Vt;A[s]=As;A[t]=At;R[s]=Rs;R[t]=Rt;S=Sn;acc++;
    if(--cc[(size_t)s*nc+c]==0)pr[c]--; if(cc[(size_t)t*nc+c]++==0)pr[c]++; spl+=dp;
    for(i32 e=lx[u];e<lx[u+1];e++){i32 w=a[ladj[e]],on=w!=t&&active[w]; for(int z=0;z<2;z++){i32 g=z?rev[e]:e; if(g<0)continue;
      if(on&&pos[g]<0){pos[g]=m;lst[m++]=g;}else if(!on&&pos[g]>=0){i32 l=lst[--m];lst[pos[g]]=l;pos[l]=pos[g];pos[g]=-1;}}}
  }
  free(P);free(cc);free(pr);free(pos);free(lst);free(own);free(rev);return (double)acc;}
