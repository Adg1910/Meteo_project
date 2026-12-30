import re, sys
from pathlib import Path
if len(sys.argv)!=2:
    sys.exit('Uso: python aggiorna_skewt.py tuo_script.py')
src=Path(sys.argv[1])
s=open(src,encoding='utf-8').read()
def R(a,b,n=1):
    global s
    assert s.count(a)==n,(a,s.count(a)); s=s.replace(a,b)
def cut(a,b,new):
    global s
    i=s.index(a); j=s.index(b,i); s=s[:i]+new+s[j:]
# --- Python
R('import tempfile\n','import time\n')
R('def _scarica_step(corsa, step, lats, lons, tmp_dir):','''def _scarica_file(client, target, **richiesta):
    """Riusa la cache; altrimenti scarica con 3 tentativi."""
    if target.exists():
        return
    parziale = target.with_suffix(".part")
    for tentativo in range(3):
        try:
            client.retrieve(**richiesta, target=str(parziale))
            parziale.replace(target)
            return
        except Exception:
            if tentativo == 2:
                raise
            time.sleep(5 * (tentativo + 1))


def _scarica_step(corsa, step, lats, lons, cache):''')
R('Path(tmp_dir) / f"pl_{step}.grib2"','cache / f"plq_{step}.grib2"')
R('Path(tmp_dir) / f"sfc_{step}.grib2"','cache / f"sfc_{step}.grib2"')
R('''    client.retrieve(
        **comune,
        levtype="pl",''','''    _scarica_file(
        client,
        pl_path,
        **comune,
        levtype="pl",''')
R('''param=["t", "r", "u", "v"],
        target=str(pl_path),''','''param=["t", "r", "q", "u", "v"],''')
R('''    client.retrieve(
        **comune,
        levtype="sfc",''','''    _scarica_file(
        client,
        sfc_path,
        **comune,
        levtype="sfc",''')
R('''
        target=str(sfc_path),''','')
R('"r": num(d["r"][:, i, j]),','"r": num(d["r"][:, i, j]),\n                "q": d["q"][:, i, j].tolist(),')
R('''    with tempfile.TemporaryDirectory() as tmp:
        with''','''    cache = Path.home() / ".cache" / "skewt" / f"{corsa:%Y%m%d%H}"
    cache.mkdir(parents=True, exist_ok=True)
    if True:
        with''')
R('lats, lons, tmp): step','lats, lons, cache): step')
a=s.index('    if True:\n'); b=s.index('    tempi = [risultati',a)
blocco=s[a:b].split('\n')[1:]
s=s[:a]+'\n'.join(l[4:] for l in blocco)+s[b:]
R('    args = ap.parse_args()\n','''    ap.add_argument("--lan", action="store_true", help="apri il grafico anche dallo smartphone (stessa rete Wi-Fi)")
    args = ap.parse_args()
    if args.passo < 3 or args.passo % 3 or args.ore < 0 or args.ore > 144:
        ap.error("--passo deve essere un multiplo di 3 e --ore tra 0 e 144")
''')
cut('    server = ThreadingHTTPServer(','    try:\n        server.serve_forever()','''    pagina = out.read_bytes()

    class Pagina(BaseHTTPRequestHandler):
        # serve solo il grafico, mai il resto della cartella
        def do_GET(self):
            if self.path != "/" + quote(out.name):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(pagina)))
            self.end_headers()
            self.wfile.write(pagina)

    server = ThreadingHTTPServer(("0.0.0.0" if args.lan else "127.0.0.1", 0), Pagina)
    url = f"http://localhost:{server.server_port}/{quote(out.name)}"
    print(url, "(Ctrl+C per chiudere)")
    if args.lan:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            try:
                so.connect(("10.255.255.255", 1))
                ip = so.getsockname()[0]
                print(f"Dallo smartphone: http://{ip}:{server.server_port}/{quote(out.name)}")
            except OSError:
                print("Indirizzo di rete non trovato")
    webbrowser.open(url)
''')
R('from functools import partial\nfrom http.server import SimpleHTTPRequestHandler,','from http.server import BaseHTTPRequestHandler,')
R('from pathlib import Path\n','from pathlib import Path\nimport socket\n')
# --- CSS / HTML
R('width=device-width,initial-scale=1">','width=device-width,initial-scale=1,viewport-fit=cover">')
cut('@media (max-width:700px)','.leaflet-tile{','''nav,.passo{display:none}
@media (max-width:700px),(pointer:coarse) and (max-height:500px){
html,body{height:100%;overflow:hidden;overscroll-behavior:none}
body{font-size:14px;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}
.wrap{flex-direction:column;align-items:stretch;height:100%;padding:3px;gap:3px}
#main{flex:1;min-height:0;display:flex;flex-direction:column;padding:2px}
.bar{width:auto;min-width:0;flex-wrap:wrap;gap:4px}
#quando{order:-1;width:100%;text-align:center;font-size:12px}
#sk{flex:1 1 0;min-height:0;width:100%;height:0;max-width:none;aspect-ratio:auto}
#lettura{white-space:normal;height:30px;line-height:15px;width:100%}
button,.passo{display:inline-block;min-width:40px;height:40px;font-size:15px}
#tempo{height:40px;min-width:0}
aside{width:auto;height:34%;flex:none;max-height:none;overflow:hidden}
nav{display:grid;grid-template-columns:repeat(4,1fr);gap:3px}
nav button[aria-pressed=true]{background:#2f4a6b;border-color:#5b86bd}
aside .box{display:none;flex:1;min-height:0;overflow:auto}
body[data-tab=indici] [data-s=indici],body[data-tab=nubi] [data-s=nubi],body[data-tab=curve] [data-s=curve]{display:block}
body[data-tab=mappa] [data-s=mappa]{display:flex;flex-direction:column}
#mappa{height:auto;flex:1;min-height:100px}
#indici{justify-content:space-between;font-size:13px;gap:6px}
#indici td{padding:5px 0}
#spiega,table,#legenda{font-size:13px}
summary{min-height:36px}summary input{width:20px;height:20px}
small{display:none}
}
@media (orientation:landscape) and (pointer:coarse) and (max-height:500px){
.wrap{flex-direction:row}aside{width:42%;height:auto}#quando{width:auto;order:0}#lettura{height:15px;white-space:nowrap}
}
''')
R('<button id="play"','<button class="passo" id="prec" aria-label="Ora precedente">‹</button>\n    <button id="play"')
R('<b id="quando">','<button class="passo" id="succ" aria-label="Ora successiva">›</button>\n    <b id="quando">')
R('Trascina linea nera o pallini','Trascina la linea bianca o i pallini')
R('<aside>\n','<aside>\n  <nav><button data-t="indici">Indici</button><button data-t="nubi">Nubi</button><button data-t="mappa">Mappa</button><button data-t="curve">Curve</button></nav>\n')
R('<div class="box"><b id="punto">','<div class="box" data-s="mappa"><b id="punto">')
R('<div class="box"><table id="nubi">','<div class="box" data-s="nubi"><table id="nubi">')
R('<div class="box"><div id="indici">','<div class="box" data-s="indici"><div id="indici">')
R('<div class="box"><div id="legenda">','<div class="box" data-s="curve"><div id="legenda">')
# --- JS: umidità, CIN, nubi
R('v:[c.v10*1.94384]};','v:[c.v10*1.94384],r:[ur(c.t2,c.d2)]};')
R('const e=es(c.t[i])*rh/100;','const q=Math.max(c.q[i],0), e=q*p/(0.622+0.378*q);\n    o.r.push(rh);')
R('return {par,pL,cape,cin,','return {par,pL,cape,cin:iL>=0?cin:NaN,')
R('const t=interp(s,"t",p), u=ur(t,interp(s,"td",p));','const u=interp(s,"r",p);')
R('ur(interp(s,"t",p-5),interp(s,"td",p-5))>=95','interp(s,"r",p-5)>=95')
R('Vicina a 0 la convezione','n/d se non esiste un LFC. Vicina a 0 la convezione')
R('const fascia=(b,t,col)=>{ ctx.fillStyle=col; ctx.fillRect(M.l,Y(t),PW,Math.max(Y(b)-Y(t),3)); };','const fascia=(b,t,col,nome)=>{ ctx.fillStyle=col; ctx.fillRect(M.l,Y(t),PW,Math.max(Y(b)-Y(t),3)); ctx.fillStyle="#aab6c8"; ctx.font="10px system-ui"; ctx.fillText(nome,M.l+4,Y(t)+10); };')
s=re.sub(r'(fascia\([^;]*?\.nome(?:\+" \(possibili\)")?),M\.l\+[^)]*\)',r'\1)',s)
R('const r=[];\n  const c','const r=[], z=x=>`${m(x)} m`;\n  if(N.suolo) r.push([N.suolo.nome,N.suolo.top?"al suolo "+(N.suolo.nota||""):"al suolo"]);\n  for(const x of N.strati) r.push([x.nome,`${m(x.zb)}–${z(x.zt)}`]);\n  if(N.conv) r.push([N.conv.nome+" (possibili)",`${m(N.conv.zb)}–${z(N.conv.zt)}`]);\n  const c')
# --- JS: canvas adattivo
R('W=820, H=820, M={l:92,r:70,t:14,b:34};\nconst PW=W-M.l-M.r, PH=H-M.t-M.b, PB','MQ=matchMedia("(max-width:700px),(pointer:coarse) and (max-height:500px)");\nlet W, H, M, PW, PH, SK;\nconst PB')
R('let S, A,','let S=null, A,')
R('sk.width=W*dpr; sk.height=H*dpr;','''function dimensiona(){
  const mob=MQ.matches, r=sk.getBoundingClientRect();
  W=mob?Math.max(200,Math.round(r.width)):820; H=mob?Math.max(200,Math.round(r.height)):820;
  M=mob?{l:30,r:32,t:6,b:20}:{l:92,r:70,t:14,b:34};
  PW=W-M.l-M.r; PH=H-M.t-M.b; SK=mob?Math.min(PH,PW*.75):PH;
  sk.width=W*dpr; sk.height=H*dpr; view={s:1,x:0,y:0};
}''')
R('+fy(p)*PH)*view.s+view.x;','+fy(p)*SK)*view.s+view.x;')
R('-fy(p)*PH)*(T1-T0)/PW;','-fy(p)*SK)*(T1-T0)/PW;')
R('fy(Pdi(M.t+PH))*PH)','fy(Pdi(M.t+PH))*SK)')
R('ctx.fillText(isNaN(z)?`${p} hPa`:`${p} · ${Math.round(z/10)*10} m`,6,y+4);','ctx.fillText(MQ.matches?p:isNaN(z)?`${p} hPa`:`${p} · ${Math.round(z/10)*10} m`,MQ.matches?2:6,y+4);')
R('ctx.fillText("hPa · m suolo",6,','ctx.fillText(MQ.matches?"hPa":"hPa · m suolo",2,')
R('barba(W-32,y,','barba(W-(MQ.matches?16:32),y,')
R('  if(mouse){ ctx.strokeStyle','''  for(const [t,col] of [[t0,"#d62728"],[td0,"#2ca02c"]]){
    ctx.beginPath(); ctx.arc(X(t,S.p[0]),Y(S.p[0]),MQ.matches?8:6,0,7); ctx.fillStyle=col; ctx.fill(); ctx.strokeStyle="#fff"; ctx.lineWidth=1.5; ctx.stroke();
  }
  if(mouse){ ctx.strokeStyle''')
R('"Passa il mouse sul grafico"','MQ.matches?"Tocca il grafico per leggere i valori":"Passa il mouse sul grafico"')
R('t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0; ricalcola(); };','t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0; view={s:1,x:0,y:0}; ricalcola(); };')
# --- JS: tocco
R('Math.abs(m.x-X(vicinoA(A.par,p).t,p))<10;','Math.abs(m.x-X(vicinoA(A.par,p).t,p))<presa;')
cut('sk.onpointerdown=','sk.onwheel=','''let presa=10, pinch=null;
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
''')
cut('sk.onwheel=','sk.ondblclick=','sk.onwheel=e=>{ e.preventDefault(); zoom(pos(e),e.deltaY<0?1.15:1/1.15); disegna(); };\n')
R('carica();\n</script>','''const vai=d=>{ it=(it+d+D.tempi.length)%D.tempi.length; $("tempo").value=it; carica(); };
$("prec").onclick=()=>vai(-1);
$("succ").onclick=()=>vai(1);
const scheda=t=>{ document.body.dataset.tab=t;
  document.querySelectorAll("nav button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.t===t));
  if(t==="mappa") requestAnimationFrame(()=>{ mappa.invalidateSize(); mappa.setView([D.lats[gi],D.lons[gj]],9); });
};
document.querySelector("nav").onclick=e=>{ if(e.target.dataset.t) scheda(e.target.dataset.t); };
scheda("indici");
dimensiona();
carica();
new ResizeObserver(()=>{ dimensiona(); disegna(); }).observe(sk);
</script>''')
dest=src.with_name(src.stem+'_mobile.py')
compile(s,str(dest),'exec')
dest.write_text(s,encoding='utf-8')
print('Creato',dest)
