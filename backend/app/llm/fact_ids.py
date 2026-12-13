"""Ids de los hechos de cada empleo, para saber qué hecho usa cada viñeta sin adivinar por texto.

El prompt muestra cada hecho con su id («[deva_software.r1] Desarrollé el módulo…») y le pide al
modelo que termine cada viñeta con los ids que usó. El código quita los ids del texto y los usa
para no repetir un hecho: ni el modelo dos veces, ni el relleno con uno que el modelo ya contó.

Los ids salen del índice de cada hecho en el perfil compacto, así que el prompt y el armado del
CV coinciden mientras el perfil no cambie entre una llamada y otra.
"""

from __future__ import annotations

import re
from typing import Any

_ID_TAIL = re.compile(r"\s*\[\s*((?:[a-z0-9_]+\.)+[a-z0-9_]+(?:\s*[,;]\s*(?:[a-z0-9_]+\.)+[a-z0-9_]+)*)\s*\]\s*\.?\s*$")
_ANY_ID = re.compile(r"\s*\[\s*(?:[a-z0-9_]+\.)+[a-z0-9_]+(?:\s*[,;]\s*(?:[a-z0-9_]+\.)+[a-z0-9_]+)*\s*\]")


def job_slug(company: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(company or "").lower()).strip("_") or "job"


def split_fact_ids(text: str) -> tuple[str, set[str]]:
    """«Construí X. [uffpay.r2, uffpay.a0]» → («Construí X.», {«uffpay.r2», «uffpay.a0»}).

    Quita también cualquier id suelto en medio del texto, para que nunca llegue al CV.
    """
    raw = str(text or "")
    ids: set[str] = set()
    match = _ID_TAIL.search(raw)
    if match:
        ids = {part.strip() for part in re.split(r"[,;]", match.group(1)) if part.strip()}
        raw = raw[: match.start()]
    for inner in _ANY_ID.findall(raw):
        ids |= {part.strip(" []") for part in re.split(r"[,;]", inner) if part.strip(" []")}
    clean = _ANY_ID.sub("", raw).strip()
    if clean and match and not clean.endswith((".", "!", "?")):
        clean += "."
    return clean, ids


def _tag(fact_id: str, text: Any) -> str:
    return f"[{fact_id}] {str(text).strip()}"


def tag_job_facts(job: dict) -> dict:
    """Copia del empleo del prompt con un id delante de cada hecho."""
    slug = job_slug(job.get("company") or "")
    out = dict(job)
    out["responsibilities"] = [_tag(f"{slug}.r{i}", r) for i, r in enumerate(job.get("responsibilities") or [])]
    achievements = []
    for i, ach in enumerate(job.get("achievements") or []):
        if isinstance(ach, dict) and ach:
            achievements.append({"id": f"{slug}.a{i}", **ach})
    out["achievements"] = achievements
    scope = dict(job.get("scope") or {})
    if scope.get("highlights"):
        scope["highlights"] = [_tag(f"{slug}.s{i}", h) for i, h in enumerate(scope["highlights"])]
    out["scope"] = scope
    variants = {}
    for lane, variant in (job.get("lane_variants") or {}).items():
        if isinstance(variant, dict):
            variants[lane] = {
                **variant,
                "responsibilities": [
                    _tag(f"{slug}.{lane}.r{i}", r) for i, r in enumerate(variant.get("responsibilities") or [])
                ],
            }
    out["lane_variants"] = variants
    return out


def strip_ids_except_bullets(data: dict) -> dict:
    """Quita ids de todo texto del modelo salvo los bullets de experiencia (esos se leen aparte)."""

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return _ANY_ID.sub("", value).strip() if _ANY_ID.search(value) else value
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        return value

    out = {}
    for key, value in (data or {}).items():
        if key == "experience" and isinstance(value, list):
            out[key] = [
                {k: (v if k in ("bullets", "achievements", "responsibilities") else clean(v)) for k, v in job.items()}
                if isinstance(job, dict) else job
                for job in value
            ]
        else:
            out[key] = clean(value)
    return out
