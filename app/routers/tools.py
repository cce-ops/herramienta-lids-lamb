"""Herramienta de Diagnóstico de Ecodiseño (Rueda LIDS) — rutas demo y LTI."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from .. import sessions
from ..tools import lids, lids_data as D

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

_SESSIONS: dict[str, dict] = {}


def _key(request: Request, demo: bool) -> str:
    return "demo" if demo else sessions.resolve_session(request)["token"]


def _state(request: Request, demo: bool) -> dict:
    k = _key(request, demo)
    if k not in _SESSIONS:
        _SESSIONS[k] = {"modo": "producto", "respuestas": {}, "nombre": "", "desc": "",
                        "scores": None, "resultado": None}
    return _SESSIONS[k]


def _ctx(request: Request, demo: bool) -> dict:
    return {"session_token": "demo" if demo else sessions.resolve_session(request)["token"]}


def _payload(state: dict) -> dict:
    """Datos estáticos que la UI necesita para pintar el cuestionario."""
    return {
        "dimensiones": D.DIMENSIONES,
        "preguntas": lids.preguntas(state["modo"]),
        "opciones": D.OPCIONES,
        "modelos": D.MODELOS_GEMINI,
        "sugerencias_locales": D.SUGERENCIAS_LOCALES,
    }


@router.get("/tools", response_class=HTMLResponse)
def tools_page(request: Request):
    return templates.TemplateResponse(request, "lids.html", _ctx(request, False))


@router.get("/demo/lids", response_class=HTMLResponse)
def demo_page(request: Request):
    return templates.TemplateResponse(request, "lids.html", _ctx(request, True))


@router.get("/demo/datos")
def demo_datos(request: Request):
    st = _state(request, True)
    return JSONResponse({"ok": True, "modo": st["modo"], **_payload(st)})


@router.post("/demo/modo")
async def demo_modo(request: Request):
    b = await request.json()
    st = _state(request, True)
    st["modo"] = "servicio" if b.get("modo") == "servicio" else "producto"
    return JSONResponse({"ok": True, "modo": st["modo"], **_payload(st)})


@router.post("/demo/iniciar")
async def demo_iniciar(request: Request):
    b = await request.json()
    st = _state(request, True)
    st["modo"] = "servicio" if b.get("modo") == "servicio" else "producto"
    st["nombre"] = (b.get("nombre") or "").strip()
    st["desc"] = (b.get("desc") or "").strip()
    st["respuestas"] = {}
    st["scores"] = None
    st["resultado"] = None
    return JSONResponse({"ok": True, "preguntas": lids.preguntas(st["modo"])})


@router.post("/demo/respuesta")
async def demo_respuesta(request: Request):
    b = await request.json()
    st = _state(request, True)
    st["respuestas"][str(b.get("indice"))] = int(b.get("valor", 0))
    return JSONResponse({"ok": True})


@router.post("/demo/finalizar")
async def demo_finalizar(request: Request):
    st = _state(request, True)
    scores = lids.calcular_scores(st["respuestas"], st["modo"])
    st["scores"] = scores
    resumen = lids.resumen(scores, st["nombre"], st["modo"])
    sug = lids.sugerencias_locales(scores)
    st["resultado"] = {"scores": scores, "resumen": resumen, "sugerencias": sug}
    return JSONResponse({
        "ok": True, "scores": scores, "resumen": resumen,
        "sugerencias": sug,
        "mapa": lids.mapa_preguntas_por_dim(st["modo"]),
        "dimensiones": D.DIMENSIONES,
        "respuestas": st["respuestas"],
        "preguntas": lids.preguntas(st["modo"]),
    })


@router.post("/demo/sugerencias-ia")
async def demo_sugerencias_ia(request: Request):
    b = await request.json()
    st = _state(request, True)
    scores = st.get("scores") or lids.calcular_scores(st["respuestas"], st["modo"])
    r = lids.generar_sugerencias_ia(
        scores, st["nombre"], st["desc"], st["modo"],
        b.get("api_key", ""), b.get("modelo", D.MODELOS_GEMINI[1]),
    )
    return JSONResponse(r)


@router.post("/demo/probar-ia")
async def demo_probar_ia(request: Request):
    """Prueba la clave con reintentos de 2 s y pasando al siguiente modelo si falla."""
    import time
    b = await request.json()
    key = b.get("api_key", "")
    modelo = b.get("modelo") or D.MODELOS_GEMINI[0]
    if not key:
        return JSONResponse({"ok": False, "error": "Pega una clave primero."})

    cadena = [modelo] + [m for m in D.MODELOS_GEMINI if m != modelo]
    intentos = []
    for m in cadena:
        for att in range(1, 3):
            try:
                lids._llamar_modelo(m, "Responde solo: OK", key)
                return JSONResponse({"ok": True, "modelo": m, "intentos": intentos})
            except Exception as e:
                code = getattr(e, "code", None)
                msg = f"{m} (intento {att}): " + (f"HTTP {code}" if code else str(e))
                intentos.append(msg)
                if code in (401, 403):
                    return JSONResponse({"ok": False, "error": f"Clave rechazada (HTTP {code}).", "intentos": intentos})
                if att < 2:
                    time.sleep(2)  # reintento a los 2 segundos
                else:
                    break  # siguiente modelo
    return JSONResponse({"ok": False, "error": "Fallaron todos los modelos.", "intentos": intentos})


@router.get("/demo/exportar")
def demo_exportar(request: Request):
    import datetime as _dt
    st = _state(request, True)
    data = {
        "fecha": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "producto": {"nombre": st["nombre"], "desc": st["desc"]},
        "modo": st["modo"], "respuestas": st["respuestas"],
        "scores": st.get("scores", {}), "dimensiones": D.DIMENSIONES,
        "preguntas": lids.preguntas(st["modo"]),
    }
    return JSONResponse(data,
                        headers={"Content-Disposition": 'attachment; filename="diagnostico-lids.json"'})
