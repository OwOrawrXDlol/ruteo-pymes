"""Rutas alternas por carretera y puntos de ejemplo para incidentes (se corre una vez; necesita internet).

El servidor público de OSRM no da rutas alternas en trayectos tan largos, así que se piden rutas que
pasan por un punto intermedio de otro corredor (carretera costera por San Andrés Tuxtla, Tuxtepec,
Huimanguillo, Jonuta, Teapa o Coatzacoalcos). Se guardan las distintas a la principal que no tardan más
de 40 % que ella.

Escribe en esta carpeta:
  rutas_alternas.json         {"Engorda (Cardel, Ver.)|Balancán": [{"via", "km", "horas", "puntos"}, ...]}
                              (la primera de cada lista es la ruta principal)
  incidentes_carretera.csv    puntos sobre la ruta principal para los incidentes de ejemplo, con el nombre
                              del municipio según OpenStreetMap (Nominatim)

Uso:  .venv/bin/python data/ejemplo_ganadero/obtener_alternas.py
"""

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CARPETA = Path(__file__).resolve().parent
AGENTE = {"User-Agent": "ruteo-pymes-itp/1.0 (proyecto escolar)"}
VIAS = {"San Andrés Tuxtla": (18.4487, -95.2131), "Tuxtepec": (18.0880, -96.1230),
        "Huimanguillo": (17.8333, -93.3892), "Jonuta": (18.0897, -92.1386), "Teapa": (17.5486, -92.9527),
        "Coatzacoalcos": (18.1345, -94.4590)}
MAX_EXTRA = 1.40      # una alterna puede tardar a lo más 40 % más que la principal
# Incidentes de ejemplo: (tipo, horas de retraso, cerrado, punto aproximado). Se mueven al punto más cercano
# de la ruta principal a Balancán (la que comparten casi todos los orígenes) y se nombran con Nominatim.
INCIDENTES = [
    ("accidente", 3, "no", (18.42, -95.94)),
    ("bloqueo", 12, "sí", (18.02, -94.38)),
    ("inundación", 24, "sí", (17.68, -92.48)),
    ("obra", 1.5, "no", (18.87, -96.35)),
]


def pedir(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENTE), timeout=30) as r:
        return json.loads(r.read())


def ruta(puntos):
    coords = ";".join(f"{lon},{lat}" for lat, lon in puntos)
    r = pedir(f"https://router.project-osrm.org/route/v1/driving/{coords}?overview=simplified&geometries=geojson")
    time.sleep(1.1)
    x = r["routes"][0]
    return {"km": round(x["distance"] / 1000, 1), "horas": round(x["duration"] / 3600, 2),
            "puntos": [[round(lat, 5), round(lon, 5)] for lon, lat in x["geometry"]["coordinates"]]}


def municipio(lat, lon):
    r = pedir("https://nominatim.openstreetmap.org/reverse?" +
              urllib.parse.urlencode({"lat": lat, "lon": lon, "format": "json", "zoom": 10}))
    time.sleep(1.1)
    a = r.get("address", {})
    lugar = a.get("city") or a.get("town") or a.get("municipality") or a.get("county") or a.get("village") or ""
    estado = {"Veracruz de Ignacio de la Llave": "Ver.", "Veracruz": "Ver.", "Tabasco": "Tab.",
              "Chiapas": "Chis."}.get(a.get("state", ""), a.get("state", ""))
    return f"{lugar}, {estado}".strip(", ")


if __name__ == "__main__":
    lugares = pd.read_csv(CARPETA / "lugares.csv").set_index("nombre")
    engorda = lugares.index[0]
    e = lugares.loc[engorda]
    alternas = {}
    for origen in lugares.index[1:]:
        p = lugares.loc[origen]
        principal = {"via": "ruta principal", **ruta([(e.lat, e.lon), (p.lat, p.lon)])}
        lista = [principal]
        if principal["km"] > 150:      # Medellín está a 49 km: no tiene caso buscar alternas
            for via, punto in VIAS.items():
                r = {"via": f"por {via}", **ruta([(e.lat, e.lon), punto, (p.lat, p.lon)])}
                parecida = any(abs(r["km"] - x["km"]) < 8 for x in lista)
                if r["horas"] <= principal["horas"] * MAX_EXTRA and not parecida:
                    lista.append(r)
        alternas[f"{engorda}|{origen}"] = lista
        print(origen, [(x["via"], x["km"], x["horas"]) for x in lista])
    (CARPETA / "rutas_alternas.json").write_text(json.dumps(alternas))

    base = alternas[f"{engorda}|Balancán"][0]["puntos"]
    filas = []
    for tipo, horas, cerrado, (lat, lon) in INCIDENTES:
        cerca = min(base, key=lambda q: (q[0] - lat) ** 2 + (q[1] - lon) ** 2)
        lugar = municipio(*cerca)
        filas.append({"nombre": f"{tipo.capitalize()} en la carretera, {lugar}", "lat": cerca[0], "lon": cerca[1],
                      "tipo": tipo, "horas": horas, "cerrado": cerrado})
    pd.DataFrame(filas).to_csv(CARPETA / "incidentes_carretera.csv", index=False)
    print(pd.DataFrame(filas))
