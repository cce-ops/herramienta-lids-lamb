# Herramienta de Diagnóstico de Ecodiseño — Rueda LIDS (LAMB)

Migración de `cce-ops/herramienta-lids` (HTML/JS estático) a la plantilla
`lamb-tool-template`: **Python 3.12 + FastAPI + Jinja2 + SQLite + LTI 1.1**.

## Funciones (todas las del original)

- Cuestionario guiado de **16 preguntas en 8 estrategias LIDS**, con **modo Producto y modo Servicio** (32 preguntas en total).
- Gráfico **radar** dibujado en canvas nativo (anillos 1-5, ejes, polígono y puntos por color).
- Contexto del producto/servicio (nombre y descripción) que usa la IA para consejos específicos.
- **Sugerencias locales offline** automáticas para las 2 dimensiones peor puntuadas.
- **Sugerencias con IA** (Gemini) en bullet points con tecnicismos aclarados entre paréntesis.
- **Validación de respuesta** (mínimo 300 chars y 3 bullets) y cadena de 9 modelos con 2 intentos, reintento con espera en 429/5xx y consulta de modelos disponibles en la cuenta.
- Ayudas contextuales (tooltips `?`) en preguntas y secciones.
- **Exportación del diagnóstico a JSON** e **impresión/PDF**.
- Persistencia local de clave, modelo, modo y contexto.

## Estructura

| Módulo | Contenido |
|--------|-----------|
| `app/tools/lids_data.py` | 8 dimensiones, 32 preguntas, términos, sugerencias locales y modelos |
| `app/tools/lids.py` | Puntuaciones, prioridades, prompt, render IA, validación y fallback |
| `app/routers/tools.py` | Rutas `/demo/*` y `/tools/*` |

## Puesta en marcha

```bash
cp .env.example .env   # ADMIN_USERNAME, ADMIN_PASSWORD, PUBLIC_BASE_URL
set -a; . .env; set +a
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Prueba sin LMS: `http://localhost:8080/demo/lids` (el botón "Probar sin clave (demo)" usa las sugerencias locales; la IA es opcional).

## Licencia

GPL-3.0 (plantilla LAMB).
