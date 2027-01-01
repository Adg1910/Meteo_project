const D = __DATA__;
const $ = id => document.getElementById(id);
let modello=Object.keys(D.modelli)[0];
Object.assign(D,D.modelli[modello]);
const CURVE = [
 ["T","Temperatura","#d62728","Temperatura dell'aria alle varie quote. Dove cresce salendo c'è un'inversione: strato stabile che blocca i moti verticali."],
 ["Td","Punto di rugiada","#2ca02c","Temperatura a cui l'aria diventa satura. Vicina a T: aria umida, probabili nubi. Lontana: aria secca."],
 ["P","Particella","var(--ink)","Percorso di una bolla d'aria sollevata dal suolo: adiabatica secca fino all'LCL, poi satura. A destra di T è più calda e sale da sola."],
 ["nubi","Nubi e nebbia","#8795a5","Copertura dal modello selezionato (totale, basse, medie, alte); quota degli strati stimata dove l'umidità relativa supera il 70%, nebbia con aria satura e vento debole al suolo."],
 ["Tw","Bulbo umido","#00bcd4","Temperatura raggiunta dall'aria per sola evaporazione. Vicino a 0 °C la precipitazione può essere nevosa."],
 ["CAPE","Area CAPE","#ff9896","Energia disponibile per la convezione. Più è ampia, più forti possono essere le correnti ascendenti."],
 ["CIN","Area CIN","#9ec5fe","Energia che inibisce il sollevamento: va vinta perché parta il temporale."],
 ["iso","Isoterme","#b0b0b0","Linee a temperatura costante, inclinate a 45°. In azzurro lo zero termico."],
 ["dry","Adiabatiche secche","#c98a4b","Raffreddamento di una particella non satura che sale (circa 9,8 °C/km)."],
 ["moist","Adiabatiche sature","#3a8fb7","Raffreddamento di una particella satura: più lento, perché la condensazione libera calore."],
 ["mix","Rapporto di mescolanza","#8a63b8","Linee a contenuto di vapore costante (g/kg). Da Td al suolo indicano dove avviene la condensazione."],
 ["vento","Barbe del vento","var(--muted)","Indicano la provenienza del vento. Mezza barba 5 nodi, barba intera 10, triangolo 50."]
];
const vis = Object.fromEntries(CURVE.map(c => [c[0], c[0]!=="Tw"]));

/* termodinamica */
const RD=287.04, CP=1005, LV=2.501e6, K=273.15;
const es = t => 6.112*Math.exp(17.67*t/(t+243.5));
const ws = (p,t) => 0.622*es(t)/Math.max(p-es(t),1);
const tdDaE = e => {
  const safeE = Math.max(e, 1e-6);
  const ln = Math.log(safeE/6.112);
  return 243.5*ln/(17.67-ln);
};
const tv = (t,w) => (t+K)*(1+w/0.622)/(1+w);
function gamma(p,t){ const T=t+K, w=ws(p,t); return (RD*T+LV*w)/(p*(CP+LV*LV*w*0.622/(RD*T*T))); }
function interp(prof,key,p){
  const a=prof.p;
  if(p>a[0]+1e-6 || p<a[a.length-1]-1e-6 || isNaN(p)) return NaN;
  if(p>=a[0]) return prof[key][0];
  if(p<=a[a.length-1]) return prof[key][a.length-1];
  let i=1; while(i<a.length-1 && a[i]>p) i++;
  const f=Math.log(a[i-1]/p)/Math.log(a[i-1]/a[i]);
  return prof[key][i-1]+f*(prof[key][i]-prof[key][i-1]);
}
function profilo(c){
  const o={p:[c.sp],t:[c.t2],td:[c.d2],u:[c.u10*1.94384],v:[c.v10*1.94384],r:[ur(c.t2,c.d2)]};
  D.livelli.forEach((p,i)=>{ if(p<c.sp){
    const rh=Math.min(Math.max(c.r[i],0),100);
    const q=Math.max(c.q[i],0), e=q*p/(0.622+0.378*q);
    o.r.push(rh);
    o.p.push(p); o.t.push(c.t[i]); o.td.push(tdDaE(e)); o.u.push(c.u[i]*1.94384); o.v.push(c.v[i]*1.94384);
  }});
  return o;
}
function analizza(s,t0,td0){
  const p0=s.p[0], Tk=t0+K, Dk=Math.min(td0,t0)+K;
  const TL=1/(1/(Dk-56)+Math.log(Tk/Dk)/800)+56, pL=p0*Math.pow(TL/Tk,CP/RD), w0=ws(p0,Math.min(td0,t0));
  const par=[]; let t=TL-K, prec=pL;
  for(let p=p0;p>=100;p-=2){
    let tp,w;
    if(p>=pL){ tp=Tk*Math.pow(p/p0,RD/CP)-K; w=w0; }
    else {
      const dp=p-prec; // negativo quando p scende
      const k1=gamma(prec,t);
      const pMid=prec+dp/2;
      const tMid=t+k1*dp/2;
      t+=dp*gamma(pMid,tMid);
      prec=p;
      tp=t;
      w=ws(p,t);
    }
    const te=interp(s,"t",p), de=interp(s,"td",p);
    par.push({p,t:tp,te,b:tv(tp,w)-tv(te,ws(p,de))});
  }
  let iL=par.findIndex((q,i)=>q.p<=pL && q.b>0), iE=-1, cape=0, cin=0;
  if(iL>=0) par.forEach((q,i)=>{ if(i>=iL && q.b>0) iE=i; });
  par.forEach((q,i)=>{ if(!i) return; const a=RD*q.b*Math.log(par[i-1].p/q.p);
    q.tipo=null;
    if(iL>=0 && i>=iL && i<=iE && q.b>0){ cape+=a; q.tipo="CAPE"; }
    else if(iL>=0 && i<iL && q.b<0){ cin+=a; q.tipo="CIN"; }
  });
  const v=(k,p)=>interp(s,k,p);
  let pw=0; for(let i=1;i<s.p.length;i++){
    const q=j=>{const w=ws(s.p[j],s.td[j]); return w/(1+w);};
    pw+=(q(i)+q(i-1))/2*(s.p[i-1]-s.p[i])*100/9.81;
  }
  const a500=par.reduce((m,q)=>Math.abs(q.p-500)<Math.abs(m.p-500)?q:m);
  return {par,pL,cape,cin:iL>=0?cin:NaN,lfc:iL>=0?par[iL].p:NaN,el:iE>=0&&iE<par.length-1?par[iE].p:NaN,
    li:v("t",500)-a500.t, k:v("t",850)-v("t",500)+v("td",850)-(v("t",700)-v("td",700)),
    tt:v("t",850)+v("td",850)-2*v("t",500), pw};
}
function quota(s,p){
  if(isNaN(p) || p>s.p[0]) return NaN;
  let z=0, pa=s.p[0], Ta=tv(s.t[0],ws(pa,s.td[0]));
  for(let q=pa;q>p;){
    q=Math.max(q-10,p);
    const Tb=tv(interp(s,"t",q),ws(q,interp(s,"td",q)));
    z+=RD/9.81*(Ta+Tb)/2*Math.log(pa/q);
    pa=q; Ta=Tb;
  }
  return z;
}

/* nubi e nebbia: stime euristiche da T, Td e vento */
const ur=(t,td)=>100*es(td)/es(t);
function nubi(s,a,m){
  const p0=s.p[0], u0=ur(s.t[0],s.td[0]), vento=Math.hypot(s.u[0],s.v[0]), strati=[];
  let suolo=null, inizio=p0;
  if(u0>=95 && vento<=7){
    let p=p0; while(p-5>=700 && interp(s,"r",p-5)>=95) p-=5;
    const inv=interp(s,"t",Math.max(p0-50,700))>s.t[0];
    suolo={nome:"Nebbia"+(s.t[0]<0?" congelantesi":""),base:p0,top:Math.min(p,p0-5),nota:inv?"con inversione":""};
    inizio=suolo.top;
  } else if(u0>=85 && vento<=10) suolo={nome:"Foschia",nota:""};
  let c=null;
  const chiudi=()=>{ if(!c) return;
    const zb=quota(s,c.base), zt=quota(s,c.top);
    const sigma=c.base/p0, pc=sigma>.8?m.lcc:sigma>.45?m.mcc:m.hcc;
    if(pc<5){ c=null; return; }
    const alfa=pc>=88?.55:pc>=55?.4:pc>=30?.27:.15, esteso=pc>=55;
    // fasce ECMWF (sigma = p/p suolo): basse >0.8, medie 0.45-0.8, alte <0.45
    let nome;
    if(sigma>.45 && zt-zb>3000 && esteso) nome="Nembostrati";
    else if(sigma>.8) nome=!esteso?"Cumuli/Stratocumuli":zb<600?"Strati":"Stratocumuli";
    else if(sigma>.45) nome=esteso?"Altostrati":"Altocumuli";
    else nome=esteso?"Cirrostrati":pc>=30?"Cirrocumuli":"Cirri";
    strati.push({nome,alfa,base:c.base,top:c.top,zb,zt}); c=null;
  };
  for(let p=inizio;p>=200;p-=10){
    const u=interp(s,"r",p);
    if(u>=70){ c=c||{base:p,top:p,max:0}; c.top=p; c.max=Math.max(c.max,u); } else chiudi();
  }
  chiudi();
  let conv=null;
  if(a.cape>=100 && a.cin>-50 && !isNaN(a.lfc)){
    const top=isNaN(a.el)?100:a.el, tt=interp(s,"t",top);
    conv={nome:tt<-20&&a.cape>=300?"Cumulonembi":"Cumuli",base:a.pL,top,zb:quota(s,a.pL),zt:quota(s,top)};
  }
  return {suolo,strati,conv};
}

/* parametri aggiuntivi */
function bulbo(p,t,td){
  const w=ws(p,td); let a=td, b=t;
  for(let i=0;i<30;i++){ const c=(a+b)/2; if(ws(p,c)-w>CP/LV*(t-c)) b=c; else a=c; }
  return (a+b)/2;
}
const dalLivello=(s,p0)=>{
  const o={p:[p0]}; for(const k of ["t","td","u","v"]) o[k]=[interp(s,k,p0)];
  s.p.forEach((p,i)=>{ if(p<p0){ o.p.push(p); for(const k of ["t","td","u","v"]) o[k].push(s[k][i]); } });
  return o;
};
function extra(s){
  const p0=s.p[0], tab=[[0,p0]];
  for(let p=p0-5,z=0,pa=p0;p>=100;p-=5){
    const tm=(tv(interp(s,"t",pa),ws(pa,interp(s,"td",pa)))+tv(interp(s,"t",p),ws(p,interp(s,"td",p))))/2;
    z+=RD/9.81*tm*Math.log(pa/p); pa=p; tab.push([z,p]);
  }
  const pz=z=>{ const i=tab.findIndex(r=>r[0]>=z); if(i<=0) return i?NaN:p0;
    const [a,pa]=tab[i-1],[b,pb]=tab[i]; return pa+(pb-pa)*(z-a)/(b-a); };
  const vento=z=>{ const p=pz(z); return [interp(s,"u",p)/1.94384, interp(s,"v",p)/1.94384]; };
  const media=(a,b)=>{ let u=0,v=0,n=0; for(let z=a;z<=b;z+=250){ const w=vento(z); u+=w[0]; v+=w[1]; n++; } return [u/n,v/n]; };

  // moto della cella destra (Bunkers) e SRH
  const m=media(0,6000), basso=media(0,500), alto=media(5500,6000);
  const sx=alto[0]-basso[0], sy=alto[1]-basso[1], mod=Math.hypot(sx,sy)||1;
  const cx=m[0]+7.5*sy/mod, cy=m[1]-7.5*sx/mod;
  const srh=top=>{ let h=0; for(let z=0;z<top;z+=250){ const a=vento(z), b=vento(z+250);
    h+=(b[0]-cx)*(a[1]-cy)-(a[0]-cx)*(b[1]-cy); } return h; };
  const shear=z=>{ const a=vento(0), b=vento(z); return Math.hypot(b[0]-a[0],b[1]-a[1])*1.94384; };

  // prima quota dal suolo in cui f(p) scende sotto la soglia
  const quotaSotto=(f,soglia)=>{
    if(f(p0)<=soglia) return 0;
    for(let i=1;i<tab.length;i++) if(f(tab[i][1])<=soglia) return tab[i][0];
    return NaN;
  };
  const zero=quotaSotto(p=>interp(s,"t",p),0);
  const neve=quotaSotto(p=>bulbo(p,interp(s,"t",p),interp(s,"td",p)),1);

  // MUCAPE: particella più instabile nei primi 300 hPa
  let mu=0;
  for(let p=p0;p>=p0-300;p-=25){
    const q=dalLivello(s,p); mu=Math.max(mu,analizza(q,q.t[0],q.td[0]).cape);
  }
  // MLCAPE: theta e rapporto di mescolanza medi nei primi 100 hPa
  let th=0,w=0,n=0;
  for(let p=p0;p>=p0-100;p-=10){
    th+=(interp(s,"t",p)+K)*Math.pow(1000/p,RD/CP); w+=ws(p,interp(s,"td",p)); n++;
  }
  th/=n; w/=n;
  const ml=analizza(s,th*Math.pow(p0/1000,RD/CP)-K,tdDaE(w*p0/(0.622+w))).cape;
  // DCAPE: discesa satura dal livello con theta-e minima nei primi 400 hPa
  let pi=p0, min=Infinity;
  for(let p=p0;p>=p0-400;p-=10){
    const t=interp(s,"t",p)+K, e=t*Math.pow(1000/p,RD/CP)*Math.exp(LV*ws(p,interp(s,"td",p))/(CP*t));
    if(e<min){ min=e; pi=p; }
  }
  let t=bulbo(pi,interp(s,"t",pi),interp(s,"td",pi)), dc=0;
  for(let p=pi;p<p0;){
    const q=Math.min(p+5,p0), dp=q-p, k=gamma(p,t);
    t+=dp*gamma(p+dp/2,t+k*dp/2); p=q;
    const b=tv(interp(s,"t",p),ws(p,interp(s,"td",p)))-tv(t,ws(p,t));
    dc+=RD*b*Math.log(q/(q-dp));
  }
  const odo=[];
  for(let z=0;z<=12000;z+=250){ const w=vento(z); if(!isNaN(w[0])) odo.push([z,w[0]*1.94384,w[1]*1.94384]); }
  return {odo,cella:[cx*1.94384,cy*1.94384],mu,ml,dc:Math.max(dc,0),zero,neve,s1:shear(1000),s6:shear(6000),h1:srh(1000),h3:srh(3000)};
}

/* colori del tema */
const C={};
function colori(){ const s=getComputedStyle(document.documentElement);
  for(const k of ["panel","ink","muted","line","soft","accent","rain","temp","dew","zero","cloud"]) C[k]=s.getPropertyValue("--"+k).trim(); }
const FONT="Barlow,system-ui,sans-serif";

/* grafico */
const sk=$("sk"), ctx=sk.getContext("2d"), MQ=matchMedia("(max-width:700px),(pointer:coarse) and (max-height:500px)");
let W, H, M, PW, PH, SK;
const PB=1050, PT=100, T0=-40, T1=45;
let view={s:1,x:0,y:0}, it=0, gi=Math.floor(D.lats.length/2), gj=Math.floor(D.lons.length/2);
let S=null, A, N, E, t0, td0, tdBaseDrag, mouse=null, drag=null, timer=null;
const dpr=window.devicePixelRatio||1;
function dimensiona(){
  const r=sk.parentNode.getBoundingClientRect(), mob=MQ.matches, lato=Math.min(r.width,r.height);
  W=Math.max(200,Math.round(mob?r.width:lato)); H=Math.max(200,Math.round(mob?r.height:lato));
  sk.style.width=mob?"100%":W+"px"; sk.style.height=mob?"100%":H+"px";
  M=mob?{l:30,r:32,t:6,b:20}:{l:92,r:70,t:14,b:34};
  PW=W-M.l-M.r; PH=H-M.t-M.b; SK=mob?Math.min(PH,PW*.75):PH;
  sk.width=W*dpr; sk.height=H*dpr; view={s:1,x:0,y:0};
}
const fy = p => Math.log(PB/p)/Math.log(PB/PT);
const Y = p => (M.t+PH*(1-fy(p)))*view.s+view.y;
const X = (t,p) => (M.l+PW*(t-T0)/(T1-T0)+fy(p)*SK)*view.s+view.x;
const Pdi = y => PB*Math.pow(PT/PB,1-((y-view.y)/view.s-M.t)/PH);
const Tdi = (x,p) => T0+((x-view.x)/view.s-M.l-fy(p)*SK)*(T1-T0)/PW;
function linea(pts,col,w=1,dash=[]){
  ctx.beginPath(); ctx.strokeStyle=col; ctx.lineWidth=w; ctx.setLineDash(dash);
  pts.forEach(([t,p],i)=>i?ctx.lineTo(X(t,p),Y(p)):ctx.moveTo(X(t,p),Y(p)));
  ctx.stroke(); ctx.setLineDash([]);
}
const serie=(f,a=PB,b=PT)=>{const r=[]; for(let p=a;p>=b;p-=10) r.push([f(p),p]); return r;};
function barba(x,y,u,v){
  let n=Math.round(Math.hypot(u,v)/5)*5;
  ctx.strokeStyle=ctx.fillStyle=C.muted; ctx.lineWidth=1.2;
  if(!n){ ctx.beginPath(); ctx.arc(x,y,3,0,7); ctx.stroke(); return; }
  ctx.save(); ctx.translate(x,y); ctx.rotate(Math.atan2(-u,-v)); ctx.scale(.72,.72); ctx.translate(0,15); ctx.lineWidth=1.6; // ruota attorno al centro dell'asta
  ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(0,-30); ctx.stroke();
  let d=-30;
  while(n>=50){ ctx.beginPath(); ctx.moveTo(0,d); ctx.lineTo(11,d+2); ctx.lineTo(0,d+6); ctx.fill(); d+=8; n-=50; }
  while(n>=10){ ctx.beginPath(); ctx.moveTo(0,d); ctx.lineTo(11,d-4); ctx.stroke(); d+=4; n-=10; }
  if(n>=5){ if(d===-30) d+=4; ctx.beginPath(); ctx.moveTo(0,d); ctx.lineTo(6,d-2); ctx.stroke(); }
  ctx.restore();
}
function disegna(){
  ctx.setTransform(dpr,0,0,dpr,0,0); ctx.clearRect(0,0,W,H);
  ctx.save(); ctx.beginPath(); ctx.rect(M.l,M.t,PW,PH); ctx.clip();
  if(vis.iso) for(let t=-120;t<=50;t+=10) linea([[t,PB],[t,PT]],t===0?C.zero:C.line,t===0?1.8:1);
  if(vis.nubi){
    const fascia=(b,t,col,nome)=>{ ctx.fillStyle=col; ctx.fillRect(M.l,Y(t),PW,Math.max(Y(b)-Y(t),3)); ctx.fillStyle=C.ink; ctx.font="11px "+FONT; ctx.fillText(nome,M.l+4,Y(t)+10); };
    for(const c of N.strati) fascia(c.base,c.top,`rgba(${C.cloud},${c.alfa})`,c.nome);
    if(N.suolo&&N.suolo.top) fascia(N.suolo.base,N.suolo.top,"rgba(230,190,40,.45)",N.suolo.nome);
    if(N.conv) fascia(N.conv.base,N.conv.top,"rgba(150,90,200,.12)",N.conv.nome+" (possibili)");
  }
  if(vis.dry) for(let th=-30;th<=180;th+=15) linea(serie(p=>(th+K)*Math.pow(p/1000,RD/CP)-K),"#c98a4b88");
  if(vis.moist) for(let t=-10;t<=35;t+=5){
    const pts=[]; let x=t; for(let p=1000;p>=200;p-=10){ pts.push([x,p]); x-=10*gamma(p-5,x); }
    linea(pts,"#3a8fb788");
  }
  if(vis.mix) for(const w of [1,2,4,7,10,16,24]){
    const f=p=>tdDaE(w/1000*p/(0.622+w/1000));
    linea(serie(f,PB,400),"#8a63b888",1,[4,4]);
    ctx.fillStyle="#8a63b8"; ctx.font="11px "+FONT; ctx.fillText(w,X(f(400),400)-4,Y(400)-4);
  }
  for(let i=1;i<A.par.length;i++){
    const q=A.par[i], a=A.par[i-1];
    if(!q.tipo||!vis[q.tipo]||isNaN(a.te)||isNaN(q.te)) continue;
    ctx.fillStyle=q.tipo==="CAPE"?"#ff6b6b55":"#4d8ef755"; ctx.beginPath();
    ctx.moveTo(X(a.te,a.p),Y(a.p)); ctx.lineTo(X(a.t,a.p),Y(a.p)); ctx.lineTo(X(q.t,q.p),Y(q.p)); ctx.lineTo(X(q.te,q.p),Y(q.p)); ctx.fill();
  }
  if(vis.Tw) linea(S.p.map((p,i)=>[bulbo(p,S.t[i],S.td[i]),p]),"#00bcd4",1.6);
  if(vis.T) linea(S.p.map((p,i)=>[S.t[i],p]),C.temp,2.8);
  if(vis.Td) linea(S.p.map((p,i)=>[S.td[i],p]),C.dew,2.8);
  if(vis.P){
    linea(A.par.map(q=>[q.t,q.p]),C.ink,1.8,[7,4]);
    ctx.fillStyle=C.ink; ctx.font="600 12px "+FONT;
    let ultimaY=Infinity;
    for(const [n,p] of [["LCL",A.pL],["LFC",A.lfc],["EL",A.el]]){
      if(isNaN(p)) continue; const q=A.par.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
      ctx.beginPath(); ctx.arc(X(q.t,p),Y(p),3,0,7); ctx.fill(); const testo=`${n} ${Math.round(quota(S,p)/10)*10} m`; // LCL a sinistra per non coprire LFC
      let ty=Y(p)+4; if(n!=="LCL"){ ty=Math.min(ty,ultimaY-14); ultimaY=ty; }
      ctx.fillText(testo,n==="LCL"?X(q.t,p)-ctx.measureText(testo).width-22:X(q.t,p)+7,ty);
    }
  }
  for(const [t,col] of [[t0,C.temp],[td0,C.dew]]){
    ctx.beginPath(); ctx.arc(X(t,S.p[0]),Y(S.p[0]),MQ.matches?8:6,0,7); ctx.fillStyle=col; ctx.fill(); ctx.strokeStyle=C.panel; ctx.lineWidth=2; ctx.stroke();
  }
  if(mouse){ ctx.strokeStyle=C.muted; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(M.l,mouse.y); ctx.lineTo(M.l+PW,mouse.y); ctx.stroke(); }
  ctx.restore();
  ctx.strokeStyle=C.line; ctx.lineWidth=1; ctx.strokeRect(M.l,M.t,PW,PH);
  ctx.fillStyle=C.muted; ctx.font="12px "+FONT;
  for(const p of [1000,925,850,700,600,500,400,300,250,200,150,100]){
    const y=Y(p); if(y>=M.t&&y<=M.t+PH){ const z=quota(S,p); ctx.fillText(MQ.matches?p:isNaN(z)?`${p} hPa`:`${p} · ${Math.round(z/10)*10} m`,MQ.matches?2:6,y+4); }
  }
  for(let t=-120;t<=50;t+=10){ const x=(M.l+PW*(t-T0)/(T1-T0)+fy(Pdi(M.t+PH))*SK)*view.s+view.x;
    if(x>=M.l&&x<=M.l+PW) ctx.fillText(t+"°",x-8,M.t+PH+16); }
  ctx.fillText(MQ.matches?"hPa":"hPa · m suolo",2,M.t+PH+16);
  if(vis.vento){
    let ultima=Infinity; // salta i livelli troppo vicini (ricompaiono con lo zoom)
    S.p.forEach((p,i)=>{ const y=Y(p); if(y>=M.t&&y<=M.t+PH&&ultima-y>=18){ barba(W-(MQ.matches?16:32),y,S.u[i],S.v[i]); ultima=y; } });
  }
}
function lettura(){
  const p=mouse?Pdi(mouse.y):NaN, t=interp(S,"t",p);
  if(isNaN(t)){ $("lettura").textContent=MQ.matches?"Tocca il grafico per leggere i valori":"Passa il mouse sul grafico"; return; }
  const td=interp(S,"td",p), u=interp(S,"u",p), v=interp(S,"v",p);
  const q=A.par.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
  $("lettura").textContent=`${p.toFixed(0)} hPa · ${quota(S,p).toFixed(0)} m dal suolo · T ${t.toFixed(1)}° · Td ${td.toFixed(1)}° · UR ${(100*es(td)/es(t)).toFixed(0)}% · particella ${q.t.toFixed(1)}° · vento ${((Math.atan2(-u,-v)*180/Math.PI+360)%360).toFixed(0)}° ${Math.hypot(u,v).toFixed(0)} kt`;
}
const SPIEGA={"CAPE": "Energia che spinge verso l'alto la particella (J/kg), pari all'area rossa. Sotto 300 convezione debole, 300-1000 moderata, 1000-2500 forte, oltre 2500 molto forte. Cambia se modifichi la particella.", "MUCAPE": "CAPE della particella più instabile nei primi 300 hPa. Se è molto maggiore del CAPE, i temporali possono nascere in quota, sopra uno strato freddo al suolo (tipico di notte).", "MLCAPE": "CAPE di una particella con temperatura e umidità medie dei primi 100 hPa. Spesso è la stima più realistica per la convezione diurna.", "DCAPE": "Energia disponibile per le correnti discendenti (J/kg): aria secca in quota che, raffreddata dall'evaporazione, precipita. Oltre 800 possibili forti raffiche al suolo.", "CIN": "Energia da vincere prima che la particella salga da sola (area blu). n/d se non esiste un LFC. Vicina a 0 la convezione parte facilmente; oltre 100 in valore assoluto serve una forzante intensa (fronte, rilievi).", "LI": "Temperatura dell'ambiente meno quella della particella a 500 hPa. Positivo: stabile. Da 0 a -3: debole instabilità; da -3 a -6: marcata; sotto -6: molto forte.", "K": "Combina il calo termico tra 850 e 500 hPa con l'umidità a 850 e 700 hPa. Sotto 20 temporali improbabili, 20-30 isolati, oltre 30 probabili, anche con piogge intense.", "TT": "Total Totals: instabilità da temperatura e umidità a 850 hPa rispetto ai 500 hPa. Oltre 44 temporali possibili, oltre 50 anche forti.", "PW": "Acqua precipitabile: mm di pioggia che si otterrebbero condensando tutto il vapore della colonna. Valori alti favoriscono rovesci intensi.", "LCL": "Livello di condensazione: quota a cui la particella sollevata diventa satura. Indica la base delle nubi cumuliformi.", "LFC": "Livello di libera convezione: da qui in su la particella è più calda dell'ambiente e sale senza spinte esterne.", "EL": "Livello di equilibrio: la particella torna alla temperatura dell'ambiente. Indica circa la sommità dei temporali.", "0 °C": "Primo livello dal suolo in cui la temperatura scende a 0 °C. Sopra, le idrometeore sono in prevalenza gelate o sopraffuse.", "Neve": "Quota approssimativa oltre la quale la precipitazione può arrivare come neve: primo livello con bulbo umido a 1 °C. Con precipitazioni intense può scendere più in basso.", "SH 0-1": "Differenza di vento tra suolo e 1 km. Oltre 20 kt, con instabilità e basi basse, aumenta il rischio di rotazione vicino al suolo.", "SH 0-6": "Differenza di vento tra suolo e 6 km: decide l'organizzazione dei temporali. Sotto 20 kt celle singole e brevi, 20-35 multicelle, oltre 35 possibili supercelle.", "SRH 0-1": "Elicità relativa al moto della cella nel primo km (m²/s²): rotazione che la corrente ascendente può inglobare. Oltre 100 è significativa per trombe d'aria, se c'è instabilità.", "SRH 0-3": "Elicità relativa nei primi 3 km (m²/s²), calcolata per una cella che devia a destra. Oltre 150 favorisce le supercelle, oltre 300 è molto alta."};
let scelto=null;
function indici(){
  const f=(x,d=0)=>isNaN(x)?"n/d":x.toFixed(d);
  const q=p=>isNaN(p)?"n/d":`${p.toFixed(0)} hPa · ${(Math.round(quota(S,p)/10)*10)} m`;
  const m=z=>isNaN(z)?"n/d":z===0?"al suolo":`${Math.round(z/10)*10} m`;
  const riga=r=>`<tr><td data-i="${r[0]}">${r[0]}</td><td>${r[1]}</td></tr>`;
  $("indici").innerHTML=[[
   ["CAPE",f(A.cape)],
   ["MUCAPE",f(E.mu)],
   ["MLCAPE",f(E.ml)],
   ["DCAPE",f(E.dc)],
   ["CIN",f(A.cin)],
   ["LI",f(A.li,1)],
   ["K",f(A.k)],
   ["TT",f(A.tt)],
   ["PW",f(A.pw,1)+" mm"]
  ],[
   ["LCL",q(A.pL)],
   ["LFC",q(A.lfc)],
   ["EL",q(A.el)],
   ["0 °C",m(E.zero)],
   ["Neve",m(E.neve)],
   ["SH 0-1",f(E.s1)+" kt"],
   ["SH 0-6",f(E.s6)+" kt"],
   ["SRH 0-1",f(E.h1)],
   ["SRH 0-3",f(E.h3)]
  ]].map(c=>`<table>${c.map(riga).join("")}</table>`).join("");
  mostraSpiega();
}
function mostraSpiega(){
  document.querySelectorAll("#indici td[data-i]").forEach(td=>td.parentNode.classList.toggle("scelto",td.dataset.i===scelto));
  $("spiega").textContent=scelto?`${scelto}: ${SPIEGA[scelto]}`:"Tocca un indice per la spiegazione.";
}
function elencoNubi(){
  const m=x=>isNaN(x)?"n/d":(Math.round(x/100)*100).toFixed(0);
  const r=[], z=x=>`${m(x)} m`;
  if(N.suolo) r.push([N.suolo.nome,N.suolo.top?"al suolo "+(N.suolo.nota||""):"al suolo"]);
  for(const x of N.strati) r.push([x.nome,`${m(x.zb)}–${z(x.zt)}`]);
  if(N.conv) r.push([N.conv.nome+" (possibili)",`${m(N.conv.zb)}–${z(N.conv.zt)}`]);
  const c=D.tempi[it].griglia[gi][gj];
  const mod=[["Copertura totale","tcc"],["Basse","lcc"],["Medie","mcc"],["Alte","hcc"]].map(([n,k])=>[n,`${c[k].toFixed(0)}%`]);
  $("nubi").innerHTML=[...mod,...r].map(x=>`<tr><td>${x[0]}</td><td>${x[1]}</td></tr>`).join("");
}
/* odografo */
function odografo(){
  const c=$("odo").getContext("2d"), o=E.odo, [cx,cy]=E.cella;
  const max=Math.ceil(Math.max(20,...o.map(r=>Math.hypot(r[1],r[2])))/20)*20;
  const x0=300, y0=260, k=240/max;
  c.clearRect(0,0,600,520); c.font="20px "+FONT; c.lineWidth=1.5; c.strokeStyle=C.line; c.fillStyle=C.muted;
  for(let r=20;r<=max;r+=20){ c.beginPath(); c.arc(x0,y0,r*k,0,7); c.stroke(); c.fillText(r,x0+4,y0-r*k+20); }
  c.beginPath(); c.moveTo(x0-240,y0); c.lineTo(x0+240,y0); c.moveTo(x0,y0-240); c.lineTo(x0,y0+240); c.stroke();
  const fasce=[[1000,"#ff5c5c"],[3000,"#ffa94d"],[6000,"#51cf66"],[9000,"#4dabf7"],[12000,"#b197fc"]];
  c.lineWidth=4;
  for(let i=1;i<o.length;i++){
    c.strokeStyle=fasce.find(f=>o[i][0]<=f[0])[1]; c.beginPath();
    c.moveTo(x0+o[i-1][1]*k,y0-o[i-1][2]*k); c.lineTo(x0+o[i][1]*k,y0-o[i][2]*k); c.stroke();
  }
  fasce.forEach(([z,col],i)=>{ c.fillStyle=col; c.fillText(`≤${z/1000} km`,6,24+i*24); });
  if(!isNaN(cx)){ c.strokeStyle=C.ink; c.lineWidth=2; c.beginPath(); c.arc(x0+cx*k,y0-cy*k,7,0,7); c.stroke();
    c.fillStyle=C.ink; c.fillText("cella",x0+cx*k+10,y0-cy*k+6); }
}

/* precipitazione per intervallo, dalla cumulata */
const intervalli=()=>D.tempi.map((t,i)=>{ if(!i) return NaN;
  const a=D.tempi[i-1].griglia[gi][gj].pr, b=t.griglia[gi][gj].pr; return isNaN(a)||isNaN(b)?NaN:Math.max(b-a,0); });
function pioggia(){
  const v=intervalli(), c=$("pr").getContext("2d"), n=v.length, w=600/n, max=Math.max(1,...v.filter(x=>!isNaN(x)));
  c.clearRect(0,0,600,300); c.font="20px "+FONT;
  c.fillStyle=C.soft; c.fillRect(it*w,30,w,236);
  c.fillStyle=C.rain; v.forEach((x,i)=>{ if(x>0) c.fillRect(i*w+1,266-220*x/max,Math.max(w-2,1),Math.max(220*x/max,2)); });
  c.fillStyle=C.muted; c.fillText(`max ${max.toFixed(1)} mm`,4,20);
  D.tempi.forEach((t,i)=>{ const d=new Date(t.ms); if(i%Math.ceil(n/5)===0) c.fillText(`${d.getDate()}/${d.getMonth()+1} ${d.getHours()}h`,i*w,292); });
  const tot=v.reduce((s,x)=>s+(isNaN(x)?0:x),0), ore=n>1?D.tempi[1].step-D.tempi[0].step:0;
  $("pr-titolo").textContent=v.every(isNaN)?"Precipitazione: n/d":
    `${isNaN(v[it])?"n/d":v[it].toFixed(1)+" mm"} nelle ${ore}h, ${tot.toFixed(1)} mm in totale`;
}
$("pr").onclick=e=>{ const r=e.target.getBoundingClientRect();
  imposta(Math.min(D.tempi.length-1,Math.floor((e.clientX-r.left)/r.width*D.tempi.length))); };

/* riepilogo in testata */
function sintesi(){
  const v=intervalli()[it], vel=Math.hypot(S.u[0],S.v[0]), dir=(Math.atan2(-S.u[0],-S.v[0])*180/Math.PI+360)%360;
  const cape=Math.max(A.cape,E.mu), inst=cape<50?"assente":cape<300?"debole":cape<1000?"moderata":cape<2500?"forte":"molto forte";
  const rosa=["N","NE","E","SE","S","SO","O","NO"][Math.round(dir/45)%8];
  const quotaTesto=z=>isNaN(z)?"n/d":z===0?"al suolo":`${Math.round(z/10)*10} m`;
  $("sintesi").innerHTML=[["Temperatura",`${S.t[0].toFixed(1)}°`],["Umidità",`${S.r[0].toFixed(0)}%`],
    ["Vento",`${rosa} ${vel.toFixed(0)} kt`],["Pioggia",isNaN(v)?"n/d":`${v.toFixed(1)} mm`],
    ["Zero termico",quotaTesto(E.zero)],["Instabilità",inst]]
    .map(([k,x])=>`<div><dt>${k}</dt><dd>${x}</dd></div>`).join("");
}

/* linea del tempo: temperatura, nubi e pioggia */
const nastro=$("nastro");
function lineaTempo(){
  const r=nastro.getBoundingClientRect(), w=r.width, h=r.height; if(!w) return;
  nastro.width=w*dpr; nastro.height=h*dpr;
  const c=nastro.getContext("2d"); c.scale(dpr,dpr);
  const n=D.tempi.length, dx=w/n, pr=intervalli(), celle=D.tempi.map(t=>t.griglia[gi][gj]);
  const T=celle.map(x=>x.t2), lo=Math.min(...T), hi=Math.max(...T), max=Math.max(3,...pr.filter(x=>!isNaN(x)));
  const y=t=>h-12-(t-lo)/((hi-lo)||1)*(h-(h<60?30:44));
  celle.forEach((x,i)=>{ c.fillStyle=`rgba(${C.cloud},${(x.tcc||0)/100*.28})`; c.fillRect(i*dx,0,dx+.5,h); });
  c.fillStyle=C.accent; c.globalAlpha=.18; c.fillRect(it*dx,0,dx,h); c.globalAlpha=1;
  c.fillRect(it*dx,h-3,dx,3);
  c.fillStyle=C.rain; pr.forEach((x,i)=>{ if(x>0){ const a=Math.max(x/max*(h-30),2); c.fillRect(i*dx+dx*.2,h-4-a,dx*.6,a); } });
  c.strokeStyle=C.temp; c.lineWidth=2; c.beginPath(); T.forEach((t,i)=>i?c.lineTo((i+.5)*dx,y(t)):c.moveTo(dx/2,y(t))); c.stroke();
  c.font="12px "+FONT; c.textAlign="center";
  let giorno="", fine=0;
  D.tempi.forEach((t,i)=>{ const d=new Date(t.ms), g=d.toLocaleDateString("it-IT",{weekday:"short",day:"numeric"});
    if(g!==giorno){ giorno=g; if(i){ c.fillStyle=C.line; c.fillRect(i*dx,0,1,h); }
      if(i*dx>=fine && i*dx<w-40){ c.textAlign="left"; c.fillStyle=C.muted; c.fillText(g,i*dx+5,12); fine=i*dx+46; c.textAlign="center"; } }
    if(dx>=24){ c.fillStyle=C.ink; c.fillText(`${Math.round(T[i])}°`,(i+.5)*dx,y(T[i])-6); }
  });
}
const scegli=e=>{ const r=nastro.getBoundingClientRect();
  const i=Math.max(0,Math.min(D.tempi.length-1,Math.floor((e.clientX-r.left)/r.width*D.tempi.length)));
  if(i!==it) imposta(i); };
nastro.onpointerdown=e=>{ nastro.setPointerCapture(e.pointerId); scegli(e); };
nastro.onpointermove=e=>{ if(nastro.hasPointerCapture(e.pointerId)) scegli(e); };
const imposta=i=>{ it=i; $("tempo").value=it; carica(); };

/* indice della previsione più vicina all'istante attuale */
const adesso=()=>D.tempi.reduce((m,t,i)=>Math.abs(t.ms-Date.now())<Math.abs(D.tempi[m].ms-Date.now())?i:m,0);
const locale=ms=>new Date(ms).toLocaleString("it-IT",{weekday:"short",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});

function ricalcola(){ A=analizza(S,t0,td0); N=nubi(S,A,D.tempi[it].griglia[gi][gj]); elencoNubi(); indici(); sintesi(); disegna(); lettura(); }
function carica(){
  const T=D.tempi[it]; S=profilo(T.griglia[gi][gj]); E=extra(S); t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0;
  $("quando").textContent=`${locale(T.ms)}, +${T.step}h dalla corsa ${D.corsa}`; $("quando").title=T.valida;
  $("punto").textContent=`${D.lats[gi].toFixed(2)}N ${D.lons[gj].toFixed(2)}E`;
  punti.forEach((m,n)=>{ const on=n===gi*D.lons.length+gj; m.setStyle({color:on?"#a34700":"#1f4e79",fillColor:on?"#f5a623":"#3a8fd7"}).setRadius(on?8:4); });
  ricalcola(); odografo(); pioggia(); lineaTempo();
}
$("reset-par").onclick=()=>{ t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0; view={s:1,x:0,y:0}; ricalcola(); };
$("indici").onclick=e=>{
  const i=e.target.dataset.i; if(!i) return;
  scelto=scelto===i?null:i;
  mostraSpiega();
};
$("tempo").max=D.tempi.length-1;
it=adesso(); $("tempo").value=it;
$("tempo").oninput=e=>{it=+e.target.value; carica();};
$("play").onclick=()=>{
  if(timer){ clearInterval(timer); timer=null; $("play").textContent="▶"; return; }
  $("play").textContent="⏸";
  timer=setInterval(()=>{ it=(it+1)%D.tempi.length; $("tempo").value=it; carica(); },800);
};
const mappa=L.map("mappa");
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,
  attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(mappa);
const vicino=(a,x)=>a.reduce((m,v,i)=>Math.abs(v-x)<Math.abs(a[m]-x)?i:m,0);
const punti=[];
D.lats.forEach((la,i)=>D.lons.forEach((lo,j)=>{
  punti.push(L.circleMarker([la,lo],{radius:4,weight:1,fillOpacity:.9})
    .bindTooltip(`${la.toFixed(2)}N ${lo.toFixed(2)}E`).on("click",()=>{gi=i; gj=j; carica();}).addTo(mappa));
}));
mappa.fitBounds([[Math.min(...D.lats),Math.min(...D.lons)],[Math.max(...D.lats),Math.max(...D.lons)]],{padding:[10,10]});
mappa.on("click",e=>{ gi=vicino(D.lats,e.latlng.lat); gj=vicino(D.lons,e.latlng.lng); carica(); });
CURVE.forEach(([id,nome,col,testo])=>{
  const d=document.createElement("details");
  d.innerHTML=`<summary><input type="checkbox" ${vis[id]?"checked":""}><span class="sw" style="background:${col}"></span>${nome}</summary><p>${testo}</p>`;
  const c=d.querySelector("input");
  c.onclick=e=>e.stopPropagation(); c.onchange=()=>{vis[id]=c.checked; disegna();};
  $("legenda").appendChild(d);
});
const vicinoA=(a,p)=>a.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
const suLinea=m=>{ const p=Pdi(m.y); return vis.P && p<=S.p[0] && p>=PT && Math.abs(m.x-X(vicinoA(A.par,p).t,p))<presa; };
function spostaParticella(m,tdRef){
  const p=Math.min(S.p[0],Math.max(PT,Pdi(m.y))), cercata=Tdi(m.x,p);
  let a=-80, b=60;
  for(let i=0;i<20;i++){
    const c=(a+b)/2;
    if(vicinoA(analizza(S,c,Math.min(tdRef,c)).par,p).t<cercata) a=c; else b=c;
  }
  t0=(a+b)/2; td0=Math.min(tdRef,t0); ricalcola();
}
const pos=e=>{const r=sk.getBoundingClientRect(); return {x:(e.clientX-r.left)*W/r.width,y:(e.clientY-r.top)*H/r.height};};
let presa=10, pinch=null;
const dita=new Map();
const zoom=(m,f)=>{ const s=Math.min(6,Math.max(1,view.s*f)), k=s/view.s;
  view=s===1?{s:1,x:0,y:0}:{s,x:m.x-(m.x-view.x)*k,y:m.y-(m.y-view.y)*k}; };
const dueDita=()=>{ const [a,b]=[...dita.values()]; return {d:Math.hypot(a.x-b.x,a.y-b.y)||1,x:(a.x+b.x)/2,y:(a.y+b.y)/2}; };
const pallino=m=>{ const y=Y(S.p[0]), a=Math.hypot(m.x-X(t0,S.p[0]),m.y-y), b=Math.hypot(m.x-X(td0,S.p[0]),m.y-y);
  return Math.min(a,b)>presa?null:a<=b?"t":"td"; };
sk.onpointerdown=e=>{
  const m=pos(e); presa=e.pointerType==="mouse"?10:22;
  sk.setPointerCapture(e.pointerId); dita.set(e.pointerId,m);
  if(dita.size===2){ drag=null; mouse=null; pinch=dueDita(); return; }
  const h=pallino(m);
  if(h){ drag=h; tdBaseDrag=td0; }
  else if(suLinea(m)){ drag="par"; tdBaseDrag=td0; }
  else if(e.pointerType==="mouse"||view.s>1) drag={x:m.x-view.x,y:m.y-view.y};
  mouse=m; disegna(); lettura();
};
sk.onpointermove=e=>{
  const m=pos(e);
  if(dita.has(e.pointerId)) dita.set(e.pointerId,m);
  if(pinch){
    if(dita.size<2) return;
    const n=dueDita(); zoom(pinch,n.d/pinch.d);
    if(view.s>1){ view.x+=n.x-pinch.x; view.y+=n.y-pinch.y; }
    pinch=n; disegna(); return;
  }
  mouse=m;
  if(drag==="t"){ t0=Tdi(m.x,S.p[0]); td0=Math.min(tdBaseDrag,t0); ricalcola(); }
  else if(drag==="td"){ td0=Math.min(Tdi(m.x,S.p[0]),t0); tdBaseDrag=td0; ricalcola(); }
  else if(drag==="par") spostaParticella(m,tdBaseDrag);
  else {
    sk.style.cursor=pallino(m)||suLinea(m)?"ew-resize":"crosshair";
    if(drag){ view.x=m.x-drag.x; view.y=m.y-drag.y; }
    disegna();
  }
  lettura();
};
sk.onpointerup=sk.onpointercancel=e=>{ dita.delete(e.pointerId); drag=null; if(!dita.size) pinch=null; };
sk.onpointerleave=e=>{ if(e.pointerType==="mouse"){ mouse=null; disegna(); lettura(); } };
sk.onwheel=e=>{ e.preventDefault(); zoom(pos(e),e.deltaY<0?1.15:1/1.15); disegna(); };
sk.ondblclick=()=>{view={s:1,x:0,y:0}; disegna();};
const vai=d=>{ it=(it+d+D.tempi.length)%D.tempi.length; $("tempo").value=it; carica(); };
$("prec").onclick=()=>vai(-1);
$("succ").onclick=()=>vai(1);
const scheda=t=>{ document.body.dataset.tab=t;
  document.querySelectorAll("nav button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.t===t));
  if(t==="mappa") requestAnimationFrame(()=>{ mappa.invalidateSize(); mappa.setView([D.lats[gi],D.lons[gj]],9); });
};
document.querySelector("nav").onclick=e=>{ if(e.target.dataset.t) scheda(e.target.dataset.t); };
scheda("indici");
const segna=()=>document.querySelectorAll("#modello button").forEach(b=>b.setAttribute("aria-pressed",b.textContent===modello));
function cambiaModello(nome){
  const ora=D.tempi[it].valida;  // resta sulla stessa ora di validità, se c'è
  modello=nome; Object.assign(D,D.modelli[modello]); segna();
  const i=D.tempi.findIndex(x=>x.valida===ora);
  $("tempo").max=D.tempi.length-1; imposta(i>=0?i:Math.min(it,D.tempi.length-1));
  if(i<0) $("lettura").textContent=`${modello} non ha le ${ora}: mostro ${D.tempi[it].valida}`;
}
for(const n of Object.keys(D.modelli)){
  const b=document.createElement("button"); b.textContent=n; b.onclick=()=>cambiaModello(n); $("modello").appendChild(b);
}
segna();
function tema(t){ document.documentElement.dataset.tema=t; colori(); }
let iniziale; try{ iniziale=localStorage.getItem("tema"); }catch(e){}
tema(iniziale||(matchMedia("(prefers-color-scheme:dark)").matches?"scuro":"chiaro"));
$("tema").onclick=()=>{ const t=document.documentElement.dataset.tema==="scuro"?"chiaro":"scuro";
  tema(t); try{ localStorage.setItem("tema",t); }catch(e){} disegna(); odografo(); pioggia(); lineaTempo(); };
document.addEventListener("keydown",e=>{
  if(e.target.closest("#mappa")) return;
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){ e.preventDefault(); vai(e.key==="ArrowLeft"?-1:1); }
});
dimensiona();
carica();
new ResizeObserver(()=>{ dimensiona(); disegna(); }).observe(sk.parentNode);
new ResizeObserver(lineaTempo).observe(nastro);
new ResizeObserver(()=>mappa.invalidateSize()).observe($("mappa"));
document.fonts.ready.then(()=>{ disegna(); odografo(); pioggia(); lineaTempo(); });
