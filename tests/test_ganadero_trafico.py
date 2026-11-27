"""Pruebas del tráfico en carretera de Rancho Ramada (src/ganadero_trafico.py y su pestaña).

Casos chicos sobre una "carretera" recta inventada (sobre el ecuador, 1 grado ≈ 111 km), para revisar a mano.
"""

from datetime import date, datetime, timedelta

import pytest

from conftest import RAIZ
from src import ganadero as g
from src import ganadero_trafico as gt

AHORA = datetime(2026, 3, 2, 8, 0)
# Ruta principal: de (0, 0) a (0, 1), unos 111 km en 10 h (lenta, para que las cuentas sean fáciles)
PRINCIPAL = {"via": "ruta principal", "km": 111.0, "horas": 10.0, "puntos": [[0, 0], [0, 0.5], [0, 1]]}
# Alterna: se separa al inicio, sube a 0.2° de latitud (~22 km) y baja al destino; 2 h más y 20 km más
ALTERNA = {"via": "por el norte", "km": 131.0, "horas": 12.0, "puntos": [[0, 0], [0.2, 0.5], [0, 1]]}
S = {**g.BASE, "merma_dia": 0.024, "peso_kg": 250, "precio_kg": 50, "costo_km": 30}   # 80 cab: $1,000 por hora


def viaje(fraccion=0.0, rutas=(PRINCIPAL, ALTERNA)):
    """Un viaje de un solo tramo (la ida) que salió a las 8:00, con 80 cabezas."""
    tramo = {"tipo": "ida", "desde": "A", "hasta": "B", "sale": AHORA, "llega": AHORA + timedelta(hours=10),
             "rutas": list(rutas)}
    return {"recurso": "Propia 1", "oc_id": "OC-1", "origen": "B", "cabezas": 80, "tramos": [tramo], "tramo": 0,
            "fraccion": fraccion}


def incidente(lon=0.5, horas=8.0):
    return gt.IncidenteCarretera(nombre="Bloqueo", lat=0.0, lon=lon, tipo="bloqueo", horas=horas, cerrado=True)


def test_costo_por_hora_a_mano():
    assert gt.costo_hora(80, S) == pytest.approx(80 * 250 * 0.024 * 50 / 24)   # $1,000


def test_puntos_y_fracciones_sobre_la_ruta():
    assert gt.punto_en(PRINCIPAL["puntos"], 0.5) == pytest.approx((0, 0.5))
    assert gt.resto(PRINCIPAL["puntos"], 0.25)[0] == pytest.approx([0, 0.25])
    fraccion, lejos = gt.fraccion_mas_cercana(PRINCIPAL["puntos"], (0.01, 0.25))
    assert fraccion == pytest.approx(0.25, abs=0.01) and lejos == pytest.approx(1.11, abs=0.05)
    # Con vértices muy separados se mide contra el segmento, no contra el vértice más cercano
    recta = [[0, 0], [0, 1]]
    assert gt.fraccion_mas_cercana(recta, (0, 0.5))[1] < 0.01


def test_espera_a_mano():
    # Bloqueo de 8 h a la mitad de una ruta de 10 h: la jaula llega a las 5 h y espera 3 h
    espera, detienen = gt.esperas(PRINCIPAL["puntos"], 10, AHORA, [incidente(horas=8)], AHORA)
    assert espera == pytest.approx(3.0, abs=0.05) and len(detienen) == 1
    # Si dura 4 h, ya se liberó cuando llega: no espera
    assert gt.esperas(PRINCIPAL["puntos"], 10, AHORA, [incidente(horas=4)], AHORA)[0] == 0
    # Un incidente a 20 km de la ruta no le afecta (el radio es de 3 km)
    lejos = gt.IncidenteCarretera(nombre="Lejos", lat=0.18, lon=0.5, horas=8)
    assert gt.esperas(PRINCIPAL["puntos"], 10, AHORA, [lejos], AHORA)[0] == 0


def test_el_sistema_se_desvia_cuando_conviene():
    # Hoy: espera 3 h ($3,000). Alterna: 2 h más ($2,000) + 20 km ($600) = $2,600 → se desvía
    e = gt.evaluar(viaje(), [incidente(horas=8)], S, AHORA)
    assert e["afectada"]
    assert e["hoy"]["costo"] == pytest.approx(3_000, rel=0.02)
    assert e["sistema"]["costo"] == pytest.approx(2_600, rel=0.02)
    assert e["sistema"]["rutas"][0]["via"] == "por el norte"
    assert "se desvía por el norte" in e["sistema"]["acciones"][0]


def test_el_sistema_espera_si_desviarse_sale_mas_caro():
    # Bloqueo de 6 h: hoy espera 1 h ($1,000); la alterna costaría $2,600 → se queda en la ruta
    e = gt.evaluar(viaje(), [incidente(horas=6)], S, AHORA)
    assert e["sistema"]["costo"] == pytest.approx(e["hoy"]["costo"])
    assert e["sistema"]["rutas"][0]["via"] == "ruta principal"


def test_no_se_desvia_si_ya_paso_donde_se_separa_la_alterna():
    # A 40 % del camino (~44 km) la jaula ya está a más de 3 km de la alterna: no la puede tomar
    e = gt.evaluar(viaje(fraccion=0.4), [incidente(horas=8)], S, AHORA)
    assert e["sistema"]["rutas"][0]["via"] == "ruta principal"


def test_sin_incidentes_no_cambia_nada():
    e = gt.evaluar(viaje(), [], S, AHORA)
    assert not e["afectada"] and e["hoy"]["costo"] == e["sistema"]["costo"] == 0


def test_jaulas_en_camino_con_el_horario():
    # Un viaje a Medellín (49 km, 0.6 h) cargando el 2 de marzo: a las 6:20 va de ida, a las 7:00 está
    # cargando y a las 10:00 ya regresó
    import pandas as pd
    res = {"C": {"viajes": pd.DataFrame([{"oc_id": "OC-1", "recurso": "Propia 1", "inicio": date(2026, 3, 2),
                                          "fin": date(2026, 3, 4), "retraso": 0}]),
                 "resultado": pd.DataFrame([{"oc_id": "OC-1", "origen": "Medellín", "cabezas": 80}])}}
    alternas, trazos, km = gt.cargar_alternas(), gt.cargar_trazos(), g.cargar_km()
    def tramo(h, m=0):
        v = gt.viajes_en_camino(res, datetime(2026, 3, 2, h, m), alternas, trazos, km)
        return v[0]["tramos"][v[0]["tramo"]]["tipo"] if v else None
    assert tramo(6, 20) == "ida"
    assert tramo(7, 0) == "carga"
    assert tramo(10) is None


def test_datos_de_rutas_alternas():
    alternas = gt.cargar_alternas()
    for origen in g.FLETE:
        rutas = gt.rutas_de(origen, alternas)
        assert rutas[0]["via"] == "ruta principal"
        assert all(r["horas"] <= rutas[0]["horas"] * 1.4 for r in rutas)
    incidentes = gt.cargar_incidentes()
    assert {i.tipo for i in incidentes} >= {"accidente", "bloqueo", "inundación"}


def test_celdas_para_tomtom():
    # Cada celda mide menos de 10,000 km² (límite de TomTom) y una ruta corta cabe en una o dos
    celdas = gt.celdas([[[19.3, -96.3], [19.1, -96.2]]])
    assert 1 <= len(celdas) <= 2
    c = celdas[0]
    assert (c[2] - c[0]) * 111 * (c[3] - c[1]) * 111 < 10_000


def test_incidentes_de_tomtom_sin_internet():
    class Falso:
        def incidentes(self, *recuadro):
            return {"incidents": [
                {"geometry": {"type": "LineString", "coordinates": [[-94.4, 18.0], [-94.3, 18.0]]},
                 "properties": {"id": "x1", "iconCategory": 8, "endTime": "2026-03-02T14:00:00Z",
                                "events": [{"description": "Carretera cerrada"}], "roadNumbers": ["MEX-180"]}},
                {"geometry": {"type": "Point", "coordinates": [-94.0, 18.1]},       # 1 min: no cuenta
                 "properties": {"id": "x2", "iconCategory": 1, "delay": 60, "roadNumbers": ["MEX-180"]}},
                {"geometry": {"type": "Point", "coordinates": [-94.35, 18.0]},      # calle de la ciudad
                 "properties": {"id": "x3", "iconCategory": 8, "events": [{"description": "Cerrado"}]}}]}
    incidentes, consultas = gt.incidentes_tomtom(Falso(), [[[18.0, -94.4], [18.0, -94.3]]], ahora=AHORA)
    assert consultas >= 1
    assert len(incidentes) == 1
    i = incidentes[0]
    assert i.cerrado and i.horas == pytest.approx(6.0) and i.nombre == "Carretera cerrada (MEX-180)"


def test_pestana_de_trafico():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=300)
    app.run()
    assert not app.exception
    t = app.tabs[1]
    metricas = {m.label: m for m in t.metric}
    assert set(metricas) == {"Jaulas en camino", "Afectadas por un incidente", "Horas de retraso", "Costo del retraso"}
    assert int(metricas["Jaulas en camino"].value) > 0
    # Poner un incidente a mano agrega uno a la lista
    t.button(key="gt_agregar").click().run()
    assert any("a mano" in c.value for c in app.tabs[1].caption)
    # De regreso (20:00) con el bloqueo y la inundación, el sistema ahorra horas
    app.tabs[1].slider(key="gt_hora").set_value(20).run()
    horas = next(m for m in app.tabs[1].metric if m.label == "Horas de retraso")
    assert horas.delta.startswith("-")
