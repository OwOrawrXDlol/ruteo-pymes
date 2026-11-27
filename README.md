# Rancho Ramada: pronóstico de demanda + ruteo de jaulas

App del proyecto "Modelo predictivo de demanda integrado con optimización de rutas (VRP) para el acopio de
ganado en PYMES" (ITP), aplicado a Rancho Ramada. Dos pestañas:

- **🐄 Rancho Ramada:** escenarios del año (actual, pronóstico, pronóstico + ruteo, información perfecta),
  rutas por carretera, calendario de jaulas, órdenes de compra, parámetros ajustables y descargas.
- **🚦 Tráfico en carretera:** si hay un accidente, bloqueo o inundación en el camino de una jaula, compara lo
  que pasa hoy (la jaula espera) contra lo que haría el sistema (se desvía por una alterna si conviene).

La versión anterior, de reparto urbano con el caso de estudio del artículo, sigue en `app_reparto.py`
(`.venv/bin/streamlit run app_reparto.py`); ya no se publica.

## Cómo arrancar

Requisitos: Python 3.11 o más reciente y [uv](https://docs.astral.sh/uv/) (o `python -m venv`).

```bash
# 1. Crear el entorno e instalar dependencias (solo la primera vez)
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
#   sin uv:  python -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. Correr las pruebas
.venv/bin/python -m pytest

# 3. Abrir la app (se abre en el navegador en http://localhost:8501)
.venv/bin/streamlit run app.py
```

## Tráfico en carretera (pestaña 🚦)

Funciona sin internet con **incidentes de ejemplo** (`data/ejemplo_ganadero/incidentes_carretera.csv`) o
puestos a mano sobre una ruta. Para usar **TomTom en vivo** (opcional):

1. Crea una cuenta gratuita en <https://developer.tomtom.com> y copia tu clave.
2. Copia `.env.example` como `.env` y pon la clave: `TOMTOM_API_KEY=...`. El archivo `.env` no se comparte.
3. Reinicia la app y elige "TomTom en vivo" en la pestaña 🚦 Tráfico en carretera.

El plan gratuito de TomTom da una cuota **mensual** por API (Routing 20,000; incidentes 2,500;
Matrix 2,500). La app guarda cada consulta 5 minutos en `.cache_tomtom/` y muestra cuánto llevas usado.

## Carpetas

| carpeta         | contenido                                                        |
|-----------------|------------------------------------------------------------------|
| `src/`          | código: carga, distancias, ruteo, escenarios                     |
| `data/`         | datos reales de la empresa (cuando lleguen)                      |
| `data/ejemplo_ganadero/` | órdenes, rutas por carretera y alternas de Rancho Ramada (ver su `LEEME.md`) |
| `data/ejemplo/` | datos **inventados** que usan las pruebas (ver `data/ejemplo/LEEME.md`) |
| `docs/`         | artículo de referencia, guía del proyecto y explicación          |
| `tests/`        | pruebas automáticas (pytest)                                     |
| `config.yaml`   | parámetros de costo y operación; cada uno dice si es real o supuesto |

## Compartir la app con otros (enlace temporal)

```bash
./compartir.sh
```
Arranca la app y crea un enlace público `https://....trycloudflare.com` con Cloudflare Tunnel
(requiere `cloudflared` en `~/.local/bin`). El enlace cambia cada vez y funciona mientras la
terminal siga abierta; Ctrl+C lo cierra. La app no tiene login: cualquiera con el enlace ve los
datos cargados, así que no lo compartas con datos de la empresa sin permiso.
