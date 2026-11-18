"""Trazabilidad de postulaciones de cada CV generado.

Estados (el último evento manda; se comparte entre CVs de la misma vacante, p. ej. una regeneración):

- ``pending``  — sin registro: CV listo, aún no abres la vacante.
- ``opened``   — abriste el enlace desde Historial; falta que confirmes qué pasó.
- ``applied``  — confirmaste que te postulaste.
- ``blocked``  — no pudiste: enlace caído, pide registro en otro sitio, etc. (se puede reintentar).
- ``declined`` — decidiste no postularte (descartada).

Abrir el enlace ya NO cuenta como postulada: solo tu confirmación. Registro append-only en
``.cache/applications.jsonl``. Los eventos viejos ``applied``/``unapplied`` se leen así: abierto desde el
enlace → ``opened`` (nunca se confirmó); marcado a mano → ``applied``; desmarcado → ``pending``.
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

STATUSES = ("pending", "opened", "applied", "blocked", "declined")
REASONS = {
    "link_down": "El enlace para postular está caído",
    "needs_signup": "Pide registrarse en otro sitio",
    "closed": "La vacante ya está cerrada",
    "not_interested": "No me interesa",
    "bad_fit": "No encaja conmigo",
    "other": "Otro motivo",
}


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


def set_status(cv_id: str, *, vacancy_url: Optional[str], status: str, reason: str = "", note: str = "",
               via: str = "manual") -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"Estado inválido: {status}")
    if reason and reason not in REASONS:
        raise ValueError(f"Motivo inválido: {reason}")
    return _append({"type": "status", "status": status, "reason": reason, "note": note.strip()[:300],
                    "cv_id": cv_id, "vacancy_url": vacancy_url or "", "via": via,
                    "at": datetime.now(timezone.utc).isoformat()})


def mark(cv_id: str, *, vacancy_url: Optional[str], via: str, applied: bool = True) -> dict[str, Any]:
    """Compatibilidad con /applied: abrir el enlace → opened; a mano → applied; desmarcar → pending."""
    status = ("opened" if via == "link" else "applied") if applied else "pending"
    return set_status(cv_id, vacancy_url=vacancy_url, status=status, via=via)


def _normalize(e: dict[str, Any]) -> Optional[dict[str, Any]]:
    t = e.get("type")
    if t == "status":
        return e
    if t == "applied":
        return {**e, "status": "opened" if e.get("via") == "link" else "applied", "reason": "", "note": ""}
    if t == "unapplied":
        return {**e, "status": "pending", "reason": "", "note": ""}
    return None


def state() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """(por id de CV, por enlace de vacante) → último estado vigente (sin los ``pending``)."""
    by_id: dict[str, dict[str, Any]] = {}
    by_url: dict[str, dict[str, Any]] = {}
    for raw in _events():
        e = _normalize(raw)
        if not e or not e.get("cv_id"):
            continue
        url = (e.get("vacancy_url") or "").strip()
        if e["status"] == "pending":
            by_id.pop(e["cv_id"], None)
            if url:
                by_url.pop(url, None)
        else:
            by_id[e["cv_id"]] = e
            if url:
                by_url[url] = e
    return by_id, by_url


def status_for(cv_id: str, vacancy_url: Optional[str], cache=None) -> Optional[dict[str, Any]]:
    """El estado más reciente de ese CV o de cualquier otro CV de la misma vacante."""
    by_id, by_url = cache or state()
    a = by_id.get(cv_id)
    b = by_url.get((vacancy_url or "").strip()) if vacancy_url else None
    if a and b:
        return a if (a.get("at") or "") >= (b.get("at") or "") else b
    return a or b


def applied_for(cv_id: str, vacancy_url: Optional[str], cache=None) -> Optional[dict[str, Any]]:
    """Solo si confirmaste que te postulaste."""
    st = status_for(cv_id, vacancy_url, cache)
    return st if st and st["status"] == "applied" else None
