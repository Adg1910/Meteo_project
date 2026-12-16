#!/usr/bin/env python3
# pip install ecmwf-opendata cfgrib eccodes numpy
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from urllib.parse import quote
import webbrowser

import numpy as np

LIVELLI = [1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100]


def _scarica_step(corsa, step, lats, lons, tmp_dir):
    from ecmwf.opendata import Client
    import cfgrib

    client = Client(source="ecmwf")
    comune = {
        "date": corsa.strftime("%Y%m%d"),
        "time": corsa.hour,
        "step": step,
        "type": "fc",
    }
    pl_path = Path(tmp_dir) / f"pl_{step}.grib2"
    sfc_path = Path(tmp_dir) / f"sfc_{step}.grib2"

    client.retrieve(
        **comune,
        levtype="pl",
        levelist=LIVELLI,
        param=["t", "r", "u", "v"],
        target=str(pl_path),
    )
    client.retrieve(
        **comune,
        levtype="sfc",
        param=["2t", "2d", "10u", "10v", "sp", "tcc", "lcc", "mcc", "hcc"],
        target=str(sfc_path),
    )

    d = {}
    for grib_file in (pl_path, sfc_path):
        for ds in cfgrib.open_datasets(str(grib_file), backend_kwargs={"indexpath": ""}):
            lon_vals = np.asarray(ds.longitude.values, dtype=float)
            x = lons % 360 if float(lon_vals.max()) > 180 else (lons + 180) % 360 - 180
            sub = ds.sel(latitude=lats, longitude=x, method="nearest")

            if "isobaricInhPa" in sub.dims:
                # Ordina in senso decrescente come LIVELLI e deduplica se necessario
                lev_vals = np.asarray(sub["isobaricInhPa"].values, dtype=float)
                order = np.argsort(-lev_vals)
                sub = sub.isel(isobaricInhPa=order)
                lev_sorted = np.asarray(sub["isobaricInhPa"].values, dtype=float)
                _, unique_idx = np.unique(lev_sorted, return_index=True)
                unique_idx = np.sort(unique_idx)
                sub = sub.isel(isobaricInhPa=unique_idx)

            for v in sub.data_vars:
                arr = np.asarray(sub[v].values, dtype=float)
                if v in ("tcc", "lcc", "mcc", "hcc") and sub[v].attrs.get("GRIB_units") != "%":
                    arr = arr * 100.0
                d[v] = arr

    def num(a):
        return np.round(np.asarray(a, dtype=float), 1).tolist()

    griglia = [
        [
            {
                "sp": num(d["sp"][i, j] / 100.0),
                **{k: num(d[k][i, j]) for k in ("tcc", "lcc", "mcc", "hcc")},
                "t2": num(d["t2m"][i, j] - 273.15),
                "d2": num(d["d2m"][i, j] - 273.15),
                "u10": num(d["u10"][i, j]),
                "v10": num(d["v10"][i, j]),
                "t": num(d["t"][:, i, j] - 273.15),
                "r": num(d["r"][:, i, j]),
                "u": num(d["u"][:, i, j]),
                "v": num(d["v"][:, i, j]),
            }
            for j in range(len(lons))
        ]
        for i in range(len(lats))
    ]

    return {
        "step": step,
        "valida": f"{corsa + timedelta(hours=step):%d/%m %H} UTC",
        "griglia": griglia,
    }


def scarica(lat, lon, raggio, ore, passo, workers=4):
    from ecmwf.opendata import Client

    client = Client(source="ecmwf")
    steps = list(range(0, ore + 1, passo))
    corsa = client.latest(type="fc", step=steps[-1], param="2t")

    n = max(0, int(round(raggio / 0.25)))
    lats = np.round(lat * 4) / 4 + np.arange(n, -n - 1, -1) * 0.25
    lons = np.round(lon * 4) / 4 + np.arange(-n, n + 1) * 0.25

    risultati_by_step = {}
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(max_workers=min(workers, len(steps) or 1)) as pool:
            futures = {
                pool.submit(_scarica_step, corsa, step, lats, lons, tmp): step
                for step in steps
            }
            for fut in as_completed(futures):
                st = futures[fut]
                rec = fut.result()
                risultati_by_step[st] = rec
                print(f"step +{st}h completato")

    tempi = [risultati_by_step[st] for st in steps]
    return {
        "corsa": f"{corsa:%d/%m/%Y %H}Z",
        "lats": lats.tolist(),
        "lons": lons.tolist(),
        "livelli": LIVELLI,
        "tempi": tempi,
    }


HTML = r"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Skew-T ECMWF</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
:root{--bg:#f3f5f8;--card:#fff;--ink:#17212f;--mut:#647184;--line:#dfe4ec;--acc:#1457a8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:13px/1.45 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
header{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px;padding:14px 20px;background:#0f2a47;color:#fff}
header h1{margin:0;font-size:17px;font-weight:600}
header span{font-size:12px;opacity:.75}
.wrap{display:grid;grid-template-columns:minmax(230px,1fr) minmax(420px,2.4fr) minmax(210px,1fr);gap:12px;align-items:stretch;padding:10px 12px;height:calc(100vh - 78px);min-height:0;max-width:1800px;margin:0 auto}
#main{min-width:0;min-height:0;display:flex;flex-direction:column;align-items:center;justify-content:center;overflow:hidden}
.side{min-width:0;min-height:0;display:flex;flex-direction:column;gap:8px;overflow:hidden}
#main,.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px;box-shadow:0 1px 3px #0f2a4712}
.box{margin:0;min-height:0;overflow:hidden}
#left .box:nth-child(3){flex:1 1 auto;overflow:auto}
#right .box{height:100%;overflow:auto}
#sk{height:min(calc(100vh - 190px),820px);width:auto;aspect-ratio:1 / 1;max-width:100%;object-fit:contain}
#main .bar{width:100%;max-width:820px;flex:0 0 auto;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#main .bar:last-child small{font-size:10px;line-height:1.25;color:var(--mut)}
#mappa{height:150px;margin-top:4px;border-radius:6px;overflow:hidden}
.box>b{display:block;margin-bottom:4px}
table{width:100%;border-collapse:collapse}
td{padding:3px 2px;border-bottom:1px solid #f0f2f6}
td:last-child{text-align:right;font-weight:500}
details{margin:2px 0}
summary{cursor:pointer;display:flex;align-items:center;gap:6px;padding:2px 0;font-weight:500}
summary p{margin:4px 0 6px 20px;color:var(--mut);font-size:12px}
.sw{display:inline-block;width:12px;height:12px;border-radius:2px;border:1px solid rgba(0,0,0,.22);flex:0 0 auto}
button{cursor:pointer;border:1px solid var(--line);background:#f8fafc;color:var(--ink);border-radius:6px;padding:4px 9px;font-size:12px}
button:hover{background:#eef2f7}
footer{padding:0 10px 5px;font-size:11px;color:var(--mut)}

@media (max-width:900px){
  body{overflow:auto}
  .wrap{height:auto;grid-template-columns:minmax(0,1fr);padding:10px}
  #main{order:0}
  #left{order:1}
  #right{order:2}
  .side{overflow:visible}
  #left .box:nth-child(3){flex:none}
  #right .box{height:auto;overflow:visible}
  #sk{height:auto;width:100%;max-height:none}
}
@media (min-width:901px){body{height:100vh;overflow:hidden}}
/* layout compatto */
header{padding:5px 12px} header h1{font-size:14px}
.wrap{gap:8px;padding:6px}
#main,.box{padding:6px}
footer{padding:0 8px 2px;font-size:10px}
#mappa{height:90px}
td{padding:0 2px;line-height:1.3}
summary{padding:0}
#main .bar:last-child{display:none}
@media (min-width:901px){
  .wrap{grid-template-columns:240px max-content 200px;justify-content:center;align-items:start;height:auto}
  #sk{height:calc(100vh - 156px);width:auto;max-width:calc(100vw - 480px)}
  #main .bar{width:0;min-width:100%;max-width:none}
  .side{max-height:calc(100vh - 56px);overflow:auto}
  #left .box:nth-child(3){flex:none;overflow:visible}
  #left .box{flex-shrink:0}
  #right .box{height:auto}
}
</style></head><body>
<header><h1>Radiosondaggio previsto · Skew-T log-p</h1><span>Modello ECMWF IFS 0,25°</span></header>
<div class="wrap">
<div class="side" id="left">
  <div class="box"><b>Punto</b> <span id="punto"></span><div id="mappa"></div></div>
  <div class="box"><b>Nubi e nebbia</b> (quote dal suolo)<table id="nubi"></table></div>
  <div class="box"><b>Indici</b><table id="indici"></table></div>
</div>
<div id="main">
  <div class="bar">
    <button id="play" title="Riproduci/Pausa">▶</button>
    <input type="range" id="tempo" min="0" value="0" style="flex:1;min-width:120px">
    <b id="quando"></b>
    <button id="reset-par" title="Ripristina temperatura e umidità al suolo">Reset particella</button>
  </div>
  <canvas id="sk"></canvas>
  <div class="bar" style="margin-top:6px"><span id="lettura">Passa il mouse sul grafico</span></div>
  <div class="bar"><small>Rotella: zoom · Trascina: sposta · Doppio clic: reset vista · Trascina la linea nera o i pallini T/Td per modificare la particella</small></div>
</div>
<div class="side" id="right">
  <div class="box"><b>Curve</b><div id="legenda"></div></div>
</div>
</div>
<footer>Dati: ECMWF Open Data (CC BY 4.0). Nubi e nebbia: stime automatiche, non un bollettino ufficiale.</footer>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const CURVE = [
 ["T","Temperatura","#d62728","Temperatura dell'aria alle varie quote. Dove cresce salendo c'è un'inversione: strato stabile che blocca i moti verticali."],
 ["Td","Punto di rugiada","#2ca02c","Temperatura a cui l'aria diventa satura. Vicina a T: aria umida, probabili nubi. Lontana: aria secca."],
 ["P","Particella","#111111","Percorso di una bolla d'aria sollevata dal suolo: adiabatica secca fino all'LCL, poi satura. A destra di T è più calda e sale da sola."],
 ["nubi","Nubi e nebbia","#8795a5","Copertura dal modello ECMWF (totale, basse, medie, alte); quota degli strati stimata dove l'umidità relativa supera il 70%, nebbia con aria satura e vento debole al suolo."],
 ["CAPE","Area CAPE","#ff9896","Energia disponibile per la convezione. Più è ampia, più forti possono essere le correnti ascendenti."],
 ["CIN","Area CIN","#9ec5fe","Energia che inibisce il sollevamento: va vinta perché parta il temporale."],
 ["iso","Isoterme","#b0b0b0","Linee a temperatura costante, inclinate a 45°. In azzurro lo zero termico."],
 ["dry","Adiabatiche secche","#c98a4b","Raffreddamento di una particella non satura che sale (circa 9,8 °C/km)."],
 ["moist","Adiabatiche sature","#3a8fb7","Raffreddamento di una particella satura: più lento, perché la condensazione libera calore."],
 ["mix","Rapporto di mescolanza","#8a63b8","Linee a contenuto di vapore costante (g/kg). Da Td al suolo indicano dove avviene la condensazione."],
 ["vento","Barbe del vento","#333333","Indicano la provenienza del vento. Mezza barba 5 nodi, barba intera 10, triangolo 50."]
];
const vis = Object.fromEntries(CURVE.map(c => [c[0], true]));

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
  const o={p:[c.sp],t:[c.t2],td:[c.d2],u:[c.u10*1.94384],v:[c.v10*1.94384]};
  D.livelli.forEach((p,i)=>{ if(p<c.sp){
    const rh=Math.min(Math.max(c.r[i],0),100);
    const e=es(c.t[i])*rh/100;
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
  return {par,pL,cape,cin,lfc:iL>=0?par[iL].p:NaN,el:iE>=0&&iE<par.length-1?par[iE].p:NaN,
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
    let p=p0; while(p-5>=700 && ur(interp(s,"t",p-5),interp(s,"td",p-5))>=95) p-=5;
    const inv=interp(s,"t",Math.max(p0-50,700))>s.t[0];
    suolo={nome:"Nebbia"+(s.t[0]<0?" congelantesi":""),base:p0,top:Math.min(p,p0-5),nota:inv?"con inversione":""};
    inizio=suolo.top;
  } else if(u0>=85 && vento<=10) suolo={nome:"Foschia",nota:""};
  let c=null;
  const chiudi=()=>{ if(!c) return;
    const zb=quota(s,c.base), zt=quota(s,c.top);
    const sigma=c.base/p0, pc=sigma>.8?m.lcc:sigma>.45?m.mcc:m.hcc;
    if(pc<5){ c=null; return; }
    const sigle=pc>=88?["OVC",.55]:pc>=55?["BKN",.4]:pc>=30?["SCT",.27]:["FEW",.15], cop=[0,...sigle], esteso=pc>=55;
    let nome;
    if(zb<2000 && zt-zb>3000 && esteso) nome="Nembostrati";
    else if(zb<2000) nome=!esteso?"Cumuli/Stratocumuli":zb<600?"Strati":"Stratocumuli";
    else if(zb<6000) nome=esteso?"Altostrati":"Altocumuli";
    else nome=esteso?"Cirrostrati":"Cirri";
    strati.push({nome,sigla:cop[1],alfa:cop[2],base:c.base,top:c.top,zb,zt}); c=null;
  };
  for(let p=inizio;p>=200;p-=10){
    const t=interp(s,"t",p), u=ur(t,interp(s,"td",p));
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

/* grafico */
const sk=$("sk"), ctx=sk.getContext("2d"), W=820, H=820, M={l:48,r:70,t:14,b:34};
const PW=W-M.l-M.r, PH=H-M.t-M.b, PB=1050, PT=100, T0=-40, T1=45;
let view={s:1,x:0,y:0}, it=0, gi=Math.floor(D.lats.length/2), gj=Math.floor(D.lons.length/2);
let S, A, N, t0, td0, tdBaseDrag, mouse=null, drag=null, timer=null;
const dpr=window.devicePixelRatio||1; sk.width=W*dpr; sk.height=H*dpr;
const fy = p => Math.log(PB/p)/Math.log(PB/PT);
const Y = p => (M.t+PH*(1-fy(p)))*view.s+view.y;
const X = (t,p) => (M.l+PW*(t-T0)/(T1-T0)+fy(p)*PH)*view.s+view.x;
const Pdi = y => PB*Math.pow(PT/PB,1-((y-view.y)/view.s-M.t)/PH);
const Tdi = (x,p) => T0+((x-view.x)/view.s-M.l-fy(p)*PH)*(T1-T0)/PW;
function linea(pts,col,w=1,dash=[]){
  ctx.beginPath(); ctx.strokeStyle=col; ctx.lineWidth=w; ctx.setLineDash(dash);
  pts.forEach(([t,p],i)=>i?ctx.lineTo(X(t,p),Y(p)):ctx.moveTo(X(t,p),Y(p)));
  ctx.stroke(); ctx.setLineDash([]);
}
const serie=(f,a=PB,b=PT)=>{const r=[]; for(let p=a;p>=b;p-=10) r.push([f(p),p]); return r;};
function barba(x,y,u,v){
  let n=Math.round(Math.hypot(u,v)/5)*5;
  ctx.strokeStyle=ctx.fillStyle="#333"; ctx.lineWidth=1.2;
  if(!n){ ctx.beginPath(); ctx.arc(x,y,3,0,7); ctx.stroke(); return; }
  ctx.save(); ctx.translate(x,y); ctx.rotate(Math.atan2(-u,-v));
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
  if(vis.iso) for(let t=-120;t<=50;t+=10) linea([[t,PB],[t,PT]],t===0?"#00a6c8":"#d0d0d0",t===0?1.8:1);
  if(vis.nubi){
    const fascia=(b,t,col,testo,x)=>{ ctx.fillStyle=col; ctx.fillRect(M.l,Y(t),PW,Math.max(Y(b)-Y(t),3));
      ctx.fillStyle="#333"; ctx.font="bold 11px system-ui"; ctx.fillText(testo,x,(Y(b)+Y(t))/2+4); };
    for(const c of N.strati) fascia(c.base,c.top,`rgba(120,135,150,${c.alfa})`,`${c.nome} ${c.sigla}`,M.l+6);
    if(N.suolo&&N.suolo.top) fascia(N.suolo.base,N.suolo.top,"rgba(230,190,40,.45)",N.suolo.nome,M.l+130);
    if(N.conv) fascia(N.conv.base,N.conv.top,"rgba(150,90,200,.12)",N.conv.nome+" (possibili)",M.l+PW-170);
  }
  if(vis.dry) for(let th=-30;th<=180;th+=15) linea(serie(p=>(th+K)*Math.pow(p/1000,RD/CP)-K),"#c98a4b88");
  if(vis.moist) for(let t=-10;t<=35;t+=5){
    const pts=[]; let x=t; for(let p=1000;p>=200;p-=10){ pts.push([x,p]); x-=10*gamma(p-5,x); }
    linea(pts,"#3a8fb788");
  }
  if(vis.mix) for(const w of [1,2,4,7,10,16,24]){
    const f=p=>tdDaE(w/1000*p/(0.622+w/1000));
    linea(serie(f,PB,400),"#8a63b888",1,[4,4]);
    ctx.fillStyle="#8a63b8"; ctx.font="10px system-ui"; ctx.fillText(w,X(f(400),400)-4,Y(400)-4);
  }
  for(let i=1;i<A.par.length;i++){
    const q=A.par[i], a=A.par[i-1];
    if(!q.tipo||!vis[q.tipo]||isNaN(a.te)||isNaN(q.te)) continue;
    ctx.fillStyle=q.tipo==="CAPE"?"#ff6b6b55":"#4d8ef755"; ctx.beginPath();
    ctx.moveTo(X(a.te,a.p),Y(a.p)); ctx.lineTo(X(a.t,a.p),Y(a.p)); ctx.lineTo(X(q.t,q.p),Y(q.p)); ctx.lineTo(X(q.te,q.p),Y(q.p)); ctx.fill();
  }
  if(vis.T) linea(S.p.map((p,i)=>[S.t[i],p]),"#d62728",2.6);
  if(vis.Td) linea(S.p.map((p,i)=>[S.td[i],p]),"#2ca02c",2.6);
  if(vis.P){
    linea(A.par.map(q=>[q.t,q.p]),"#111",1.8,[7,4]);
    ctx.fillStyle="#111"; ctx.font="bold 11px system-ui";
    for(const [n,p] of [["LCL",A.pL],["LFC",A.lfc],["EL",A.el]]){
      if(isNaN(p)) continue; const q=A.par.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
      ctx.beginPath(); ctx.arc(X(q.t,p),Y(p),3,0,7); ctx.fill(); ctx.fillText(n,X(q.t,p)+7,Y(p)+4);
    }
  }
  for(const [t,c] of [[t0,"#d62728"],[td0,"#2ca02c"]]){
    ctx.beginPath(); ctx.arc(X(t,S.p[0]),Y(S.p[0]),7,0,7); ctx.fillStyle=c; ctx.fill();
    ctx.strokeStyle="#fff"; ctx.lineWidth=2; ctx.stroke();
  }
  if(mouse){ ctx.strokeStyle="#0008"; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(M.l,mouse.y); ctx.lineTo(M.l+PW,mouse.y); ctx.stroke(); }
  ctx.restore();
  ctx.strokeStyle="#444"; ctx.lineWidth=1; ctx.strokeRect(M.l,M.t,PW,PH);
  ctx.fillStyle="#222"; ctx.font="11px system-ui";
  for(const p of [1000,925,850,700,600,500,400,300,250,200,150,100]){
    const y=Y(p); if(y>=M.t&&y<=M.t+PH) ctx.fillText(p,14,y+4);
  }
  for(let t=-120;t<=50;t+=10){ const x=(M.l+PW*(t-T0)/(T1-T0)+fy(Pdi(M.t+PH))*PH)*view.s+view.x;
    if(x>=M.l&&x<=M.l+PW) ctx.fillText(t+"°",x-8,M.t+PH+16); }
  ctx.fillText("hPa",14,M.t+PH+16);
  if(vis.vento) S.p.forEach((p,i)=>{ const y=Y(p); if(y>=M.t&&y<=M.t+PH) barba(W-32,y,S.u[i],S.v[i]); });
}
function lettura(){
  const p=mouse?Pdi(mouse.y):NaN, t=interp(S,"t",p);
  if(isNaN(t)){ $("lettura").textContent="Passa il mouse sul grafico"; return; }
  const td=interp(S,"td",p), u=interp(S,"u",p), v=interp(S,"v",p);
  const q=A.par.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
  $("lettura").textContent=`${p.toFixed(0)} hPa · ${quota(S,p).toFixed(0)} m dal suolo · T ${t.toFixed(1)}° · Td ${td.toFixed(1)}° · UR ${(100*es(td)/es(t)).toFixed(0)}% · particella ${q.t.toFixed(1)}° · vento ${((Math.atan2(-u,-v)*180/Math.PI+360)%360).toFixed(0)}° ${Math.hypot(u,v).toFixed(0)} kt`;
}
function indici(){
  const f=(x,d=0)=>isNaN(x)?"n/d":x.toFixed(d);
  $("indici").innerHTML=[
   ["CAPE",f(A.cape)+" J/kg","Energia per la convezione: <300 debole, 1000-2500 moderata-forte"],
   ["CIN",f(A.cin)+" J/kg","Energia che ostacola il sollevamento"],
   ["LCL",f(A.pL)+" hPa","Livello di condensazione: base delle nubi"],
   ["LFC",f(A.lfc)+" hPa","Da qui la particella sale da sola"],
   ["EL",f(A.el)+" hPa","Livello di equilibrio: sommità delle nubi convettive"],
   ["LI",f(A.li,1),"Lifted Index: negativo = instabile"],
   ["K",f(A.k),"K index: >30 temporali probabili"],
   ["TT",f(A.tt),"Total Totals: >44 temporali possibili"],
   ["PW",f(A.pw,1)+" mm","Acqua precipitabile nella colonna"]
  ].map(r=>`<tr><td><abbr title="${r[2]}">${r[0]}</abbr></td><td>${r[1]}</td></tr>`).join("");
}
function elencoNubi(){
  const m=x=>isNaN(x)?"n/d":(Math.round(x/100)*100).toFixed(0);
  const r=[];
  if(N.suolo) r.push([N.suolo.nome,N.suolo.top?`fino a ${m(quota(S,N.suolo.top))} m ${N.suolo.nota}`:"al suolo"]);
  N.strati.forEach(c=>r.push([`${c.nome} ${c.sigla}`,`${m(c.zb)}–${m(c.zt)} m`]));
  if(N.conv) r.push([N.conv.nome+" (possibili)",`${m(N.conv.zb)}–${m(N.conv.zt)} m`]);
  const c=D.tempi[it].griglia[gi][gj];
  const mod=[["Copertura totale","tcc"],["Basse","lcc"],["Medie","mcc"],["Alte","hcc"]].map(([n,k])=>[n,`${c[k].toFixed(0)}%`]);
  $("nubi").innerHTML=[...mod,...r].map(x=>`<tr><td>${x[0]}</td><td>${x[1]}</td></tr>`).join("");
}
function ricalcola(){ A=analizza(S,t0,td0); N=nubi(S,A,D.tempi[it].griglia[gi][gj]); elencoNubi(); indici(); disegna(); lettura(); }
function carica(){
  const T=D.tempi[it]; S=profilo(T.griglia[gi][gj]); t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0;
  $("quando").textContent=`${T.valida} (+${T.step}h, corsa ${D.corsa})`;
  $("punto").textContent=`${D.lats[gi].toFixed(2)}N ${D.lons[gj].toFixed(2)}E`;
  punti.forEach((m,n)=>{ const on=n===gi*D.lons.length+gj; m.setStyle({color:on?"#d35400":"#1f4e79",fillColor:on?"#f5a623":"#3a8fd7"}).setRadius(on?8:4); });
  ricalcola();
}
$("reset-par").onclick=()=>{ t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0; ricalcola(); };
$("tempo").max=D.tempi.length-1;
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
  d.innerHTML=`<summary><input type="checkbox" checked><span class="sw" style="background:${col}"></span>${nome}</summary><p>${testo}</p>`;
  const c=d.querySelector("input");
  c.onclick=e=>e.stopPropagation(); c.onchange=()=>{vis[id]=c.checked; disegna();};
  $("legenda").appendChild(d);
});
const vicinoA=(a,p)=>a.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
const suLinea=m=>{ const p=Pdi(m.y); return vis.P && p<=S.p[0] && p>=PT && Math.abs(m.x-X(vicinoA(A.par,p).t,p))<10; };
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
sk.onpointerdown=e=>{
  const m=pos(e), near=t=>Math.hypot(m.x-X(t,S.p[0]),m.y-Y(S.p[0]))<12;
  if(near(t0)){ drag="t"; tdBaseDrag=td0; }
  else if(near(td0)){ drag="td"; }
  else if(suLinea(m)){ drag="par"; tdBaseDrag=td0; }
  else { drag={x:m.x-view.x,y:m.y-view.y}; }
  sk.setPointerCapture(e.pointerId);
};
sk.onpointermove=e=>{
  mouse=pos(e);
  if(drag==="t"){
    t0=Tdi(mouse.x,S.p[0]);
    td0=Math.min(tdBaseDrag,t0);
    ricalcola(); return;
  }
  if(drag==="td"){
    td0=Math.min(Tdi(mouse.x,S.p[0]),t0);
    tdBaseDrag=td0;
    ricalcola(); return;
  }
  if(drag==="par"){ spostaParticella(mouse,tdBaseDrag); lettura(); return; }
  sk.style.cursor=suLinea(mouse)?"ew-resize":"crosshair";
  if(drag){ view.x=mouse.x-drag.x; view.y=mouse.y-drag.y; }
  disegna(); lettura();
};
sk.onpointerup=()=>drag=null;
sk.onpointerleave=()=>{mouse=null; disegna(); lettura();};
sk.onwheel=e=>{
  e.preventDefault(); const m=pos(e), s=Math.min(6,Math.max(1,view.s*(e.deltaY<0?1.15:1/1.15))), k=s/view.s;
  view=s===1?{s:1,x:0,y:0}:{s,x:m.x-(m.x-view.x)*k,y:m.y-(m.y-view.y)*k}; disegna();
};
sk.ondblclick=()=>{view={s:1,x:0,y:0}; disegna();};
carica();
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description="Skew-T ECMWF interattivo in HTML")
    ap.add_argument("--lat", type=float, default=42.491205)
    ap.add_argument("--lon", type=float, default=14.021875)
    ap.add_argument("--raggio", type=float, default=0.25, help="gradi attorno al punto")
    ap.add_argument("--ore", type=int, default=36, help="orizzonte di previsione")
    ap.add_argument("--passo", type=int, default=6, help="passo temporale in ore (es. 3 o 6)")
    ap.add_argument("--workers", type=int, default=4, help="download paralleli per step")
    ap.add_argument("-o", "--output", default="skewt.html")
    ap.add_argument("--no-server", action="store_true", help="crea solo il file HTML")
    args = ap.parse_args()

    dati = scarica(
        args.lat,
        args.lon,
        args.raggio,
        args.ore,
        args.passo,
        workers=args.workers,
    )
    out = Path(args.output).resolve()
    safe_json = json.dumps(dati).replace("</", "<\\/")
    out.write_text(HTML.replace("__DATA__", safe_json), encoding="utf-8")
    print(out)
    if args.no_server:
        return

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(SimpleHTTPRequestHandler, directory=str(out.parent)),
    )
    url = f"http://localhost:{server.server_port}/{quote(out.name)}"
    print(url, "(Ctrl+C per chiudere)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
