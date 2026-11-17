"""Botón «Buscar vacantes ahora»: lanza la misma búsqueda que launchd, en segundo plano.

Solo busca y evalúa (modo sombra). No genera CV ni aplica a nada.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from fastapi.responses import HTMLResponse

from . import discovery, email_alerts

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/discovery", tags=["discovery"])

_state: dict[str, Any] = {"running": False, "started": None, "summary": None, "error": None}
_task: Optional[asyncio.Task] = None


async def _do_run() -> None:
    try:
        summary = await asyncio.to_thread(discovery.run, trigger="manual")
        await asyncio.to_thread(discovery.refresh_label_page)
        _state.update(summary=summary, error=None)
    except discovery.DiscoveryBusy:
        _state.update(error="Ya había una búsqueda en curso (la programada). Espera a que termine.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("[discovery] falló la búsqueda manual")
        _state.update(error=f"La búsqueda falló: {exc}")
    finally:
        _state["running"] = False


@router.post("/run")
async def run_discovery() -> dict[str, Any]:
    global _task
    if _state["running"]:
        return {"started": False, **_status()}
    _state.update(running=True, started=datetime.now(timezone.utc).isoformat(), summary=None, error=None)
    _task = asyncio.create_task(_do_run())
    return {"started": True, **_status()}


def _status() -> dict[str, Any]:
    return {"running": _state["running"], "started_at": _state["started"], "error": _state["error"],
            "summary": _state["summary"], "last_run": discovery.last_run()}


@router.get("/status")
async def discovery_status() -> dict[str, Any]:
    return _status()


@router.get("/runs")
async def discovery_runs(limit: int = 30) -> dict[str, Any]:
    """Búsquedas anteriores, la más reciente primero."""
    return {"running": _state["running"], "runs": discovery.recent_runs(limit)}


@router.get("/page", response_class=HTMLResponse)
async def labeling_page() -> HTMLResponse:
    try:
        out = await asyncio.to_thread(discovery.refresh_label_page)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"No se pudo generar la página: {exc}") from exc
    return HTMLResponse(out.read_text(encoding="utf-8"))


class LeadStatusIn(BaseModel):
    url: str
    status: str  # new | done | discarded


@router.get("/leads")
async def list_leads(status: str = "new") -> dict[str, Any]:
    """Vacantes de los correos de alertas (LinkedIn, Indeed, OCC) para abrir con la extensión."""
    items = email_alerts.leads()
    if status != "all":
        items = [x for x in items if x["status"] == status]
    return {"configured": email_alerts.configured(), "items": items}


@router.post("/leads/status")
async def set_lead_status(body: LeadStatusIn) -> dict[str, Any]:
    if body.status not in {"new", "done", "discarded"}:
        raise HTTPException(400, "Estado inválido")
    if not email_alerts.set_status(body.url, body.status):
        raise HTTPException(404, "No está en las alertas")
    return {"ok": True}
