#!/usr/bin/env python3
# pip install ecmwf-opendata cfgrib eccodes numpy xarray
import argparse
import bz2
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import webbrowser

import numpy as np

LIVELLI = [1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100]


def _pulisci_cache(attuale):
    """Elimina le cartelle delle altre corse (nome AAAAMMGGHH)."""
    for p in attuale.parent.iterdir():
        if p != attuale and p.is_dir() and len(p.name) == 10 and p.name.isdigit():
            shutil.rmtree(p, ignore_errors=True)


def _scarica_file(client, target, **richiesta):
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


def _scarica_step(corsa, step, lats, lons, cache):
    from ecmwf.opendata import Client
    import cfgrib

    client = Client(source="ecmwf")
    comune = {
        "date": corsa.strftime("%Y%m%d"),
        "time": corsa.hour,
        "step": step,
        "type": "fc",
    }
    pl_path = cache / f"plq_{step}.grib2"
    sfc_path = cache / f"sfc_{step}.grib2"

    _scarica_file(
        client,
        pl_path,
        **comune,
        levtype="pl",
        levelist=LIVELLI,
        param=["t", "r", "q", "u", "v"],
    )
    _scarica_file(
        client,
        sfc_path,
        **comune,
        levtype="sfc",
        param=["2t", "2d", "10u", "10v", "sp", "tcc", "lcc", "mcc", "hcc"],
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
                "q": d["q"][:, i, j].tolist(),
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
    cache = Path.home() / ".cache" / "skewt" / f"{corsa:%Y%m%d%H}"
    cache.mkdir(parents=True, exist_ok=True)
    _pulisci_cache(cache)
    with ThreadPoolExecutor(max_workers=min(workers, len(steps) or 1)) as pool:
        futures = {
            pool.submit(_scarica_step, corsa, step, lats, lons, cache): step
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


# ---------- GFS (NOAA NOMADS) e ICON-EU (DWD) ----------
def _http(url, target=None, metodo="GET"):
    """Scarica con 3 tentativi; un 404 (dato non pubblicato) esce subito."""
    if target is not None and target.exists():
        return
    for tentativo in range(3):
        try:
            richiesta = Request(url, method=metodo, headers={"User-Agent": "skewt"})
            with urlopen(richiesta, timeout=120) as risposta:
                dati = risposta.read()
            if target is not None:
                if url.endswith(".bz2"):
                    dati = bz2.decompress(dati)
                if not dati.startswith(b"GRIB"):
                    raise ValueError(f"risposta non GRIB da {url}")
                parziale = target.with_suffix(".part")
                parziale.write_bytes(dati)
                parziale.replace(target)
            return
        except Exception as e:
            if getattr(e, "code", None) == 404 or tentativo == 2:
                raise
            time.sleep(5 * (tentativo + 1))


def _leggi(path, punti):
    """Per ogni messaggio GRIB: chiavi e valori nei punti più vicini."""
    import eccodes as ec

    with open(path, "rb") as f:
        while (gid := ec.codes_grib_new_from_file(f)) is not None:
            try:
                chiavi = {k: ec.codes_get(gid, k) for k in (
                    "parameterCategory", "parameterNumber", "typeOfLevel",
                    "level", "productDefinitionTemplateNumber")}
                valori = [ec.codes_grib_find_nearest(gid, a, o)[0]["value"] for a, o in punti]
            finally:
                ec.codes_release(gid)
            yield chiavi, np.array(valori, dtype=float)


def _record(corsa, step, c, nlat, nlon):
    def num(a, cifre=1):
        return np.round(a, cifre).tolist()

    def cella(n):
        return {
            "sp": num(c["sp"][n] / 100.0),
            "t2": num(c["t2"][n] - 273.15),
            "d2": num(c["d2"][n] - 273.15),
            **{k: num(c[k][n]) for k in ("u10", "v10", "tcc", "lcc", "mcc", "hcc")},
            "t": num(c["t"][:, n] - 273.15),
            "q": c["q"][:, n].tolist(),
            **{k: num(c[k][:, n]) for k in ("r", "u", "v")},
        }

    return {
        "step": step,
        "valida": f"{corsa + timedelta(hours=step):%d/%m %H} UTC",
        "griglia": [[cella(i * nlon + j) for j in range(nlon)] for i in range(nlat)],
    }


def _file_gfs(corsa, step, lats, lons, cache):
    livelli = [f"lev_{p}_mb" for p in LIVELLI] + [f"lev_{x}" for x in (
        "surface", "2_m_above_ground", "10_m_above_ground", "entire_atmosphere",
        "low_cloud_layer", "middle_cloud_layer", "high_cloud_layer")]
    variabili = ["TMP", "DPT", "SPFH", "RH", "UGRD", "VGRD", "PRES", "TCDC", "LCDC", "MCDC", "HCDC"]
    area = {
        "leftlon": min(lons) - 0.25, "rightlon": max(lons) + 0.25,
        "bottomlat": min(lats) - 0.25, "toplat": max(lats) + 0.25,
    }
    query = {
        "dir": f"/gfs.{corsa:%Y%m%d}/{corsa:%H}/atmos",
        "file": f"gfs.t{corsa:%H}z.pgrb2.0p25.f{step:03d}",
        **{f"var_{v}": "on" for v in variabili},
        **{k: "on" for k in livelli},
        "subregion": "",
        **area,
    }
    target = cache / f"{step}_{min(lats)}_{min(lons)}_{len(lats)}.grib2"
    _http("https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl?" + urlencode(query), target)
    return target


def _campi_gfs(path, punti):
    c = {}
    quota = {k: np.full((len(LIVELLI), len(punti)), np.nan) for k in "tqruv"}
    in_quota = {(0, 0): "t", (1, 0): "q", (1, 1): "r", (2, 2): "u", (2, 3): "v"}
    al_suolo = {(0, 0): "t2", (0, 6): "d2", (2, 2): "u10", (2, 3): "v10", (3, 0): "sp",
                (6, 1): "tcc", (6, 3): "lcc", (6, 4): "mcc", (6, 5): "hcc"}
    for k, val in _leggi(path, punti):
        codice = (k["parameterCategory"], k["parameterNumber"])
        if k["productDefinitionTemplateNumber"] != 0:
            continue  # salta le medie temporali
        if k["typeOfLevel"] == "isobaricInhPa":
            if codice in in_quota and k["level"] in LIVELLI:
                quota[in_quota[codice]][LIVELLI.index(k["level"])] = val
        elif codice in al_suolo and not (codice == (0, 0) and k["typeOfLevel"] == "surface"):
            c[al_suolo[codice]] = val
    return {**c, **quota}


def _url_icon(corsa, var, step=0, livello=None):
    quota = f"/lvt1/100/lv1/{livello * 100}" if livello else ""  # livello in Pa
    return (f"https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/{var}{quota}"
            f"/r/{corsa:%Y-%m-%dT%H}%3A00/s/PT{step:03d}H00M.grib2")


def _file_icon(corsa, step, cache):
    chiavi = [(v, None) for v in ("T_2M", "TD_2M", "U_10M", "V_10M", "PS", "CLCT", "CLCL", "CLCM", "CLCH")]
    chiavi += [(v, p) for v in ("T", "RELHUM", "U", "V") for p in LIVELLI]
    return {(v, p): (_url_icon(corsa, v, step, p), cache / f"{v}_{p or 'suolo'}_{step:03d}.grib2")
            for v, p in chiavi}


def _valori(path):
    import eccodes as ec

    with open(path, "rb") as f:
        gid = ec.codes_grib_new_from_file(f)
        try:
            return ec.codes_get_values(gid)
        finally:
            ec.codes_release(gid)


def _indici_icon(corsa, cache, punti):
    """Griglia triangolare: cerca la cella più vicina a ogni punto."""
    coordinate = []
    for nome in ("CLAT", "CLON"):
        target = cache / f"{nome}.grib2"
        _http(_url_icon(corsa, nome), target)
        coordinate.append(_valori(target))
    clat, clon = coordinate
    indici = []
    for a, o in punti:
        dist = (clat - a) ** 2 + (((clon - o + 180) % 360 - 180) * np.cos(np.radians(a))) ** 2
        n = int(np.argmin(dist))
        if dist[n] > 0.2 ** 2:
            raise ValueError("punto fuori dal dominio ICON-EU")
        indici.append(n)
    return indici


def _campi_icon(file, indici):
    def val(var, livello=None):
        return _valori(file[var, livello][1])[indici]

    nomi = {"t2": "T_2M", "d2": "TD_2M", "u10": "U_10M", "v10": "V_10M", "sp": "PS",
            "tcc": "CLCT", "lcc": "CLCL", "mcc": "CLCM", "hcc": "CLCH"}
    c = {k: val(v) for k, v in nomi.items()}
    for k, v in (("t", "T"), ("r", "RELHUM"), ("u", "U"), ("v", "V")):
        c[k] = np.array([val(v, p) for p in LIVELLI])
    # q sui livelli di pressione ricavata dall'umidità relativa
    tc = c["t"] - 273.15
    e = 6.112 * np.exp(17.67 * tc / (tc + 243.5)) * np.clip(c["r"], 0, 100) / 100
    c["q"] = 0.622 * e / (np.array(LIVELLI, dtype=float)[:, None] - 0.378 * e)
    return c


def scarica_altro(modello, lats, lons, ore, passo, workers=4):
    if modello == "icon-eu":
        if not (29.5 <= min(lats) and max(lats) <= 70.5 and -23.5 <= min(lons) and max(lons) <= 62.5):
            raise ValueError("punto fuori dal dominio ICON-EU")
    steps = list(range(0, ore + 1, passo))
    punti = [(float(a), float(o)) for a in lats for o in lons]
    adesso = datetime.now(timezone.utc)
    corsa = adesso.replace(hour=adesso.hour // 6 * 6, minute=0, second=0, microsecond=0)

    for _ in range(6):  # cerca l'ultima corsa completa
        cache = Path.home() / ".cache" / "skewt" / modello / f"{corsa:%Y%m%d%H}"
        cache.mkdir(parents=True, exist_ok=True)
        try:
            if modello == "gfs":
                _file_gfs(corsa, steps[-1], lats, lons, cache)
            else:
                ultimi = _file_icon(corsa, steps[-1], cache)
                for chiave in (("CLCH", None), ("V", LIVELLI[-1])):
                    _http(ultimi[chiave][0], metodo="HEAD")
            break
        except Exception as e:
            errore = e
            corsa -= timedelta(hours=6)
    else:
        raise RuntimeError(f"nessuna corsa disponibile, ultimo errore: {errore}")

    _pulisci_cache(cache)
    indici = _indici_icon(corsa, cache, punti) if modello == "icon-eu" else None
    tempi = []
    for step in steps:
        if modello == "gfs":
            campi = _campi_gfs(_file_gfs(corsa, step, lats, lons, cache), punti)
            time.sleep(1)  # NOMADS limita le richieste troppo ravvicinate
        else:
            file = _file_icon(corsa, step, cache)
            with ThreadPoolExecutor(max_workers=max(1, workers * 2)) as pool:
                list(pool.map(lambda x: _http(*x), file.values()))
            campi = _campi_icon(file, indici)
        tempi.append(_record(corsa, step, campi, len(lats), len(lons)))
        print(f"{modello}: step +{step}h completato")
    return {"corsa": f"{corsa:%d/%m/%Y %H}Z", "tempi": tempi}


def scarica_modelli(nomi, lat, lon, raggio, ore, passo, workers):
    n = max(0, int(round(raggio / 0.25)))
    lats = np.round(lat * 4) / 4 + np.arange(n, -n - 1, -1) * 0.25
    lons = np.round(lon * 4) / 4 + np.arange(-n, n + 1) * 0.25
    modelli = {}
    for nome in nomi:
        try:
            if nome == "ecmwf":
                d = scarica(lat, lon, raggio, ore, passo, workers)
                d = {"corsa": d["corsa"], "tempi": d["tempi"]}
            else:
                d = scarica_altro(nome, lats, lons, ore, passo, workers)
            modelli[nome.upper()] = d
        except Exception as e:
            print(f"{nome}: non disponibile ({e})")
    if not modelli:
        raise SystemExit("Nessun modello scaricato")
    return {"lats": lats.tolist(), "lons": lons.tolist(), "livelli": LIVELLI, "modelli": modelli}


HTML = r"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Skew-T</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0b0f15;color:#dbe2ec;color-scheme:dark;font:12px/1.3 system-ui,sans-serif;font-variant-numeric:tabular-nums}
.wrap{display:flex;gap:6px;justify-content:center;align-items:flex-start;padding:4px}
#main,.box{background:#131a23;border:1px solid #273140;border-radius:6px;padding:4px}
.bar{display:flex;gap:6px;align-items:center;width:0;min-width:100%;white-space:nowrap}
#tempo{flex:1;min-width:60px}
#sk{display:block;height:calc(100vh - 62px);aspect-ratio:1;max-width:calc(100vw - 346px);object-fit:contain;cursor:crosshair;touch-action:none}
#lettura{overflow:hidden;text-overflow:ellipsis;font-size:11px;height:15px}
aside{width:320px;display:flex;flex-direction:column;gap:4px;max-height:calc(100vh - 8px);overflow:auto}
#mappa{height:130px;margin-top:2px;border-radius:4px}
table{width:100%;border-collapse:collapse;font-size:11px}
td{padding:0}td:last-child{text-align:right;font-weight:600}
#indici{display:flex;gap:10px;font-size:11px;line-height:1.45;white-space:nowrap}
#indici table{width:auto}
#indici td[data-i]{cursor:pointer;text-decoration:underline dotted}
#spiega{margin:4px 0 0;padding-top:4px;border-top:1px solid #273140;font-size:11px}
#indici td:first-child{padding-right:6px;color:#8d9aad}
#indici td:last-child{text-align:left}
#legenda{display:grid;grid-template-columns:1fr 1fr;font-size:11px}
details[open]{grid-column:1/-1}details p{margin:2px 0 4px 18px;color:#8d9aad}
summary{cursor:pointer;display:flex;align-items:center;gap:3px;white-space:nowrap}
summary input{margin:0;width:11px;height:11px}
.sw{width:8px;height:8px;border-radius:2px;flex:none}
select{background:#1d2633;color:inherit;border:1px solid #273140;border-radius:4px;font-size:12px}
button{cursor:pointer;border:1px solid #273140;background:#1d2633;color:inherit;border-radius:4px;padding:1px 7px;font-size:11px}
small{color:#8d9aad;font-size:10px}
nav,.passo{display:none}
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
#tempo{height:40px;min-width:0}select{height:40px;font-size:15px}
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
.leaflet-tile{filter:invert(1) hue-rotate(180deg) brightness(.85)}
</style></head><body>
<div class="wrap">
<div id="main">
  <canvas id="sk"></canvas>
  <div class="bar">
    <button class="passo" id="prec" aria-label="Ora precedente">‹</button>
    <button id="play" title="Riproduci/Pausa">▶</button>
    <input type="range" id="tempo" min="0" value="0">
    <button class="passo" id="succ" aria-label="Ora successiva">›</button>
    <select id="modello" aria-label="Modello"></select>
    <b id="quando"></b>
    <button id="reset-par" title="Ripristina T e Td al suolo. Rotella: zoom · Trascina: sposta · Doppio clic: reset vista · Trascina la linea bianca o i pallini: modifica particella">Reset</button>
  </div>
  <div class="bar"><span id="lettura"></span></div>
</div>
<aside>
  <nav><button data-t="indici">Indici</button><button data-t="nubi">Nubi</button><button data-t="mappa">Mappa</button><button data-t="curve">Curve</button></nav>
  <div class="box" data-s="mappa"><b id="punto"></b><div id="mappa"></div></div>
  <div class="box" data-s="nubi"><table id="nubi"></table></div>
  <div class="box" data-s="indici"><div id="indici"></div><p id="spiega" hidden></p></div>
  <div class="box" data-s="curve"><div id="legenda"></div></div>
  <small>Dati: ECMWF IFS (CC BY 4.0), NOAA GFS, DWD ICON-EU. Nubi: stime automatiche.</small>
</aside>
</div>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
let modello=Object.keys(D.modelli)[0];
Object.assign(D,D.modelli[modello]);
const CURVE = [
 ["T","Temperatura","#d62728","Temperatura dell'aria alle varie quote. Dove cresce salendo c'è un'inversione: strato stabile che blocca i moti verticali."],
 ["Td","Punto di rugiada","#2ca02c","Temperatura a cui l'aria diventa satura. Vicina a T: aria umida, probabili nubi. Lontana: aria secca."],
 ["P","Particella","#f0f0f0","Percorso di una bolla d'aria sollevata dal suolo: adiabatica secca fino all'LCL, poi satura. A destra di T è più calda e sale da sola."],
 ["nubi","Nubi e nebbia","#8795a5","Copertura dal modello selezionato (totale, basse, medie, alte); quota degli strati stimata dove l'umidità relativa supera il 70%, nebbia con aria satura e vento debole al suolo."],
 ["Tw","Bulbo umido","#00bcd4","Temperatura raggiunta dall'aria per sola evaporazione. Vicino a 0 °C la precipitazione può essere nevosa."],
 ["CAPE","Area CAPE","#ff9896","Energia disponibile per la convezione. Più è ampia, più forti possono essere le correnti ascendenti."],
 ["CIN","Area CIN","#9ec5fe","Energia che inibisce il sollevamento: va vinta perché parta il temporale."],
 ["iso","Isoterme","#b0b0b0","Linee a temperatura costante, inclinate a 45°. In azzurro lo zero termico."],
 ["dry","Adiabatiche secche","#c98a4b","Raffreddamento di una particella non satura che sale (circa 9,8 °C/km)."],
 ["moist","Adiabatiche sature","#3a8fb7","Raffreddamento di una particella satura: più lento, perché la condensazione libera calore."],
 ["mix","Rapporto di mescolanza","#8a63b8","Linee a contenuto di vapore costante (g/kg). Da Td al suolo indicano dove avviene la condensazione."],
 ["vento","Barbe del vento","#c5cedb","Indicano la provenienza del vento. Mezza barba 5 nodi, barba intera 10, triangolo 50."]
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
  return {mu,ml,dc:Math.max(dc,0),zero,neve,s1:shear(1000),s6:shear(6000),h1:srh(1000),h3:srh(3000)};
}

/* grafico */
const sk=$("sk"), ctx=sk.getContext("2d"), MQ=matchMedia("(max-width:700px),(pointer:coarse) and (max-height:500px)");
let W, H, M, PW, PH, SK;
const PB=1050, PT=100, T0=-40, T1=45;
let view={s:1,x:0,y:0}, it=0, gi=Math.floor(D.lats.length/2), gj=Math.floor(D.lons.length/2);
let S=null, A, N, E, t0, td0, tdBaseDrag, mouse=null, drag=null, timer=null;
const dpr=window.devicePixelRatio||1; function dimensiona(){
  const mob=MQ.matches, r=sk.getBoundingClientRect();
  W=mob?Math.max(200,Math.round(r.width)):820; H=mob?Math.max(200,Math.round(r.height)):820;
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
  ctx.strokeStyle=ctx.fillStyle="#c5cedb"; ctx.lineWidth=1.2;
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
  if(vis.iso) for(let t=-120;t<=50;t+=10) linea([[t,PB],[t,PT]],t===0?"#22c7e8":"#2c3746",t===0?1.8:1);
  if(vis.nubi){
    const fascia=(b,t,col,nome)=>{ ctx.fillStyle=col; ctx.fillRect(M.l,Y(t),PW,Math.max(Y(b)-Y(t),3)); ctx.fillStyle="#aab6c8"; ctx.font="10px system-ui"; ctx.fillText(nome,M.l+4,Y(t)+10); };
    for(const c of N.strati) fascia(c.base,c.top,`rgba(120,135,150,${c.alfa})`,c.nome);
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
    ctx.fillStyle="#8a63b8"; ctx.font="10px system-ui"; ctx.fillText(w,X(f(400),400)-4,Y(400)-4);
  }
  for(let i=1;i<A.par.length;i++){
    const q=A.par[i], a=A.par[i-1];
    if(!q.tipo||!vis[q.tipo]||isNaN(a.te)||isNaN(q.te)) continue;
    ctx.fillStyle=q.tipo==="CAPE"?"#ff6b6b55":"#4d8ef755"; ctx.beginPath();
    ctx.moveTo(X(a.te,a.p),Y(a.p)); ctx.lineTo(X(a.t,a.p),Y(a.p)); ctx.lineTo(X(q.t,q.p),Y(q.p)); ctx.lineTo(X(q.te,q.p),Y(q.p)); ctx.fill();
  }
  if(vis.Tw) linea(S.p.map((p,i)=>[bulbo(p,S.t[i],S.td[i]),p]),"#00bcd4",1.6);
  if(vis.T) linea(S.p.map((p,i)=>[S.t[i],p]),"#d62728",2.6);
  if(vis.Td) linea(S.p.map((p,i)=>[S.td[i],p]),"#2ca02c",2.6);
  if(vis.P){
    linea(A.par.map(q=>[q.t,q.p]),"#f0f0f0",1.8,[7,4]);
    ctx.fillStyle="#f0f0f0"; ctx.font="bold 11px system-ui";
    for(const [n,p] of [["LCL",A.pL],["LFC",A.lfc],["EL",A.el]]){
      if(isNaN(p)) continue; const q=A.par.reduce((m,r)=>Math.abs(r.p-p)<Math.abs(m.p-p)?r:m);
      ctx.beginPath(); ctx.arc(X(q.t,p),Y(p),3,0,7); ctx.fill(); const testo=`${n} ${Math.round(quota(S,p)/10)*10} m`; // LCL a sinistra per non coprire LFC
      ctx.fillText(testo,n==="LCL"?X(q.t,p)-ctx.measureText(testo).width-22:X(q.t,p)+7,Y(p)+4);
    }
  }
  for(const [t,col] of [[t0,"#d62728"],[td0,"#2ca02c"]]){
    ctx.beginPath(); ctx.arc(X(t,S.p[0]),Y(S.p[0]),MQ.matches?8:6,0,7); ctx.fillStyle=col; ctx.fill(); ctx.strokeStyle="#fff"; ctx.lineWidth=1.5; ctx.stroke();
  }
  if(mouse){ ctx.strokeStyle="#fff8"; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(M.l,mouse.y); ctx.lineTo(M.l+PW,mouse.y); ctx.stroke(); }
  ctx.restore();
  ctx.strokeStyle="#5a687c"; ctx.lineWidth=1; ctx.strokeRect(M.l,M.t,PW,PH);
  ctx.fillStyle="#b7c2d1"; ctx.font="11px system-ui";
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
function ricalcola(){ A=analizza(S,t0,td0); N=nubi(S,A,D.tempi[it].griglia[gi][gj]); elencoNubi(); indici(); disegna(); lettura(); }
function carica(){
  const T=D.tempi[it]; S=profilo(T.griglia[gi][gj]); E=extra(S); t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0;
  $("quando").textContent=`${T.valida} (+${T.step}h, corsa ${D.corsa})`;
  $("punto").textContent=`${D.lats[gi].toFixed(2)}N ${D.lons[gj].toFixed(2)}E`;
  punti.forEach((m,n)=>{ const on=n===gi*D.lons.length+gj; m.setStyle({color:on?"#d35400":"#1f4e79",fillColor:on?"#f5a623":"#3a8fd7"}).setRadius(on?8:4); });
  ricalcola();
}
$("reset-par").onclick=()=>{ t0=S.t[0]; td0=S.td[0]; tdBaseDrag=td0; view={s:1,x:0,y:0}; ricalcola(); };
$("indici").onclick=e=>{
  const i=e.target.dataset.i; if(!i) return;
  scelto=scelto===i?null:i;
  $("spiega").hidden=!scelto; $("spiega").textContent=scelto?`${scelto}: ${SPIEGA[scelto]}`:"";
};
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
for(const n of Object.keys(D.modelli)) $("modello").add(new Option(n,n));
$("modello").onchange=e=>{
  const ora=D.tempi[it].valida;  // resta sulla stessa ora di validità, se c'è
  modello=e.target.value; Object.assign(D,D.modelli[modello]);
  const i=D.tempi.findIndex(x=>x.valida===ora);
  it=i>=0?i:Math.min(it,D.tempi.length-1);
  $("tempo").max=D.tempi.length-1; $("tempo").value=it; carica();
  if(i<0) $("lettura").textContent=`${modello} non ha le ${ora}: mostro ${D.tempi[it].valida}`;
};
dimensiona();
carica();
new ResizeObserver(()=>{ dimensiona(); disegna(); }).observe(sk);
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description="Skew-T interattivo in HTML (ECMWF, GFS, ICON-EU)")
    ap.add_argument("--lat", type=float, default=42.491205)
    ap.add_argument("--lon", type=float, default=14.021875)
    ap.add_argument("--raggio", type=float, default=0.25, help="gradi attorno al punto")
    ap.add_argument("--ore", type=int, default=72, help="orizzonte di previsione (massimo 72)")
    ap.add_argument("--passo", type=int, default=3, help="passo temporale in ore (es. 3 o 6)")
    ap.add_argument("--workers", type=int, default=4, help="download paralleli per step")
    ap.add_argument("-o", "--output", default="skewt.html")
    ap.add_argument("--no-server", action="store_true", help="crea solo il file HTML")
    ap.add_argument("--lan", action="store_true", help="apri il grafico anche dallo smartphone (stessa rete Wi-Fi)")
    ap.add_argument("--modelli", default="ecmwf,gfs,icon-eu", help="elenco tra ecmwf, gfs, icon-eu")
    args = ap.parse_args()
    nomi = [x.strip().lower() for x in args.modelli.split(",") if x.strip()]
    if not nomi or set(nomi) - {"ecmwf", "gfs", "icon-eu"}:
        ap.error("--modelli accetta solo ecmwf, gfs, icon-eu")
    if args.passo < 3 or args.passo % 3 or args.ore < 0 or args.ore > 72:
        ap.error("--passo deve essere un multiplo di 3 e --ore tra 0 e 72")

    dati = scarica_modelli(
        nomi,
        args.lat,
        args.lon,
        args.raggio,
        args.ore,
        args.passo,
        args.workers,
    )
    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    safe_json = json.dumps(dati).replace("</", "<\\/")
    out.write_text(HTML.replace("__DATA__", safe_json), encoding="utf-8")
    print(out)
    mancanti = [n for n in nomi if n.upper() not in dati["modelli"]]
    if args.no_server:
        if mancanti:  # il file è scritto, ma l'esito segnala l'errore
            raise SystemExit(f"Modelli mancanti: {', '.join(mancanti)}")
        return

    pagina = out.read_bytes()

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
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
