"""Tráfico en carretera para las jaulas de Rancho Ramada: dónde va cada jaula, qué incidentes tiene adelante
y qué haría el sistema.

Es la misma idea de la pestaña de tráfico de la app de reparto (detectar → replanear → aceptar solo si
conviene), pero para viajes largos por carretera:

1. Dónde va cada jaula a una hora dada (supuestos de horario, abajo): de ida, cargando o de regreso.
2. Detección: un incidente afecta a la jaula si está a menos de RADIO_KM de lo que le falta de su ruta.
3. Qué pasa hoy (despacho poco reactivo): la jaula sigue su ruta y espera a que se libere el paso.
4. Qué haría el sistema: revisa las rutas alternas por carretera (rutas_alternas.json, de OSRM) y toma la
   que menos tarda sin pasar por ningún incidente; si esperar sale mejor, espera. Solo cambia de ruta
   si ahorra tiempo.
5. Costo: horas de retraso × merma por hora de la jaula + km extra × costo por km.

Los incidentes pueden ser de ejemplo (incidentes_carretera.csv), puestos a mano sobre una ruta, o de
TomTom en vivo (Traffic Incident Details, pedidos por tramos de la ruta).
"""

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from src import ganadero as g
from src.traffic import TIPOS_TOMTOM, distancia_punto_segmento_m

# --- Supuestos de horario y de detección ---
HORA_SALIDA = 6          # supuesto: la jaula sale de la engorda a las 6:00 del día de carga del calendario
HORAS_CARGA = 2          # supuesto: carga al llegar al origen (2 h) y regresa de noche a la engorda;
                         # los otros dos días del viaje son de descarga, lavado y descanso
RADIO_KM = 3.0           # supuesto: un incidente a menos de 3 km de la ruta la afecta
HORAS_POR_TIPO = {"accidente": 3, "obra": 1.5, "bloqueo": 12, "inundación": 24, "derrumbe": 18, "cierre": 8,
                  "embotellamiento": 1, "otro": 2}   # supuesto: horas que detiene a una jaula
TIPOS = list(HORAS_POR_TIPO)


@dataclass
class IncidenteCarretera:
    nombre: str
    lat: float
    lon: float
    tipo: str = "accidente"
    horas: float = 3.0           # cuánto detiene a una jaula que pasa por ahí
    cerrado: bool = False        # cerrado: no se puede pasar hasta que se libere
    radio_km: float = RADIO_KM
    fuente: str = "ejemplo"      # "ejemplo", "a mano" o "tomtom"
    puntos: list = field(default_factory=list)   # TomTom: el tramo afectado

    def todos_los_puntos(self):
        return self.puntos or [(self.lat, self.lon)]


# --- Datos ---

def cargar_alternas(carpeta=g.CARPETA_DATOS):
    return json.loads((carpeta / "rutas_alternas.json").read_text())


def cargar_trazos(carpeta=g.CARPETA_DATOS):
    return json.loads((carpeta / "rutas.json").read_text())


def cargar_incidentes(ruta=None):
    tabla = pd.read_csv(ruta or g.CARPETA_DATOS / "incidentes_carretera.csv")
    return [IncidenteCarretera(nombre=f.nombre, lat=float(f.lat), lon=float(f.lon), tipo=f.tipo, horas=float(f.horas),
                               cerrado=str(f.cerrado).strip().lower() in {"sí", "si", "true", "1"})
            for f in tabla.itertuples()]


def rutas_de(origen, alternas):
    """Rutas engorda → origen: la principal primero y luego las alternas."""
    return alternas[f"{g.ENGORDA}|{origen}"]


def trazo_entre(a, b, trazos):
    if f"{a}|{b}" in trazos:
        return trazos[f"{a}|{b}"]
    return list(reversed(trazos.get(f"{b}|{a}", [])))


# --- Geometría sobre una ruta (lista de [lat, lon]) ---

def km_acumulados(puntos):
    p = np.radians(np.asarray(puntos, dtype=float))
    if len(p) < 2:
        return np.zeros(len(p))
    dlat, dlon = np.diff(p[:, 0]), np.diff(p[:, 1])
    a = np.sin(dlat / 2) ** 2 + np.cos(p[:-1, 0]) * np.cos(p[1:, 0]) * np.sin(dlon / 2) ** 2
    return np.concatenate([[0], np.cumsum(2 * 6371 * np.arcsin(np.sqrt(a)))])


def punto_en(puntos, fraccion):
    """El punto de la ruta a esa fracción de su largo (0 = inicio, 1 = fin)."""
    acum = km_acumulados(puntos)
    if acum[-1] == 0:
        return tuple(puntos[0])
    objetivo = min(max(fraccion, 0), 1) * acum[-1]
    k = int(np.searchsorted(acum, objetivo, side="right")) - 1
    k = min(max(k, 0), len(puntos) - 2)
    t = (objetivo - acum[k]) / max(acum[k + 1] - acum[k], 1e-9)
    return (puntos[k][0] + t * (puntos[k + 1][0] - puntos[k][0]), puntos[k][1] + t * (puntos[k + 1][1] - puntos[k][1]))


def resto(puntos, fraccion):
    """Lo que falta de la ruta desde esa fracción (empieza en el punto actual)."""
    acum = km_acumulados(puntos)
    objetivo = min(max(fraccion, 0), 1) * acum[-1]
    k = int(np.searchsorted(acum, objetivo, side="right"))
    return [list(punto_en(puntos, fraccion))] + [list(p) for p in puntos[k:]]


def distancia_km(incidente, puntos):
    """Distancia del incidente al tramo de ruta más cercano (km)."""
    if len(puntos) < 2:
        return math.inf
    p = np.asarray(puntos, dtype=float)
    return min(float(np.min(distancia_punto_segmento_m(lat, lon, p[:-1, 0], p[:-1, 1], p[1:, 0], p[1:, 1])))
               for lat, lon in incidente.todos_los_puntos()) / 1000


def incidentes_en(puntos, incidentes):
    return [i for i in incidentes if distancia_km(i, puntos) <= i.radio_km]


def fraccion_mas_cercana(puntos, punto):
    """En qué fracción de la ruta queda el punto de la ruta más cercano a `punto`, y a cuántos km está.

    Se mide contra los segmentos de la ruta (no contra sus vértices: en carretera recta pueden estar a
    decenas de km uno del otro).
    """
    p = np.asarray(puntos, dtype=float)
    if len(p) < 2:
        return 0.0, math.inf
    d = distancia_punto_segmento_m(punto[0], punto[1], p[:-1, 0], p[:-1, 1], p[1:, 0], p[1:, 1])
    k = int(np.argmin(d))
    # t: en qué parte del segmento k cae la perpendicular (plano local alrededor del punto)
    c = math.cos(math.radians(punto[0]))
    ax, ay = (p[k, 1] - punto[1]) * c, p[k, 0] - punto[0]
    bx, by = (p[k + 1, 1] - punto[1]) * c, p[k + 1, 0] - punto[0]
    largo2 = (bx - ax) ** 2 + (by - ay) ** 2
    t = min(max(-(ax * (bx - ax) + ay * (by - ay)) / largo2, 0.0), 1.0) if largo2 > 0 else 0.0
    acum = km_acumulados(puntos)
    total = acum[-1] or 1.0
    return (acum[k] + t * (acum[k + 1] - acum[k])) / total, float(d[k]) / 1000


# --- Dónde va cada jaula ---

def tramos_del_viaje(origenes, inicio, alternas, trazos, km):
    """Los tramos de un viaje con su hora de salida y llegada (supuestos de horario arriba).

    origenes: ["Balancán"] o ["Balancán", "Tenosique"] (dos puntos de carga). inicio: día de carga (el
    primero del viaje en el calendario). Devuelve dicts {"tipo", "desde", "hasta", "sale", "llega", "rutas"}.
    """
    sale = datetime.combine(inicio, datetime.min.time()) + timedelta(hours=HORA_SALIDA)
    tramos = []
    ida = rutas_de(origenes[0], alternas)
    llega = sale + timedelta(hours=ida[0]["horas"])
    tramos.append({"tipo": "ida", "desde": g.ENGORDA, "hasta": origenes[0], "sale": sale, "llega": llega,
                   "rutas": ida})
    tramos.append({"tipo": "carga", "desde": origenes[0], "hasta": origenes[0], "sale": llega,
                   "llega": llega + timedelta(hours=HORAS_CARGA), "rutas": []})
    actual = origenes[0]
    for siguiente in origenes[1:]:      # segundo punto de carga
        horas = km[(actual, siguiente)] / 60
        s = tramos[-1]["llega"]
        tramos.append({"tipo": "entre orígenes", "desde": actual, "hasta": siguiente, "sale": s,
                       "llega": s + timedelta(hours=horas),
                       "rutas": [{"via": "ruta principal", "km": km[(actual, siguiente)], "horas": horas,
                                  "puntos": trazo_entre(actual, siguiente, trazos)}]})
        s = tramos[-1]["llega"]
        tramos.append({"tipo": "carga", "desde": siguiente, "hasta": siguiente, "sale": s,
                       "llega": s + timedelta(hours=HORAS_CARGA / 2), "rutas": []})
        actual = siguiente
    vuelta = [{**r, "puntos": list(reversed(r["puntos"]))} for r in rutas_de(actual, alternas)]
    s = tramos[-1]["llega"]
    tramos.append({"tipo": "regreso", "desde": actual, "hasta": g.ENGORDA, "sale": s,
                   "llega": s + timedelta(hours=vuelta[0]["horas"]), "rutas": vuelta})
    return tramos


def estado(tramos, momento):
    """(índice del tramo en curso, fracción recorrida) a esa hora, o (None, None) si no va en camino."""
    for k, t in enumerate(tramos):
        if t["sale"] <= momento < t["llega"]:
            dura = (t["llega"] - t["sale"]).total_seconds()
            return k, (momento - t["sale"]).total_seconds() / dura if dura else 0.0
    return None, None


def posicion(tramos, k, fraccion):
    t = tramos[k]
    if not t["rutas"]:
        return None
    return punto_en(t["rutas"][0]["puntos"], fraccion)


def viajes_en_camino(res, momento, alternas, trazos, km):
    """Las jaulas que van en camino a esa hora en el escenario C (con el ruteo)."""
    viajes = res["C"]["viajes"].merge(res["C"]["resultado"][["oc_id", "origen", "cabezas"]], on="oc_id")
    salida = []
    for v in viajes.itertuples():
        if not (v.inicio <= momento.date() <= v.fin):
            continue
        origenes = str(v.origen).split(" + ")
        tramos = tramos_del_viaje(origenes, v.inicio, alternas, trazos, km)
        k, f = estado(tramos, momento)
        if k is None:
            continue
        salida.append({"recurso": v.recurso, "oc_id": v.oc_id, "origen": v.origen, "cabezas": int(v.cabezas),
                       "tramos": tramos, "tramo": k, "fraccion": f, "cargada": tramos[k]["tipo"] in
                       ("regreso", "entre orígenes") or (tramos[k]["tipo"] == "carga" and f > 0.5)})
    return salida


# --- Qué pasa hoy y qué haría el sistema ---

def costo_hora(cabezas, s):
    """Merma de una jaula por hora de espera (MXN)."""
    return cabezas * s["peso_kg"] * s["merma_dia"] * s["precio_kg"] / 24


def esperas(puntos, horas_ruta, sale, incidentes, ahora):
    """Horas que espera una jaula en los incidentes de esta ruta, y cuáles la detienen.

    Cada incidente empezó a la hora `ahora` y dura sus `horas`. La jaula llega al punto del incidente
    según la parte de la ruta que lleva recorrida; si para entonces ya se liberó, no espera. Las esperas
    se van sumando (una espera atrasa la llegada al siguiente incidente).
    """
    acum = km_acumulados(puntos)
    total = acum[-1] if len(acum) and acum[-1] else 1.0
    en_ruta = []
    for inc in incidentes_en(puntos, incidentes):
        fr, _ = fraccion_mas_cercana(puntos, (inc.lat, inc.lon))
        en_ruta.append((fr, inc))
    espera, detienen = 0.0, []
    for fr, inc in sorted(en_ruta, key=lambda x: x[0]):
        llega = sale + timedelta(hours=fr * horas_ruta + espera)
        libre = ahora + timedelta(hours=inc.horas)
        if llega < libre:
            espera += (libre - llega).total_seconds() / 3600
            detienen.append(inc)
    return espera, detienen


def _candidatas(viaje, con_alternas):
    """Para cada tramo pendiente con ruta: [(ruta, fracción desde donde se toma), ...]. La principal primero."""
    tramos, k = viaje["tramos"], viaje["tramo"]
    salida = []
    for j in range(k, len(tramos)):
        t = tramos[j]
        if not t["rutas"]:
            salida.append(None)
            continue
        f = viaje["fraccion"] if j == k else 0.0
        principal = t["rutas"][0]
        aqui = punto_en(principal["puntos"], f)
        lista = [(principal, f)]
        if con_alternas:
            for r in t["rutas"][1:]:
                fr, lejos = fraccion_mas_cercana(r["puntos"], aqui)
                if lejos <= RADIO_KM:         # todavía se puede tomar (no ha pasado donde se separa)
                    lista.append((r, fr))
        salida.append(lista)
    return salida


def _recorrer(viaje, eleccion, candidatas, incidentes, ahora, s):
    """Lo que le falta al viaje desde `ahora` con una ruta elegida para cada tramo (eleccion: índices)."""
    tramos, k = viaje["tramos"], viaje["tramo"]
    por_hora = costo_hora(viaje["cabezas"], s)
    reloj = ahora
    salida = {"horas": 0.0, "km": 0.0, "acciones": [], "rutas": [], "detienen": []}
    elegidas = iter(eleccion)
    for n, j in enumerate(range(k, len(tramos))):
        t = tramos[j]
        f = viaje["fraccion"] if j == k else 0.0
        if candidatas[n] is None:              # carga: solo pasa el tiempo
            reloj += (t["llega"] - t["sale"]) * (1 - f)
            continue
        principal = t["rutas"][0]
        horas_base, km_base = principal["horas"] * (1 - f), principal["km"] * (1 - f)
        r, fr = candidatas[n][next(elegidas)]
        puntos = resto(r["puntos"], fr)
        horas, km = r["horas"] * (1 - fr), r["km"] * (1 - fr)
        espera, detienen = esperas(puntos, horas, reloj, incidentes, ahora)
        extra_h, extra_km = max(horas - horas_base, 0.0) + espera, max(km - km_base, 0.0)
        reloj += timedelta(hours=horas + espera)
        salida["horas"] += extra_h
        salida["km"] += extra_km
        salida["detienen"] += detienen
        salida["rutas"].append({"tramo": t["tipo"], "via": r["via"], "puntos": puntos, "espera": espera,
                                "extra_h": extra_h, "extra_km": extra_km})
        if r["via"] != "ruta principal":
            salida["acciones"].append(f"{t['tipo']}: se desvía {r['via']} (+{extra_km:.0f} km"
                                      + (f", espera {espera:.1f} h" if espera > 0.05 else "") + ")")
        elif espera > 0.05:
            salida["acciones"].append(f"{t['tipo']}: sigue por la ruta principal y espera {espera:.1f} h")
    salida["costo"] = salida["horas"] * por_hora + salida["km"] * s["costo_km"]
    salida["llega"] = reloj
    return salida


def evaluar(viaje, incidentes, s, ahora):
    """Hoy (sigue su ruta y espera) contra el sistema: prueba todas las combinaciones de rutas en los tramos
    que faltan (a lo más unas 50) y se queda con la más barata (horas × merma por hora + km extra × costo
    por km). Seguir la ruta principal es una de las combinaciones, así que el sistema nunca queda peor."""
    import itertools
    sin = _candidatas(viaje, con_alternas=False)
    hoy = _recorrer(viaje, [0] * sum(c is not None for c in sin), sin, incidentes, ahora, s)
    con = _candidatas(viaje, con_alternas=True)
    sistema = hoy
    if incidentes:
        for eleccion in itertools.product(*[range(len(c)) for c in con if c is not None]):
            prueba = _recorrer(viaje, eleccion, con, incidentes, ahora, s)
            if prueba["costo"] < sistema["costo"] - 1:
                sistema = prueba
    detienen = {i.nombre: i for i in hoy["detienen"] + sistema["detienen"]}
    return {"afectada": hoy["horas"] > 0.01 or sistema["horas"] > 0.01, "incidentes": list(detienen.values()),
            "hoy": hoy, "sistema": sistema}


# --- TomTom en vivo ---

TAM_CELDA = 0.8     # grados: una celda de 0.8° × 0.8° mide unos 7,000 km² (TomTom acepta hasta 10,000 km²)


def celdas(rutas, tam=TAM_CELDA):
    """Recuadros (min_lon, min_lat, max_lon, max_lat) de una cuadrícula fija que cubren todas las rutas.
    Al ser fija, las rutas que comparten carretera usan las mismas celdas (menos consultas)."""
    vistas = set()
    for puntos in rutas:
        for a, b in zip(puntos, puntos[1:] or puntos):
            pasos = max(1, int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / (tam / 4)))
            for n in range(pasos + 1):      # puntos intermedios para no saltarse celdas en tramos largos
                lat, lon = a[0] + (b[0] - a[0]) * n / pasos, a[1] + (b[1] - a[1]) * n / pasos
                vistas.add((math.floor(lon / tam), math.floor(lat / tam)))
    return [(x * tam, y * tam, (x + 1) * tam, (y + 1) * tam) for x, y in sorted(vistas)]


CAMPOS_TOMTOM = ("{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,"
                 "events{description,code},startTime,endTime,from,to,length,delay,roadNumbers}}}")


def _consultar_incidentes(cliente, caja):
    """Incident Details con el número de carretera (roadNumbers), que src/tomtom.py no pide. Usa la misma
    caché y el mismo contador del cliente. Un cliente de prueba sin _consultar usa su método incidentes()."""
    if not hasattr(cliente, "_consultar"):
        return cliente.incidentes(*caja)
    return cliente._consultar("incidentes", "/traffic/services/5/incidentDetails", {
        "bbox": ",".join(f"{x:.6f}" for x in caja), "fields": CAMPOS_TOMTOM, "language": "es-ES",
        "timeValidityFilter": "present"})


def incidentes_tomtom(cliente, puntos_de_rutas, ahora=None):
    """Incidentes de TomTom a lo largo de las rutas dadas (una consulta por celda, con caché).

    Solo cuentan los de carreteras federales (número "MEX-..."): TomTom también reporta cierres de calles
    dentro de las ciudades por donde pasa la ruta, que no detienen a una jaula que va por la carretera.
    """
    ahora = ahora or datetime.now()
    vistos, salida = set(), []
    cajas = celdas(puntos_de_rutas)
    for c in cajas:
        for item in _consultar_incidentes(cliente, c).get("incidents") or []:
            props = item.get("properties") or {}
            geo = item.get("geometry") or {}
            coords = geo.get("coordinates") or []
            if geo.get("type") == "Point":
                coords = [coords]
            pts = [(float(x[1]), float(x[0])) for x in coords if len(x) >= 2]
            carreteras = [str(n) for n in props.get("roadNumbers") or [] if str(n).upper().startswith("MEX")]
            if not pts or props.get("id") in vistos or not carreteras:
                continue
            vistos.add(props.get("id"))
            categoria = int(props.get("iconCategory") or 0)
            cerrado = categoria == 8
            horas = (props.get("delay") or 0) / 3600
            if cerrado:
                fin = props.get("endTime")
                try:
                    horas = (datetime.fromisoformat(fin.replace("Z", "+00:00")).replace(tzinfo=None) - ahora
                             ).total_seconds() / 3600 if fin else HORAS_POR_TIPO["cierre"]
                except ValueError:
                    horas = HORAS_POR_TIPO["cierre"]
                horas = min(max(horas, 1), 48)
            if horas < 0.25 and not cerrado:      # retrasos de menos de 15 min no cuentan para un viaje largo
                continue
            eventos = "; ".join(e.get("description", "") for e in props.get("events") or [] if e.get("description"))
            centro = pts[len(pts) // 2]
            salida.append(IncidenteCarretera(
                nombre=f"{eventos or TIPOS_TOMTOM.get(categoria, 'incidente')} ({', '.join(carreteras)})",
                lat=centro[0], lon=centro[1],
                tipo=TIPOS_TOMTOM.get(categoria, "otro"), horas=round(horas, 2), cerrado=cerrado, fuente="tomtom",
                radio_km=1.0, puntos=pts[:: max(1, len(pts) // 20)]))
    return salida, len(cajas)
