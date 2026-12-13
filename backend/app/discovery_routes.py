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
async def discovery_runs(limit: int = 10, offset: int = 0) -> dict[str, Any]:
    """Búsquedas anteriores, la más reciente primero, paginadas. Cada vacante trae el porqué de su decisión."""
    total = len(await asyncio.to_thread(discovery.all_runs))
    runs = await asyncio.to_thread(discovery.recent_runs, limit, offset)
    return {"running": _state["running"], "runs": runs, "total": total, "limit": limit, "offset": offset}


class RetryIn(BaseModel):
    started: str


@router.post("/runs/retry-errors")
async def retry_run_errors(body: RetryIn) -> dict[str, Any]:
    """Re-evalúa las vacantes de esa búsqueda que quedaron en «Error» (LLM caído, API key vencida…)."""
    try:
        res = await asyncio.to_thread(discovery.retry_errors, body.started)
    except KeyError as exc:
        raise HTTPException(404, "No encontré esa búsqueda") from exc
    admitted = res.pop("admitted", [])
    res["queued"] = 0
    if admitted and discovery.load_config().get("auto_queue_admitted"):
        from .cv_queue import enqueue_optimize, flush_batch

        for a in admitted:
            try:
                enqueue_optimize(a["text"], vacancy_url=a["url"], company_name=a["company"])
                res["queued"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("[discovery] no se pudo encolar %s: %s", a["url"], exc)
        if res["queued"]:
            try:
                flush_batch()  # que no esperen a juntar 5
            except Exception:  # noqa: BLE001
                pass
    return res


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


# --------------------------------------------------------------------------- recorrido desde la extensión

from . import sweep as sweep_mod  # noqa: E402

_sweeps: dict[str, sweep_mod.Sweep] = {}


class SweepItemIn(BaseModel):
    sweep_id: str
    site: str
    search_url: str = ""
    vacancy_text: str
    vacancy_url: Optional[str] = None
    company_name: Optional[str] = None


class SweepCard(BaseModel):
    url: str
    title: str = ""
    company: str = ""


class SweepKnownIn(BaseModel):
    sweep_id: str
    site: str
    search_url: str = ""
    urls: list[str]
    # Lo que muestra la tarjeta en la lista (extensión 0.10.1+): permite descartar sin abrir.
    cards: list[SweepCard] = []


class KeywordsIn(BaseModel):
    keywords: list[str]


class ExpandIn(BaseModel):
    url: str
    pages: int = 1


class SweepIdIn(BaseModel):
    sweep_id: str
    seen_on_page: Optional[int] = None


def _sweep(body_id: str, site: str = "", search_url: str = "") -> sweep_mod.Sweep:
    sw = _sweeps.get(body_id)
    if sw is None:
        sw = _sweeps[body_id] = sweep_mod.Sweep(body_id, site)
    return sw


async def _process(sw: sweep_mod.Sweep, text: str, url: str, company: Optional[str], site: str = "") -> None:
    from .evaluation_routes import evaluate_and_store_sync

    item: dict[str, Any] = {"title": "", "company": company or "", "location": "", "source": site or sw.site, "url": url,
                            "published": "", "decision": "ERROR", "fit_score": None}
    try:
        r = await asyncio.to_thread(evaluate_and_store_sync, text, source=sweep_mod.SOURCE, vacancy_url=url,
                                    company_name=company)
        item.update(title=r.get("title") or "", decision=r.get("decision", "ERROR"), fit_score=r.get("fit_score"),
                    evaluation_id=r.get("id"))
        if item["decision"] == "ADMITTED" and discovery.load_config().get("auto_queue_admitted"):
            from .cv_queue import enqueue_optimize

            try:
                enqueue_optimize(text, vacancy_url=url, company_name=company)  # en el loop: el worker se entera
                item["queue"] = "queued"
            except Exception as exc:  # noqa: BLE001
                logger.warning("[sweep] no se pudo encolar %s: %s", url, exc)
                item["queue"] = "pending"
    except Exception:  # noqa: BLE001
        logger.exception("[sweep] falló la evaluación de %s", url)
    finally:
        sw.items.append(item)
        sw.pending -= 1
        if sw.finished_requested and sw.pending == 0:
            _close(sw)


def _close(sw: sweep_mod.Sweep) -> None:
    sweep_mod.save_record(sw)
    if any(it.get("queue") == "queued" for it in sw.items):
        from .cv_queue import flush_batch

        try:
            flush_batch()  # que no esperen a juntar 5
        except Exception:  # noqa: BLE001
            pass
    _sweeps.pop(sw.id, None)


@router.post("/sweep/item")
async def sweep_item(body: SweepItemIn) -> dict[str, Any]:
    """Una vacante del recorrido. Responde al instante; la evaluación sigue en segundo plano."""
    text = body.vacancy_text.strip()
    if len(text) < 200:
        raise HTTPException(400, "La descripción no cargó completa")
    sw = _sweep(body.sweep_id, body.site)
    row = sw.row(body.site, body.search_url)
    row["read"] += 1
    url = sweep_mod.canonical_url(body.vacancy_url)
    prev = await asyncio.to_thread(sweep_mod.already_seen, text, url)
    if prev:
        sw.already += 1
        return {"status": "seen", "decision": prev, **sw.progress()}
    if discovery.company_blocked(body.company_name) or discovery.company_blocked(text[:300]):
        sw.blocked += 1
        return {"status": "blocked", **sw.progress()}
    sw.pending += 1
    row["sent"] += 1
    task = asyncio.create_task(_process(sw, text, url, body.company_name, row["site"]))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return {"status": "accepted", **sw.progress()}


@router.post("/sweep/finish")
async def sweep_finish(body: SweepIdIn) -> dict[str, Any]:
    sw = _sweeps.get(body.sweep_id)
    if sw is None:
        return {"ok": True, "message": "Nada que guardar"}
    sw.finished_requested = True
    progress = sw.progress()
    if sw.pending == 0:
        _close(sw)
    return {"ok": True, **progress}


@router.get("/sweep/{sweep_id}")
async def sweep_progress(sweep_id: str) -> dict[str, Any]:
    sw = _sweeps.get(sweep_id)
    return sw.progress() if sw else {"sweep_id": sweep_id, "done": True}


_background_tasks: set[asyncio.Task] = set()


class SavedSearchIn(BaseModel):
    url: str
    label: str = ""
    pages: int = 1
    expand: bool = True  # correrla con todos los términos de búsqueda


@router.get("/saved-searches")
async def list_saved_searches() -> dict[str, Any]:
    """Búsquedas de LinkedIn/Indeed/OCC que la extensión corre sola en segundo plano."""
    return {"items": sweep_mod.saved_searches()}


@router.post("/saved-searches")
async def add_saved_search(body: SavedSearchIn) -> dict[str, Any]:
    try:
        return {"ok": True, "item": sweep_mod.save_search(body.url, body.label, body.pages, body.expand)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/saved-searches/{search_id}")
async def remove_saved_search(search_id: str) -> dict[str, Any]:
    if not sweep_mod.delete_search(search_id):
        raise HTTPException(404, "No existe")
    return {"ok": True}



@router.post("/sweep/known")
async def sweep_known(body: SweepKnownIn) -> dict[str, Any]:
    """La extensión manda los enlaces de una página de resultados; responde solo los que vale la pena abrir:
    ni ya evaluados, ni con título fuera de tu perfil, ni repetidos (mismo título y empresa)."""
    sw = _sweep(body.sweep_id, body.site)
    row = sw.row(body.site, body.search_url)
    known = await asyncio.to_thread(sweep_mod.known_urls, body.urls)
    new = [u for u in body.urls if u not in known]
    off: list[str] = []
    dup: list[str] = []
    blocked: list[str] = []
    if body.cards:
        if sw.title_keys is None:
            sw.title_keys = await asyncio.to_thread(sweep_mod.evaluated_title_keys)
        by_url = {c.url: c.model_dump() for c in body.cards}
        cards = [by_url.get(u) or {"url": u} for u in new]
        t = sweep_mod.triage_cards(cards, sw.title_keys)
        new, off, dup, blocked = t["open"], t["off_profile"], t["duplicate"], t["blocked"]
    row["listed"] += len(body.urls)
    row["known"] += len(known)
    row["off_profile"] = row.get("off_profile", 0) + len(off)
    row["duplicate"] = row.get("duplicate", 0) + len(dup)
    sw.skipped_known += len(known)
    sw.off_profile += len(off)
    sw.duplicates += len(dup)
    sw.blocked += len(blocked)
    return {"new": new, "known": len(known), "off_profile": len(off), "duplicate": len(dup), "blocked": len(blocked)}


@router.get("/sweep-keywords")
async def get_sweep_keywords() -> dict[str, Any]:
    return {"keywords": sweep_mod.keywords(), "default": sweep_mod.DEFAULT_KEYWORDS}


@router.put("/sweep-keywords")
async def put_sweep_keywords(body: KeywordsIn) -> dict[str, Any]:
    items = sweep_mod.set_keywords(body.keywords)
    if not items:
        raise HTTPException(400, "Pon al menos un término")
    return {"keywords": items}


@router.get("/saved-searches/runnable")
async def runnable_searches() -> dict[str, Any]:
    """Búsquedas guardadas × términos: lo que la extensión recorre en cada horario."""
    return {"items": sweep_mod.runnable()}


@router.post("/expand")
async def expand_search(body: ExpandIn) -> dict[str, Any]:
    """Esta búsqueda con todos los términos (para «Buscar en segundo plano» con todas las variantes)."""
    if sweep_mod.site_of(body.url) not in sweep_mod.SITE_NAMES:
        raise HTTPException(400, "Solo búsquedas de LinkedIn, Indeed u OCC")
    return {"items": sweep_mod.expand(body.url, body.pages)}
