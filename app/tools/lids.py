"""Lógica de la Rueda LIDS: puntuaciones, prioridades, sugerencias e IA."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from . import lids_data as D

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/"


def preguntas(modo: str) -> list[dict[str, Any]]:
    return D.PREGUNTAS_SERV if modo == "servicio" else D.PREGUNTAS_PROD


def calcular_scores(respuestas: dict[str, int], modo: str) -> dict[str, float]:
    """Media de las 2 preguntas de cada dimensión (1-5)."""
    ps = preguntas(modo)
    scores = {}
    for dim in D.DIMENSIONES:
        idxs = [i for i, p in enumerate(ps) if p["dim"] == dim["id"]]
        vals = [int(respuestas.get(str(i), 0) or 0) for i in idxs]
        scores[dim["id"]] = sum(vals) / len(vals) if vals else 0.0
    return scores


def mapa_preguntas_por_dim(modo: str) -> dict[str, list[int]]:
    m: dict[str, list[int]] = {}
    for i, p in enumerate(preguntas(modo)):
        m.setdefault(p["dim"], []).append(i)
    return m


def resumen(scores: dict[str, float], nombre: str = "", modo: str = "producto") -> dict[str, Any]:
    media = sum(scores.values()) / len(D.DIMENSIONES)
    peor = sorted(D.DIMENSIONES, key=lambda d: scores.get(d["id"], 0))[0]
    return {
        "media": round(media, 2),
        "peor_id": peor["id"], "peor_nombre": peor["nombre"],
        "peor_nota": round(scores.get(peor["id"], 0), 2),
        "nombre": nombre, "modo": modo,
    }


def sugerencias_locales(scores: dict[str, float]) -> list[dict[str, Any]]:
    """Top 2 dimensiones con peor puntuación y sus 3 consejos."""
    orden = sorted(D.DIMENSIONES, key=lambda d: scores.get(d["id"], 0))
    out = []
    for d in orden[:2]:
        out.append({
            "id": d["id"], "nombre": d["nombre"],
            "nota": round(scores.get(d["id"], 0), 2),
            "consejos": D.SUGERENCIAS_LOCALES.get(d["id"], []),
        })
    return out


def construir_prompt(scores: dict[str, float], nombre: str, desc: str, modo: str) -> str:
    lineas = "\n".join(f"- {d['nombre']}: {scores.get(d['id'], 0):.1f}/5" for d in D.DIMENSIONES)
    if nombre or desc:
        ctx = f"Producto/servicio diseñado: \"{nombre or 'sin nombre'}\"\n" + (f"Descripción: {desc}\n" if desc else "")
    else:
        ctx = "Producto/servicio diseñado: no especificado (consejos genéricos).\n"
    return (
        "Eres experto en ecodiseño que explica claro a estudiantes de diseño.\n" + ctx +
        "Puntuaciones LIDS:\n" + lineas +
        "\nFORMATO OBLIGATORIO:\n"
        "## [Nombre dimensión] (nota/5)\n"
        "• Acción concreta específica para ESTO (cada tecnicismo aclarado entre paréntesis con palabras simples)\n"
        "• Otra acción (igual, con aclaración)\n"
        "• Tercera acción (igual)\n"
        "Repite para las 2 puntuaciones más bajas.\n"
        "REGLAS: solo bullet points •, nunca párrafos largos ni lista numerada densa. Cada bullet 1-2 líneas máx. "
        "Cada término técnico lleva explicación corta entre paréntesis. Prohibido **negrita markdown**. "
        "Todo en español, ni una palabra en inglés. Frases completas. Cubre las 2 dimensiones (6 bullets en total). Máximo 180 palabras."
    )


def respuesta_valida(t: str) -> bool:
    if not t or len(t.strip()) < 300:
        return False
    bullets = len(re.findall(r"^[•\-\*]", t, re.M)) + len(re.findall(r"^\d+[.)]\s+\S", t, re.M))
    return bullets >= 3


def render_ia(texto: str) -> str:
    """Convierte el texto markdown-like de la IA a HTML (sin dependencias)."""
    h = texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    h = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", h)
    html, en_lista = "", False
    for ln in h.splitlines():
        t = ln.strip()
        if not t:
            if en_lista:
                html += "</ul>"
                en_lista = False
            continue
        head = re.match(r"^#{1,3}\s*(.+)", t)
        if head:
            if en_lista:
                html += "</ul>"
                en_lista = False
            html += "<h4>" + head.group(1) + "</h4>"
            continue
        item = re.match(r"^(?:[•\-\*]|\d+[.)])\s*(.+)", t)
        if item:
            if not en_lista:
                html += "<ul>"
                en_lista = True
            html += "<li>" + item.group(1) + "</li>"
            continue
        if en_lista:
            html += "</ul>"
            en_lista = False
        html += "<p>" + t + "</p>"
    if en_lista:
        html += "</ul>"
    return html


def _llamar_modelo(model: str, prompt: str, key: str) -> str:
    url = f"{GEMINI_URL}{model}:generateContent?key={key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 1000},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detalle = ""
        try:
            detalle = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            pass
        err = RuntimeError(f"HTTP {e.code}: {detalle}")
        setattr(err, "code", e.code)
        setattr(err, "retryable", e.code == 429 or 500 <= e.code <= 599)
        raise err
    except Exception as e:
        err = RuntimeError(f"Timeout 60s sin respuesta: {e}")
        setattr(err, "retryable", True)
        raise err
    t = ""
    try:
        t = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        pass
    if not t:
        err = RuntimeError("Respuesta vacía del modelo")
        setattr(err, "retryable", True)
        raise err
    return t


def modelos_disponibles(key: str) -> list[str] | None:
    """Consulta /models; devuelve None si falla."""
    try:
        req = urllib.request.Request(f"{GEMINI_URL}models?pageSize=100&key={key}")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name", "")).replace("models/", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return None


def generar_sugerencias_ia(scores: dict[str, float], nombre: str, desc: str,
                           modo: str, key: str, modelo: str,
                           on_progress=None) -> dict[str, Any]:
    """Cadena de modelos con 2 intentos, validación de respuesta y reintento con espera."""
    prompt = construir_prompt(scores, nombre, desc, modo)
    base = [modelo] + [m for m in D.MODELOS_GEMINI if m != modelo]
    disp = modelos_disponibles(key)
    intentos = []
    if disp is not None:
        base = [m for m in base if m in disp]
        if not base:
            return {"ok": False, "error": "Ningún modelo de la lista existe en tu cuenta.", "disponibles": disp[:12]}
    for i, m in enumerate(base):
        for att in range(1, 3):
            if on_progress:
                on_progress(f"Probando {m} ({i+1}/{len(base)}, intento {att}/2)…")
            try:
                t = _llamar_modelo(m, prompt, key)
                if not respuesta_valida(t):
                    intentos.append(f"{m}: respuesta pobre ({len(t.strip())} caracteres)")
                    break
                return {"ok": True, "html": render_ia(t), "modelo": m, "intento": att,
                        "reintentos": intentos}
            except Exception as e:
                code = getattr(e, "code", None)
                if code in (401, 403):
                    return {"ok": False, "error": f"Clave rechazada (HTTP {code}). Revisa tu clave."}
                retryable = getattr(e, "retryable", True)
                if retryable and att == 1:
                    espera = min(max(4, 2), 30) if code == 429 else 3
                    intentos.append(f"{m}: fallo {'HTTP '+str(code) if code else str(e)} → reintento en {espera}s")
                    if on_progress:
                        on_progress(f"{m} falló. Reintento en {espera}s…")
                    time.sleep(espera)
                else:
                    intentos.append(f"{m}: {'HTTP '+str(code)+' ' if code else ''}{e}")
                    break
    return {"ok": False, "error": f"Fallaron los {len(base)} modelos.", "intentos": intentos}
