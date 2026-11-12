"""Registro de evaluaciones de vacantes (modo sombra) y decisiones manuales.

Archivo JSONL de solo-anexar en ``backend/.cache/vacancy_evaluations.jsonl``. Cada línea es un
evento:

* ``{"type": "evaluation", ...}``: resultado completo del evaluador (decisión, puntaje,
  componentes, filtros, citas verificadas y rechazadas, ``scoring_version``).
* ``{"type": "override", "evaluation_id", "content_hash", "decision": "force_generate", ...}``:
  decisión manual de generar aunque el evaluador no la admita.
* ``{"type": "user_label", "content_hash", "label": "no", "via": "extension", ...}``: tu propia
  decisión sobre la vacante (p. ej. el botón «No me interesa»), para medir al evaluador.

No se reescribe ni se borra ninguna línea: así se pueden comparar versiones de scoring sobre
la misma vacante. Todavía no hay SQLite (paso 3 del plan).
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Iterator, Optional

_LOCK = RLock()
_DEFAULT_FILE = Path(__file__).resolve().parent.parent / ".cache" / "vacancy_evaluations.jsonl"


def store_path() -> Path:
    custom = os.environ.get("CV_EVALUATIONS_FILE", "").strip()
    return Path(custom) if custom else _DEFAULT_FILE


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append(event: dict[str, Any]) -> dict[str, Any]:
    path = store_path()
    line = json.dumps(event, ensure_ascii=False)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    return event


def _events() -> Iterator[dict[str, Any]]:
    path = store_path()
    if not path.exists():
        return
    with _LOCK:
        lines = path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue  # una línea corrupta no invalida las demás


def save_evaluation(result: dict[str, Any], *, source: str, vacancy_url: Optional[str] = None,
                    company_name: Optional[str] = None, history_id: Optional[str] = None,
                    vacancy_excerpt: str = "") -> dict[str, Any]:
    event = {
        "type": "evaluation",
        "id": uuid.uuid4().hex[:16],
        "created_at": _now(),
        "source": source,
        "vacancy_url": vacancy_url,
        "company_name": company_name,
        "history_id": history_id,
        "vacancy_excerpt": vacancy_excerpt[:400],
        # Texto completo: permite re-puntuar con otra SCORING_VERSION sin volver a llamar al LLM.
        "vacancy_text": vacancy_excerpt,
        "shadow": True,
        **result,
    }
    return _append(event)


def find_cached(content_hash: str, scoring_version: str) -> Optional[dict[str, Any]]:
    """Última evaluación de la misma vacante con la misma versión, si no fue un error."""
    found = None
    for ev in _events():
        if (ev.get("type") == "evaluation" and ev.get("content_hash") == content_hash
                and ev.get("scoring_version") == scoring_version and ev.get("decision") != "ERROR"):
            found = ev
    return found


def find_extraction(content_hash: str, extractor_version: str) -> Optional[dict[str, Any]]:
    """Última extracción cruda del LLM para esta vacante con la misma versión de prompt."""
    found = None
    for ev in _events():
        if (ev.get("type") == "evaluation" and ev.get("content_hash") == content_hash
                and ev.get("extractor_version") == extractor_version and ev.get("raw_extraction")
                and ev.get("decision") != "ERROR"):
            found = ev
    return found


def get_evaluation(evaluation_id: str) -> Optional[dict[str, Any]]:
    for ev in _events():
        if ev.get("type") == "evaluation" and ev.get("id") == evaluation_id:
            return ev
    return None


def list_evaluations(limit: int = 50) -> list[dict[str, Any]]:
    evs = [ev for ev in _events() if ev.get("type") == "evaluation"]
    overrides = {}
    for ev in _events():
        if ev.get("type") == "override":
            overrides[ev.get("content_hash")] = ev
    out = []
    for ev in reversed(evs[-limit:] if limit else evs):
        out.append({**ev, "manual_override": overrides.get(ev.get("content_hash"))})
    return out


def record_override(evaluation_id: str, *, reason: str, decision: str = "force_generate") -> dict[str, Any]:
    ev = get_evaluation(evaluation_id)
    if ev is None:
        raise KeyError(evaluation_id)
    return _append({
        "type": "override",
        "id": uuid.uuid4().hex[:16],
        "created_at": _now(),
        "evaluation_id": evaluation_id,
        "content_hash": ev.get("content_hash"),
        "scoring_version": ev.get("scoring_version"),
        "evaluator_decision": ev.get("decision"),
        "fit_score": ev.get("fit_score"),
        "decision": decision,
        "reason": reason.strip(),
        "manual": True,
    })


def manual_override_for(content_hash: str) -> Optional[dict[str, Any]]:
    """Override manual vigente para esta vacante (el último registrado)."""
    found = None
    for ev in _events():
        if ev.get("type") == "override" and ev.get("content_hash") == content_hash:
            found = ev
    return found


def record_user_label(content_hash: str, *, label: str, via: str, vacancy_url: Optional[str] = None) -> dict[str, Any]:
    """Tu decisión sobre una vacante, tomada antes de ver al evaluador (etiqueta a ciegas)."""
    return _append({
        "type": "user_label",
        "id": uuid.uuid4().hex[:16],
        "created_at": _now(),
        "content_hash": content_hash,
        "label": label,
        "via": via,
        "vacancy_url": vacancy_url,
    })


def user_labels() -> dict[str, dict[str, Any]]:
    """Última etiqueta tuya por vacante (``content_hash`` → evento)."""
    out: dict[str, dict[str, Any]] = {}
    for ev in _events():
        if ev.get("type") == "user_label" and ev.get("content_hash"):
            out[ev["content_hash"]] = ev
    return out
