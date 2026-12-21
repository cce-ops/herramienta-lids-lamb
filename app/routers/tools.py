"""Herramienta de Diagnóstico de Ecodiseño (Rueda LIDS) — rutas demo y LTI.

Rutas /demo/* permiten probar sin LMS (sin auth, IA del servidor).
Rutas /tools/* son de producción y exigen sesión LTI de profesorado.
No hay BYOK: la IA se llama con credenciales configuradas en /admin.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from .. import settings_store
from .. import db
from ..tools import lids, lids_data as D

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

_SESSIONS: dict[str, dict] = {}


def _state(key: str) -> dict:
    if key not in _SESSIONS:
        _SESSIONS[key] = {"modo": "producto", "respuestas": {}, "nombre": "", "desc": "",
                          "scores": None, "resultado": None}
    return _SESSIONS[key]


def _datos_payload() -> dict:
    return {
        "modelos": D.MODELOS_GEMINI,
        "default": D.MODELOS_GEMINI[1],
        "ia_configurada": settings_store.is_ia_configured(),
    }


def _require_ia() -> JSONResponse | None:
    if not settings_store.is_ia_configured():
        return JSONResponse(
            {"error": "Servicio de IA no configurado. Contacte con el administrador (/admin)."},
            status_code=503,
        )
    return None


def _payload(state: dict) -> dict:
    """Datos estáticos que la UI necesita para pintar el cuestionario."""
    return {
        "dimensiones": D.DIMENSIONES,
        "preguntas": lids.preguntas(state["modo"]),
        "opciones": D.OPCIONES,
        "modelos": D.MODELOS_GEMINI,
        "sugerencias_locales": D.SUGERENCIAS_LOCALES,
    }


# ---------------------------------------------------------------------------
# Páginas
# ---------------------------------------------------------------------------

@router.get("/tools", response_class=HTMLResponse)
def tools_page(request: Request):
    from .. import sessions
    try:
        session = sessions.resolve_session(request)
    except HTTPException as e:
        from fastapi.responses import HTMLResponse
        return HTMLResponse("<h1>Sesión no válida</h1>", status_code=e.status_code)
    is_instructor = bool(session["is_instructor"])
    if not is_instructor and not db.is_tool_visible_for_students(
        "lids", "", session["consumer_guid"], session["resource_link_id"]
    ):
        from fastapi.responses import HTMLResponse
        return HTMLResponse("<h1>Oculto para el alumnado</h1><p>Esta herramienta está oculta por el profesorado.</p>", status_code=403)
    return templates.TemplateResponse(request, "lids.html", {
        "session_token": session["token"],
        "ia_configurada": settings_store.is_ia_configured(),
    })


@router.get("/demo/lids", response_class=HTMLResponse)
def demo_page(request: Request):
    if not db.is_tool_visible_for_students("lids", "", "", ""):
        from fastapi.responses import HTMLResponse
        return HTMLResponse("<h1>Oculto para el alumnado</h1><p>Esta herramienta está oculta por el profesorado.</p>", status_code=403)
    return templates.TemplateResponse(request, "lids.html", {
        "session_token": "demo",
        "ia_configurada": settings_store.is_ia_configured(),
    })


# ---------------------------------------------------------------------------
# APIs — demo y producción
# ---------------------------------------------------------------------------

@router.get("/demo/datos")
def demo_datos():
    st = _state("demo")
    return JSONResponse({"ok": True, "modo": st["modo"], "ia_configurada": settings_store.is_ia_configured(), **_payload(st)})


@router.get("/tools/datos")
def lti_datos(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    st = _state(sessions.resolve_session(request)["token"])
    return JSONResponse({"ok": True, "modo": st["modo"], "ia_configurada": settings_store.is_ia_configured(), **_payload(st)})


@router.post("/demo/modo")
async def demo_modo(request: Request):
    b = await request.json()
    st = _state("demo")
    st["modo"] = "servicio" if b.get("modo") == "servicio" else "producto"
    return JSONResponse({"ok": True, "modo": st["modo"], **_payload(st)})


@router.post("/tools/modo")
async def lti_modo(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return await demo_modo(request)


@router.post("/demo/iniciar")
async def demo_iniciar(request: Request):
    b = await request.json()
    st = _state("demo")
    st["modo"] = "servicio" if b.get("modo") == "servicio" else "producto"
    st["nombre"] = (b.get("nombre") or "").strip()
    st["desc"] = (b.get("desc") or "").strip()
    st["respuestas"] = {}
    st["scores"] = None
    st["resultado"] = None
    return JSONResponse({"ok": True, "preguntas": lids.preguntas(st["modo"])})


@router.post("/tools/iniciar")
async def lti_iniciar(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return await demo_iniciar(request)


@router.post("/demo/respuesta")
async def demo_respuesta(request: Request):
    b = await request.json()
    st = _state("demo")
    st["respuestas"][str(b.get("indice"))] = int(b.get("valor", 0))
    return JSONResponse({"ok": True})


@router.post("/tools/respuesta")
async def lti_respuesta(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return await demo_respuesta(request)


@router.post("/demo/finalizar")
async def demo_finalizar(request: Request):
    st = _state("demo")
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


@router.post("/tools/finalizar")
async def lti_finalizar(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return await demo_finalizar(request)


@router.post("/demo/sugerencias-ia")
async def demo_sugerencias_ia(request: Request):
    err = _require_ia()
    if err is not None:
        return err
    b = await request.json()
    st = _state("demo")
    scores = st.get("scores") or lids.calcular_scores(st["respuestas"], st["modo"])
    r = lids.generar_sugerencias_ia(
        scores, st["nombre"], st["desc"], st["modo"],
    )
    return JSONResponse(r)


@router.post("/tools/sugerencias-ia")
async def lti_sugerencias_ia(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return await demo_sugerencias_ia(request)


@router.get("/demo/exportar")
def demo_exportar(request: Request):
    import datetime as _dt
    st = _state("demo")
    data = {
        "fecha": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "producto": {"nombre": st["nombre"], "desc": st["desc"]},
        "modo": st["modo"], "respuestas": st["respuestas"],
        "scores": st.get("scores", {}), "dimensiones": D.DIMENSIONES,
        "preguntas": lids.preguntas(st["modo"]),
    }
    return JSONResponse(data,
                        headers={"Content-Disposition": 'attachment; filename="diagnostico-lids.json"'})


@router.get("/tools/exportar")
def lti_exportar(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    return demo_exportar(request)


@router.post("/demo/reset")
async def demo_reset():
    _SESSIONS["demo"] = {"modo": "producto", "respuestas": {}, "nombre": "", "desc": "",
                         "scores": None, "resultado": None}
    return JSONResponse({"ok": True})


@router.post("/tools/reset")
async def lti_reset(request: Request):
    from .. import sessions
    sessions.require_instructor(request)
    token = sessions.resolve_session(request)["token"]
    _SESSIONS[token] = {"modo": "producto", "respuestas": {}, "nombre": "", "desc": "",
                        "scores": None, "resultado": None}
    return JSONResponse({"ok": True})
