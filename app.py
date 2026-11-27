"""Rancho Ramada: pronóstico de demanda + ruteo de jaulas (Streamlit).

Dos pestañas:
  🐄 Rancho Ramada         resultados del año: escenarios, rutas, calendario, órdenes y parámetros
  🚦 Tráfico en carretera  qué haría el sistema si hay un incidente en el camino de una jaula

La versión anterior (reparto urbano, caso de estudio del artículo) quedó en app_reparto.py.

Arrancar con:  .venv/bin/streamlit run app.py
"""

import streamlit as st

import vista_ganadero
import vista_ganadero_trafico

PESTANAS = ["🐄 Rancho Ramada", "🚦 Tráfico en carretera"]

st.set_page_config(page_title="Rancho Ramada · Pronóstico + VRP", page_icon="🐄", layout="wide")
vista_ganadero.barra_lateral()

# Las dos pestañas se dibujan siempre: así las barras de parámetros y el archivo de órdenes subido no se
# pierden al cambiar de pestaña (las dos usan los mismos parámetros; lo pesado se recuerda en caché)
pestana_rancho, pestana_trafico = st.tabs(PESTANAS)
with pestana_rancho:
    vista_ganadero.pagina()
with pestana_trafico:
    vista_ganadero_trafico.pagina()
