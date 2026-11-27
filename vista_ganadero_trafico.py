"""Pestaña 🚦 Tráfico en carretera: qué haría el sistema si hay un incidente en el camino de una jaula.

Usa las jaulas del escenario C de la pestaña 🐄 Rancho Ramada (con sus mismos parámetros) y
src/ganadero_trafico.py para detectar a qué jaulas les afecta un incidente y compararlo con hoy:
  - hoy (despacho poco reactivo): la jaula sigue su ruta y espera a que se libere el paso;
  - el sistema: revisa las rutas alternas por carretera y toma la combinación más barata.
"""

from datetime import datetime, time
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import interfaz
import vista_ganadero as vg
from src import ganadero as g
from src import ganadero_trafico as gt
from src.tomtom import ClienteTomTom, ErrorTomTom, leer_clave

RAIZ = Path(__file__).parent
CLAVE_MANO = "gt_a_mano"       # incidentes puestos a mano: lista de dicts en session_state
CLAVE_TOMTOM = "gt_tomtom"     # incidentes de TomTom de la última consulta
FUENTES = {"ejemplo": "Incidentes de ejemplo y puestos a mano", "tomtom": "TomTom en vivo"}
COLOR_INCIDENTE = {"accidente": "red", "bloqueo": "darkred", "inundación": "blue", "derrumbe": "orange",
                   "obra": "orange", "cierre": "darkred", "embotellamiento": "orange", "otro": "red"}


@st.cache_data(show_spinner=False)
def _rutas():
    return gt.cargar_alternas(), gt.cargar_trazos(), g.cargar_km()


@st.cache_data(show_spinner=False)
def _ejemplos():
    return gt.cargar_incidentes()


def elegir_momento(res, periodo):
    """Día y hora. Por omisión, el día con más jaulas saliendo a la vez, a las 8:00."""
    inicio, semanas = periodo
    fin = inicio + pd.Timedelta(weeks=semanas).to_pytimedelta() - pd.Timedelta(days=1).to_pytimedelta()
    viajes = res["C"]["viajes"]
    concurrido = viajes["inicio"].value_counts().index[0] if len(viajes) else inicio
    c = st.columns([2, 3])
    dia = c[0].date_input("Día", value=concurrido, min_value=inicio, max_value=fin, format="DD/MM/YYYY",
                          key="gt_dia", help="Por omisión, el día con más jaulas saliendo a la vez.")
    hora = c[1].slider("Hora", 0, 23, 8, format="%d:00", key="gt_hora",
                       help="Cada jaula sale de la engorda a las 6:00 del día de carga, carga al llegar (2 h) y "
                            "regresa de noche.")
    return datetime.combine(dia, time(hora))


def incidentes_de_ejemplo():
    ejemplos = _ejemplos()
    nombres = [i.nombre for i in ejemplos]
    elegidos = st.multiselect("Incidentes de ejemplo", nombres, default=[n for n in nombres if "Bloqueo" in n
                                                                        or "Inundación" in n], key="gt_ejemplos")
    salida = [i for i in ejemplos if i.nombre in elegidos]
    alternas, _, _ = _rutas()
    with st.expander("Poner un incidente a mano"):
        c = st.columns([3, 2, 2, 1.4, 1.4])
        origen = c[0].selectbox("Sobre la ruta de la engorda a", list(g.FLETE), key="gt_mano_origen")
        principal = gt.rutas_de(origen, alternas)[0]
        km = c[1].slider("Kilómetro", 0, int(principal["km"]), int(principal["km"] // 2), key="gt_mano_km")
        tipo = c[2].selectbox("Tipo", gt.TIPOS, key="gt_mano_tipo")
        horas = c[3].number_input("Horas", 0.5, 72.0, float(gt.HORAS_POR_TIPO[tipo]), 0.5, key=f"gt_mano_horas_{tipo}")
        cerrado = c[4].checkbox("Cerrado", value=tipo in ("bloqueo", "inundación", "derrumbe", "cierre"),
                                key=f"gt_mano_cerrado_{tipo}")
        b = st.columns(2)
        if b[0].button("Agregar incidente", key="gt_agregar"):
            lat, lon = gt.punto_en(principal["puntos"], km / principal["km"])
            st.session_state.setdefault(CLAVE_MANO, []).append(
                {"nombre": f"{tipo.capitalize()} a mano, km {km} de la ruta a {origen}", "lat": lat, "lon": lon,
                 "tipo": tipo, "horas": horas, "cerrado": cerrado})
        if b[1].button("Quitar los puestos a mano", key="gt_quitar"):
            st.session_state[CLAVE_MANO] = []
        puestos = st.session_state.get(CLAVE_MANO, [])
        if puestos:
            st.caption("Puestos a mano: " + " · ".join(p["nombre"] for p in puestos))
    salida += [gt.IncidenteCarretera(**p, fuente="a mano") for p in st.session_state.get(CLAVE_MANO, [])]
    return salida


def incidentes_tomtom(viajes_en_camino):
    """Consulta TomTom (incidentes a lo largo de las rutas de las jaulas en camino) al presionar el botón."""
    clave = leer_clave(RAIZ / ".env")
    if st.button("Consultar TomTom ahora", type="primary", key="gt_consultar"):
        rutas = [r["puntos"] for v in viajes_en_camino for t in v["tramos"][v["tramo"]:] for r in t["rutas"]]
        cliente = ClienteTomTom(clave, RAIZ / ".cache_tomtom")
        try:
            with st.spinner("Consultando TomTom..."):
                incidentes, consultas = gt.incidentes_tomtom(cliente, rutas)
            st.session_state[CLAVE_TOMTOM] = {"incidentes": incidentes, "consultas": consultas,
                                              "hora": datetime.now(), "uso": cliente.uso()}
        except ErrorTomTom as e:
            st.error(str(e))
    datos = st.session_state.get(CLAVE_TOMTOM)
    if not datos:
        st.caption("Presiona el botón para traer los incidentes de este momento en las carreteras de las jaulas.")
        return []
    uso = datos["uso"]["incidentes"]
    st.caption(f"Consulta de las {datos['hora']:%H:%M}: {len(datos['incidentes'])} incidentes en {datos['consultas']} "
               f"zonas de la ruta · TomTom este mes: {uso['mes']} de 2,500 consultas gratuitas (se reusa 5 min).")
    return datos["incidentes"]


def mapa(viajes, evaluaciones, incidentes):
    alternas, trazos, _ = _rutas()
    lugares = pd.read_csv(g.CARPETA_DATOS / "lugares.csv")
    m = folium.Map(location=(18.4, -94.2), zoom_start=7, tiles="OpenStreetMap")
    for f in lugares.itertuples():
        if f.nombre == g.ENGORDA:
            folium.Marker((f.lat, f.lon), tooltip=g.ENGORDA, icon=folium.Icon(color="black", icon="home")).add_to(m)
        else:
            folium.CircleMarker((f.lat, f.lon), radius=6, color=vg.COLOR["A"], fill=True, fill_opacity=0.9,
                                tooltip=f.nombre).add_to(m)
    for v, e in zip(viajes, evaluaciones):
        t = v["tramos"][v["tramo"]]
        if t["rutas"]:
            folium.PolyLine(gt.resto(t["rutas"][0]["puntos"], v["fraccion"]), color="#777", weight=3, opacity=0.7,
                            dash_array="6 6", tooltip=f"{v['recurso']}: ruta que le falta ({t['tipo']})").add_to(m)
        for r in e["sistema"]["rutas"]:
            if r["via"] != "ruta principal":
                folium.PolyLine(r["puntos"], color=vg.COLOR["C"], weight=5, opacity=0.9,
                                tooltip=f"{v['recurso']}: el sistema se desvía {r['via']} ({r['tramo']})").add_to(m)
        aqui = gt.posicion(v["tramos"], v["tramo"], v["fraccion"]) or (
            (lugares.set_index("nombre").loc[t["desde"], "lat"], lugares.set_index("nombre").loc[t["desde"], "lon"]))
        folium.Marker(aqui, tooltip=f"{v['recurso']} · {v['oc_id']} ({v['origen']}, {v['cabezas']} cabezas) · {t['tipo']}",
                      icon=folium.Icon(color="red" if e["afectada"] else "green", icon="truck", prefix="fa")).add_to(m)
    for i in incidentes:
        color = COLOR_INCIDENTE.get(i.tipo, "red")
        folium.Circle((i.lat, i.lon), radius=i.radio_km * 1000, color=color, fill=True, fill_opacity=0.25).add_to(m)
        folium.Marker((i.lat, i.lon), tooltip=f"{i.nombre} · {i.horas:g} h" + (" · cerrado" if i.cerrado else ""),
                      icon=folium.Icon(color=color, icon="exclamation-triangle", prefix="fa")).add_to(m)
    st_folium(m, height=520, use_container_width=True, returned_objects=[], key="gt_mapa")
    st.caption("Camión verde: no le afecta ningún incidente · rojo: le afecta. Gris punteado: lo que le falta del tramo "
               "en curso. Verde: la alterna que toma el sistema. Rutas por carretera: OpenStreetMap / OSRM.")


def cifras(viajes, evaluaciones):
    hoy_h = sum(e["hoy"]["horas"] for e in evaluaciones)
    sis_h = sum(e["sistema"]["horas"] for e in evaluaciones)
    hoy_c = sum(e["hoy"]["costo"] for e in evaluaciones)
    sis_c = sum(e["sistema"]["costo"] for e in evaluaciones)
    c = st.columns(4)
    c[0].metric("Jaulas en camino", len(viajes))
    c[1].metric("Afectadas por un incidente", sum(e["afectada"] for e in evaluaciones))
    c[2].metric("Horas de retraso", f"{hoy_h:.1f} → {sis_h:.1f}", f"{sis_h - hoy_h:+.1f} h", delta_color="inverse",
                help="Horas de espera y de desvío, sumando todas las jaulas.")
    c[3].metric("Costo del retraso", f"{interfaz.dinero(hoy_c)} → {interfaz.dinero(sis_c)}",
                vg.dinero_con_signo(sis_c - hoy_c), delta_color="inverse",
                help="Merma por hora de espera de cada jaula + km extra del desvío × costo por km.")
    st.caption("Izquierda: hoy (la jaula sigue su ruta y espera a que se libere el paso) · derecha: con el sistema "
               "(se desvía por una alterna o espera, lo que cueste menos).")


def tabla(viajes, evaluaciones):
    filas = []
    for v, e in zip(viajes, evaluaciones):
        t = v["tramos"][v["tramo"]]
        filas.append({
            "Jaula": v["recurso"], "OC": v["oc_id"], "Origen": v["origen"], "Cabezas": v["cabezas"],
            "Va": f"{t['tipo']} ({v['fraccion']:.0%})" if t["rutas"] else t["tipo"],
            "Incidentes": " · ".join(i.nombre for i in e["incidentes"]) or "—",
            "Hoy": " · ".join(e["hoy"]["acciones"]) or "sin cambios",
            "Hoy: horas": round(e["hoy"]["horas"], 1), "Hoy: costo": round(e["hoy"]["costo"]),
            "Sistema": " · ".join(e["sistema"]["acciones"]) or "sin cambios",
            "Sistema: horas": round(e["sistema"]["horas"], 1), "Sistema: costo": round(e["sistema"]["costo"]),
            "Ahorro": round(e["hoy"]["costo"] - e["sistema"]["costo"]),
        })
    st.dataframe(pd.DataFrame(filas), hide_index=True, column_config={
        c: st.column_config.NumberColumn(format="$%d") for c in ("Hoy: costo", "Sistema: costo", "Ahorro")})


def como_decide(s):
    por_hora = gt.costo_hora(80, s)
    horas = " · ".join(f"{k} {v:g} h" for k, v in gt.HORAS_POR_TIPO.items())
    st.markdown(
        "1. **Dónde va cada jaula:** sale de la engorda a las 6:00 del día de carga, carga al llegar (2 h) y "
        "regresa de noche; los otros dos días del viaje son de descarga y descanso.\n"
        f"2. **Detección:** un incidente afecta a una jaula si está a menos de **{gt.RADIO_KM:g} km** de lo que le "
        "falta de su ruta y sigue activo cuando la jaula llega a ese punto.\n"
        "3. **Hoy:** la jaula sigue por su ruta y espera a que se libere el paso.\n"
        "4. **El sistema:** revisa las rutas alternas por carretera que todavía puede tomar desde donde va y prueba "
        "todas las combinaciones de rutas en los tramos que le faltan (ida y regreso). Se queda con la más barata; "
        "seguir igual es una de las opciones, así que nunca queda peor que hoy.\n"
        f"5. **Costo:** horas de retraso × merma por hora de la jaula (con los parámetros de la otra pestaña, "
        f"{interfaz.dinero(por_hora)} por hora para 80 cabezas) + km extra × costo por km "
        f"({interfaz.dinero(s['costo_km'])}).".replace("$", r"\$"))
    st.caption(f"Supuestos: horas que detiene cada tipo de incidente ({horas}). Rutas alternas: OSRM con puntos "
               "intermedios (carretera costera por San Andrés Tuxtla, Tuxtepec, Huimanguillo, Jonuta, Teapa, "
               "Coatzacoalcos). Incidentes de ejemplo ubicados sobre la ruta principal y nombrados con OpenStreetMap.")


def pagina():
    st.markdown("### 🚦 Tráfico en carretera")
    st.caption("Si hay un accidente, un bloqueo o una inundación en el camino de una jaula, ¿qué conviene hacer? "
               "Compara lo que pasa hoy (la jaula espera) contra lo que haría el sistema (se desvía si conviene).")
    s, res, _, periodo, _, _, _ = vg.datos_en_uso()
    alternas, trazos, km = _rutas()
    momento = elegir_momento(res, periodo)
    viajes = gt.viajes_en_camino(res, momento, alternas, trazos, km)

    hay_clave = bool(leer_clave(RAIZ / ".env"))
    fuente = st.radio("Incidentes", list(FUENTES) if hay_clave else ["ejemplo"], format_func=FUENTES.get,
                      horizontal=True, key="gt_fuente")
    if not hay_clave:
        st.caption("TomTom en vivo está deshabilitado: falta `TOMTOM_API_KEY` en `.env`.")
    incidentes = incidentes_de_ejemplo() if fuente == "ejemplo" else incidentes_tomtom(viajes)

    if not viajes:
        st.info(f"Ninguna jaula va en camino el {momento:%d/%m/%Y} a las {momento:%H}:00. Prueba otra hora u otro día.")
        return
    evaluaciones = [gt.evaluar(v, incidentes, s, momento) for v in viajes]
    cifras(viajes, evaluaciones)
    mapa(viajes, evaluaciones, incidentes)
    st.markdown("#### Jaulas en camino")
    tabla(viajes, evaluaciones)
    with st.expander("¿Cómo decide el sistema?"):
        como_decide(s)
