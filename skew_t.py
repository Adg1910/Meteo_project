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
# GFS e ICON-EU: risoluzione maggiore (i livelli non pubblicati vengono scartati)
LIVELLI_FINI = sorted({*LIVELLI, 975, 950, 900, 875, 850, 825, 800, 775, 750, 650, 550, 450, 350}, reverse=True)


def _ms(corsa, step):
    """Istante di validità in millisecondi (le corse sono in UTC)."""
    utc = corsa.replace(tzinfo=timezone.utc)
    return int((utc + timedelta(hours=step)).timestamp() * 1000)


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
    sfc_path = cache / f"sfc_tp_{step}.grib2"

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
        param=["2t", "2d", "10u", "10v", "sp", "tcc", "lcc", "mcc", "hcc"] + (["tp"] if step else []),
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
                if v == "tp" and sub[v].attrs.get("GRIB_units") == "m":
                    arr = arr * 1000.0  # m -> mm
                d[v] = arr
    if not step:
        d["tp"] = np.zeros_like(d["sp"])

    def num(a):
        return np.round(np.asarray(a, dtype=float), 1).tolist()

    griglia = [
        [
            {
                "sp": num(d["sp"][i, j] / 100.0),
                "pr": num(d["tp"][i, j]),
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
        "ms": _ms(corsa, step),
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
                    "level", "productDefinitionTemplateNumber", "startStep")}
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
            "pr": num(c["tp"][n]),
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
        "ms": _ms(corsa, step),
        "griglia": [[cella(i * nlon + j) for j in range(nlon)] for i in range(nlat)],
    }


def _file_gfs(corsa, step, lats, lons, cache):
    livelli = [f"lev_{p}_mb" for p in LIVELLI_FINI] + [f"lev_{x}" for x in (
        "surface", "2_m_above_ground", "10_m_above_ground", "entire_atmosphere",
        "low_cloud_layer", "middle_cloud_layer", "high_cloud_layer")]
    variabili = ["TMP", "DPT", "SPFH", "RH", "UGRD", "VGRD", "PRES", "TCDC", "LCDC", "MCDC", "HCDC", "APCP"]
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
    target = cache / f"fini_{step}_{min(lats)}_{min(lons)}_{len(lats)}.grib2"
    _http("https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl?" + urlencode(query), target)
    return target


def _campi_gfs(path, punti):
    c = {}
    quota = {k: np.full((len(LIVELLI_FINI), len(punti)), np.nan) for k in "tqruv"}
    in_quota = {(0, 0): "t", (1, 0): "q", (1, 1): "r", (2, 2): "u", (2, 3): "v"}
    al_suolo = {(0, 0): "t2", (0, 6): "d2", (2, 2): "u10", (2, 3): "v10", (3, 0): "sp",
                (6, 1): "tcc", (6, 3): "lcc", (6, 4): "mcc", (6, 5): "hcc"}
    for k, val in _leggi(path, punti):
        codice = (k["parameterCategory"], k["parameterNumber"])
        # precipitazione accumulata dall'inizio della corsa
        if codice == (1, 8) and k["typeOfLevel"] == "surface":
            if k["startStep"] == 0:
                c["tp"] = val
            continue
        if k["productDefinitionTemplateNumber"] != 0:
            continue  # salta le medie temporali
        if k["typeOfLevel"] == "isobaricInhPa":
            if codice in in_quota and k["level"] in LIVELLI_FINI:
                quota[in_quota[codice]][LIVELLI_FINI.index(k["level"])] = val
        elif codice in al_suolo and not (codice == (0, 0) and k["typeOfLevel"] == "surface"):
            c[al_suolo[codice]] = val
    return {**c, **quota}


def _url_icon(corsa, var, step=0, livello=None):
    quota = f"/lvt1/100/lv1/{livello * 100}" if livello else ""  # livello in Pa
    return (f"https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/{var}{quota}"
            f"/r/{corsa:%Y-%m-%dT%H}%3A00/s/PT{step:03d}H00M.grib2")


def _file_icon(corsa, step, cache, livelli=LIVELLI):
    chiavi = [(v, None) for v in ("T_2M", "TD_2M", "U_10M", "V_10M", "PS", "CLCT", "CLCL", "CLCM", "CLCH")]
    chiavi += [(v, p) for v in ("T", "RELHUM", "U", "V") for p in livelli]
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


def _campi_icon(file, indici, livelli):
    def val(var, livello=None):
        return _valori(file[var, livello][1])[indici]

    nomi = {"t2": "T_2M", "d2": "TD_2M", "u10": "U_10M", "v10": "V_10M", "sp": "PS",
            "tcc": "CLCT", "lcc": "CLCL", "mcc": "CLCM", "hcc": "CLCH"}
    c = {k: val(v) for k, v in nomi.items()}
    for k, v in (("t", "T"), ("r", "RELHUM"), ("u", "U"), ("v", "V")):
        c[k] = np.array([val(v, p) for p in livelli])
    # q sui livelli di pressione ricavata dall'umidità relativa
    tc = c["t"] - 273.15
    e = 6.112 * np.exp(17.67 * tc / (tc + 243.5)) * np.clip(c["r"], 0, 100) / 100
    c["q"] = 0.622 * e / (np.array(livelli, dtype=float)[:, None] - 0.378 * e)
    return c


def _livelli_icon(corsa, step, cache):
    """Ai livelli base aggiunge quelli che il DWD pubblica davvero."""
    livelli = []
    for p in LIVELLI_FINI:
        if p not in LIVELLI:
            try:
                for v in ("T", "RELHUM", "U", "V"):
                    _http(_url_icon(corsa, v, step, p), metodo="HEAD")
            except Exception:
                continue
        livelli.append(p)
    return livelli


def _pioggia_icon(corsa, step, cache, indici):
    """Precipitazione accumulata (mm); NaN se non disponibile."""
    target = cache / f"TOT_PREC_{step:03d}.grib2"
    try:
        _http(_url_icon(corsa, "TOT_PREC", step), target)
        return _valori(target)[indici]
    except Exception as e:
        print(f"icon-eu: precipitazione +{step}h non disponibile ({e})")
        return np.full(len(indici), np.nan)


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
    livelli = _livelli_icon(corsa, steps[-1], cache) if modello == "icon-eu" else None
    presenti = None
    tempi = []
    for step in steps:
        if modello == "gfs":
            campi = _campi_gfs(_file_gfs(corsa, step, lats, lons, cache), punti)
            if presenti is None:  # scarta i livelli assenti nel modello
                presenti = ~np.isnan(campi["t"]).all(axis=1)
                livelli = [p for p, ok in zip(LIVELLI_FINI, presenti) if ok]
            for k in "tqruv":
                campi[k] = campi[k][presenti]
            campi.setdefault("tp", np.full(len(punti), np.nan if step else 0.0))
            time.sleep(1)  # NOMADS limita le richieste troppo ravvicinate
        else:
            file = _file_icon(corsa, step, cache, livelli)
            with ThreadPoolExecutor(max_workers=max(1, workers * 2)) as pool:
                list(pool.map(lambda x: _http(*x), file.values()))
            campi = _campi_icon(file, indici, livelli)
            campi["tp"] = _pioggia_icon(corsa, step, cache, indici)
        tempi.append(_record(corsa, step, campi, len(lats), len(lons)))
        print(f"{modello}: step +{step}h completato")
    return {"corsa": f"{corsa:%d/%m/%Y %H}Z", "livelli": livelli, "tempi": tempi}


def scarica_modelli(nomi, lat, lon, raggio, ore, passo, workers):
    n = max(0, int(round(raggio / 0.25)))
    lats = np.round(lat * 4) / 4 + np.arange(n, -n - 1, -1) * 0.25
    lons = np.round(lon * 4) / 4 + np.arange(-n, n + 1) * 0.25
    modelli = {}
    for nome in nomi:
        try:
            if nome == "ecmwf":
                d = scarica(lat, lon, raggio, ore, passo, workers)
                d = {k: d[k] for k in ("corsa", "livelli", "tempi")}
            else:
                d = scarica_altro(nome, lats, lons, ore, passo, workers)
            modelli[nome.upper()] = d
        except Exception as e:
            print(f"{nome}: non disponibile ({e})")
    if not modelli:
        raise SystemExit("Nessun modello scaricato")
    return {"lats": lats.tolist(), "lons": lons.tolist(), "modelli": modelli}


WEB = Path(__file__).resolve().parent / "web"


def _pagina(dati):
    """Unisce modello HTML, stile, script e dati in un unico file."""
    leggi = lambda nome: (WEB / nome).read_text(encoding="utf-8")
    testo = leggi("pagina.html").replace("__CSS__\n", leggi("stile.css"))
    testo = testo.replace("__JS__\n", leggi("app.js"))
    return testo.replace("__DATA__", json.dumps(dati).replace("</", "<\\/"))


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
    out.write_text(_pagina(dati), encoding="utf-8")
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
