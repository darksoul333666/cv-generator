"""Trazabilidad de postulaciones: cuándo abriste el enlace de la vacante desde un CV generado.

Abrir el enlace desde Historial cuenta como «postulada» (es lo que haces justo antes de postular).
Se puede desmarcar a mano. Registro append-only en ``.cache/applications.jsonl``.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Optional

_LOCK = RLock()
_DEFAULT = Path(__file__).resolve().parent.parent / ".cache" / "applications.jsonl"


def store_path() -> Path:
    custom = os.environ.get("CV_APPLICATIONS_FILE", "").strip()
    return Path(custom) if custom else _DEFAULT


def _events() -> list[dict[str, Any]]:
    p = store_path()
    if not p.exists():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _append(event: dict[str, Any]) -> dict[str, Any]:
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def mark(cv_id: str, *, vacancy_url: Optional[str], via: str, applied: bool = True) -> dict[str, Any]:
    return _append({"type": "applied" if applied else "unapplied", "cv_id": cv_id, "vacancy_url": vacancy_url or "",
                    "via": via, "at": datetime.now(timezone.utc).isoformat()})


def state() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """(por id de CV, por enlace de vacante) → el último «applied» vigente."""
    by_id: dict[str, dict[str, Any]] = {}
    by_url: dict[str, dict[str, Any]] = {}
    for e in _events():
        url = (e.get("vacancy_url") or "").strip()
        if e.get("type") == "applied":
            by_id[e["cv_id"]] = e
            if url:
                by_url[url] = e
        elif e.get("type") == "unapplied":
            by_id.pop(e["cv_id"], None)
            if url:
                by_url.pop(url, None)
    return by_id, by_url


def applied_for(cv_id: str, vacancy_url: Optional[str], cache=None) -> Optional[dict[str, Any]]:
    """Postulada si se marcó ese CV o cualquier otro CV de la misma vacante (p. ej. una regeneración)."""
    by_id, by_url = cache or state()
    return by_id.get(cv_id) or (by_url.get((vacancy_url or "").strip()) if vacancy_url else None)
