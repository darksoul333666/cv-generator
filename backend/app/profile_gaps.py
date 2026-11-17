"""«Sí lo sé»: tecnologías que una vacante pide y tu perfil no muestra, pero que sí sabes.

``gaps`` las lista a partir de una evaluación guardada; ``add_skills`` las agrega al perfil maestro
y ``rescore`` vuelve a puntuar la vacante con el perfil nuevo, sin llamar al LLM (reusa la extracción).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import evaluation_store
from .models import MasterSkills
from .vacancy_evaluator import canon_tech, explain, score_extraction

CATEGORIES = list(MasterSkills.model_fields.keys())

_HINTS: list[tuple[str, str]] = [
    (r"firebase|crashlytics|remote config|flutter|dart|bloc|provider|setstate|swift|kotlin|android|ios|"
     r"xcode|gradle|google play|app store|play console|expo|react native|ionic|capacitor|widget", "mobile"),
    (r"test|prueba|mock|golden|jest|cypress|playwright|vitest|selenium|qa\b|tdd|bdd", "testing"),
    (r"aws|azure|gcp|google cloud|cloud|lambda|s3\b|vercel|netlify|heroku", "cloud"),
    (r"docker|kubernetes|k8s|ci/cd|jenkins|gitlab|github|bitbucket|terraform|linux|nginx|git\b|sentry|datadog|"
     r"observabilidad|observability|monitoreo|monitoring|grafana|prometheus|jira|confluence", "devops"),
    (r"sql|postgres|mysql|mongo|redis|dynamo|database|base de datos|elastic|supabase|stored procedure|"
     r"procedimientos almacenados|oracle|pinecone|vector", "databases"),
    (r"node|nest|express|django|flask|fastapi|graphql|rest|api|microservic|kafka|rabbit|jwt|oauth", "backend"),
    (r"openai|llm|gpt|ia\b|ai\b|langchain|machine learning|copilot|cursor|claude", "ai"),
    (r"stripe|paypal|pago|payment|conekta|mercado pago", "payments"),
    (r"owasp|seguridad|security|xss|csrf|cifrado", "security"),
    (r"arquitectura|architecture|micro.?frontend|clean|solid|ddd|design pattern|patrones|sap\b|erp|salesforce",
     "architecture"),
    (r"typescript|javascript|python|java\b|php|go\b|golang|rust|c#|ruby", "languages"),
    (r"comunicaci|liderazgo|trabajo en equipo|scrum|agile|mentor", "softSkills"),
]


def guess_category(name: str) -> str:
    low = (name or "").lower()
    for pattern, cat in _HINTS:
        if re.search(pattern, low):
            return cat
    return "frontend"


def _name(d: dict[str, Any]) -> str:
    return str(d.get("best") or (d.get("any_of") or [""])[0] or "").strip()


def gaps(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Lo que la vacante pide y tu perfil no acredita por completo: requeridas, parciales y deseables."""
    comps = result.get("components") or {}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key, base_kind in (("T", "required"), ("N", "nice")):
        detail = (comps.get(key) or {}).get("detail")
        if not isinstance(detail, list):
            continue
        for d in detail:
            if not isinstance(d, dict) or float(d.get("credit", 1)) >= 1:
                continue
            name = _name(d)
            c = canon_tech(name)
            if not name or c in seen:
                continue
            seen.add(c)
            kind = "partial" if base_kind == "required" and float(d.get("credit", 0)) > 0 else base_kind
            out.append({"name": name, "options": list(d.get("any_of") or [name]), "kind": kind,
                        "via": d.get("via") or "", "category": guess_category(name)})
    return out


def add_skills(raw: dict[str, Any], items: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[str]]:
    """Agrega cada tecnología a su categoría de ``skills``. Devuelve (agregadas, las que ya estaban)."""
    skills = raw.setdefault("skills", {})
    have = {canon_tech(v) for vals in skills.values() if isinstance(vals, list) for v in vals if isinstance(v, str)}
    added: list[dict[str, str]] = []
    already: list[str] = []
    for it in items:
        name = " ".join(str(it.get("name") or "").split())[:60]
        if not name:
            continue
        c = canon_tech(name)
        if c in have:
            already.append(name)
            continue
        cat = it.get("category") if it.get("category") in CATEGORIES else guess_category(name)
        skills.setdefault(cat, []).append(name)
        have.add(c)
        added.append({"name": name, "category": cat})
    return added, already


def rescore(ev: dict[str, Any], master: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Vuelve a puntuar una evaluación guardada con el perfil actual y guarda el resultado nuevo."""
    raw = ev.get("raw_extraction")
    text = ev.get("vacancy_text") or ""
    if not raw or not text:
        return None
    result = score_extraction(raw, text, master, llm_meta=ev.get("llm"),
                              extractor_version=ev.get("extractor_version"))
    result["rescored_from"] = ev.get("id")
    result["rescore_reason"] = "perfil actualizado"
    return evaluation_store.save_evaluation(
        result, source=ev.get("source") or "rescore", vacancy_url=ev.get("vacancy_url"),
        company_name=ev.get("company_name"), history_id=ev.get("history_id"), vacancy_excerpt=text)


def summary(ev: dict[str, Any]) -> dict[str, Any]:
    return {"evaluation_id": ev.get("id"), "decision": ev.get("decision"), "fit_score": ev.get("fit_score"),
            "why": explain(ev), "gaps": gaps(ev)}
