"""Registro local de CVs generados + vacante asociada. No entra al modelo."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from .models import CvDocument, TailorResponse
from .vacancy_clean import suggested_cv_name

_MAX_ITEMS = 100
_LOCK = RLock()
_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
_CACHE_FILE = _CACHE_DIR / "generated_cvs.json"


class GeneratedCvRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    vacancy_title: str
    vacancy_text: str
    created_at: str
    match_percent: float = 0
    reason: str = ""
    cv: CvDocument
    cv_name: str = ""
    company_name: str = ""
    vacancy_url: Optional[str] = None
    # Fechas omitidas, bullets descartados y textos que no se pudieron traducir.
    notes_to_verify: List[str] = Field(default_factory=list)
    regenerated_from: Optional[str] = None
    # Nota de redacción y palabras clave de la vacante (app/cv_review.py).
    review: Optional[Dict[str, Any]] = None


class GeneratedCvSummary(BaseModel):
    id: str
    vacancy_title: str
    created_at: str
    match_percent: float
    target_role: str = ""
    cv_name: str = ""
    company_name: str = ""
    vacancy_url: Optional[str] = None
    regenerated_from: Optional[str] = None


def vacancy_title_from_text(text: str, explicit: Optional[str] = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()[:200]
    from .llm.cv_facts import vacancy_heading

    # Misma regla que el encabezado de la vacante: una frase como «Before you apply, please get
    # familiar with Luxoft:» no es el título.
    first = vacancy_heading(text or "")
    if len(first) > 160:
        first = first[:157] + "…"
    return first or "Vacante sin título"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_dir() -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _load_raw() -> list[dict[str, Any]]:
    if not _CACHE_FILE.exists():
        return []
    try:
        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        items = data.get("items")
        if isinstance(items, list):
            return items
    except (json.JSONDecodeError, OSError):
        pass
    return []


def _save_raw(items: list[dict[str, Any]]) -> None:
    _ensure_dir()
    _CACHE_FILE.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _memory_list() -> list[GeneratedCvRecord]:
    out: list[GeneratedCvRecord] = []
    for item in _load_raw():
        try:
            out.append(GeneratedCvRecord.model_validate(item))
        except Exception:
            continue
    return out


def list_generated_summaries() -> list[GeneratedCvSummary]:
    with _LOCK:
        records = _memory_list()
    records.sort(key=lambda r: r.created_at, reverse=True)
    return [
        GeneratedCvSummary(
            id=r.id,
            vacancy_title=r.vacancy_title,
            created_at=r.created_at,
            match_percent=r.match_percent,
            target_role=r.cv.title or "",
            cv_name=r.cv_name or "",
            company_name=r.company_name or "",
            vacancy_url=r.vacancy_url,
            regenerated_from=r.regenerated_from,
        )
        for r in records
    ]


def get_generated_cv(item_id: str) -> Optional[GeneratedCvRecord]:
    jid = item_id.strip()
    if not jid:
        return None
    with _LOCK:
        for r in _memory_list():
            if r.id == jid:
                return r
    return None


def append_generated_cv(
    vacancy_title: str,
    vacancy_text: str,
    tailor: TailorResponse,
    cv_name: str = "",
    company_name: str = "",
    vacancy_url: Optional[str] = None,
    item_id: Optional[str] = None,
) -> GeneratedCvRecord:
    name = (cv_name or "").strip() or suggested_cv_name(
        tailor.cv.name, tailor.cv.title or tailor.cv.label
    )
    record = GeneratedCvRecord(
        id=(item_id or "").strip() or str(uuid.uuid4()),
        vacancy_title=vacancy_title.strip() or "Vacante sin título",
        vacancy_text=(vacancy_text or "")[:80000],
        created_at=_utc_now_iso(),
        match_percent=tailor.match_percent,
        reason=tailor.reason or "",
        cv=tailor.cv,
        cv_name=name[:200],
        company_name=(company_name or "").strip()[:200],
        vacancy_url=(vacancy_url or "").strip()[:2000] or None,
        notes_to_verify=list(tailor.notes_to_verify or []),
        review=(tailor.raw_meta or {}).get("review"),
    )
    with _LOCK:
        raw_list = _load_raw()
        merged = [record.model_dump(mode="json")] + raw_list
        _save_raw(merged[:_MAX_ITEMS])
    return record


def mark_regenerated(new_id: str, original_id: str) -> str:
    """Enlaza un CV regenerado con su original y le pone «<nombre original> (regenerado)».

    Devuelve el nombre asignado (vacío si no encontró el registro nuevo).
    """
    original = get_generated_cv(original_id)
    base = ((original.cv_name or original.vacancy_title) if original else "").strip()
    # Un nombre automático («Persona - Título del CV») sale del CV nuevo: si el título cambió
    # («Senior Frontend Engineer (React)» → «Software Engineer»), el nombre del original ya no sirve.
    auto = bool(original) and base == suggested_cv_name(original.cv.name, original.cv.title)
    with _LOCK:
        raw_list = _load_raw()
        for i, item in enumerate(raw_list):
            if item.get("id") == new_id:
                if auto:
                    cv = item.get("cv") or {}
                    base = suggested_cv_name(str(cv.get("name") or ""), str(cv.get("title") or "")) or base
                name = ""
                if base:
                    name = base if base.endswith("(regenerado)") else f"{base} (regenerado)"
                item["regenerated_from"] = original_id
                if name:
                    item["cv_name"] = name[:200]
                raw_list[i] = item
                _save_raw(raw_list)
                return str(item.get("cv_name") or "")
    return ""


def update_generated_cv_name(item_id: str, cv_name: str) -> Optional[GeneratedCvRecord]:
    name = (cv_name or "").strip()[:200]
    if not name:
        return None
    jid = item_id.strip()
    with _LOCK:
        raw_list = _load_raw()
        for i, item in enumerate(raw_list):
            if item.get("id") == jid:
                item["cv_name"] = name
                raw_list[i] = item
                _save_raw(raw_list)
                try:
                    return GeneratedCvRecord.model_validate(item)
                except Exception:
                    return None
    return None
