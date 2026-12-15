"""Endpoints del evaluador de vacantes en modo sombra.

Nada de esto bloquea ni cambia la generación de CV: solo evalúa, guarda y muestra.
El evaluador recibe TEXTO; no descarga URLs (no usa ``fetch_vacancy`` ni Jina Reader).
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import evaluation_store
from .vacancy_evaluator import (
    EXTRACTOR_VERSION,
    SCORING_VERSION,
    content_hash,
    default_extractor,
    evaluate_text,
    score_extraction,
    summarize,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["evaluator"])

_background: set[asyncio.Task] = set()


class DiscardIn(BaseModel):
    vacancy_text: str = Field(min_length=1)
    vacancy_url: Optional[str] = None


def _master() -> dict:
    from .profile_store import read_profile

    return read_profile()


def evaluate_and_store_sync(
    vacancy_text: str,
    *,
    source: str,
    vacancy_url: Optional[str] = None,
    company_name: Optional[str] = None,
    history_id: Optional[str] = None,
    use_cache: bool = True,
    extract=None,
    llm_meta: Optional[dict] = None,
    retry_of: Optional[str] = None,
) -> dict[str, Any]:
    """``retry_of``: id de una evaluación que falló. Siempre guarda una nueva que la reemplaza en la búsqueda."""
    h = content_hash(vacancy_text)
    result = None
    if use_cache:
        cached = None if retry_of else evaluation_store.find_cached(h, SCORING_VERSION)
        if cached:
            return {**cached, "cached": True}
        # Mismo prompt de extracción, otra versión de puntaje: se re-puntúa sin llamar al LLM.
        prev = evaluation_store.find_extraction(h, EXTRACTOR_VERSION)
        if prev:
            try:
                result = score_extraction(prev["raw_extraction"], vacancy_text, _master(),
                                          llm_meta=prev.get("llm"), extractor_version=EXTRACTOR_VERSION)
                result["rescored_from"] = prev["id"]
            except Exception:  # noqa: BLE001
                result = None
    if result is None:
        if extract is None:
            extract, llm_meta = default_extractor()
        result = evaluate_text(vacancy_text, _master(), extract, llm_meta=llm_meta)
    if retry_of:
        result["rescored_from"] = retry_of
    saved = evaluation_store.save_evaluation(
        result,
        source=source,
        vacancy_url=vacancy_url,
        company_name=company_name,
        history_id=history_id,
        vacancy_excerpt=vacancy_text,
    )
    logger.info("[evaluator] %s · %s", source, summarize(saved))
    return saved


@router.post("/discard")
async def discard_vacancy(body: DiscardIn) -> dict[str, Any]:
    """Botón «No me interesa» de la extensión: no genera CV ni toca la cola.

    Registra tu «no» al instante y evalúa la vacante en segundo plano para medir al evaluador.
    No devuelve el veredicto: así no ves la opinión del evaluador al decidir.
    """
    text = body.vacancy_text.strip()
    if len(text) < 60:
        raise HTTPException(status_code=400, detail="No se encontró la vacante")
    h = content_hash(text)
    evaluation_store.record_user_label(h, label="no", via="extension", vacancy_url=body.vacancy_url)
    _mark_email_lead(body.vacancy_url, "discarded")
    try:
        task = asyncio.get_running_loop().create_task(
            asyncio.to_thread(_safe_evaluate, text, body.vacancy_url, None, "discard"))
        _background.add(task)
        task.add_done_callback(_background.discard)
    except Exception:  # noqa: BLE001 — la etiqueta ya quedó guardada
        logger.exception("[evaluator] no se pudo programar la evaluación de una vacante descartada")
    return {"ok": True, "content_hash": h, "message": "Descartada · no se genera CV"}


def _mark_email_lead(url: Optional[str], status: str) -> None:
    """Si la vacante venía de un correo de alertas, deja de estar pendiente."""
    try:
        from . import email_alerts

        email_alerts.mark_done_by_url(url, status)
    except Exception:  # noqa: BLE001 — nunca afecta a la extensión
        logger.exception("[alerts] no se pudo marcar la vacante de correo")


def shadow_enabled() -> bool:
    return os.environ.get("CV_EVALUATOR_SHADOW", "0").strip().lower() in {"1", "true", "yes", "on"}


def schedule_shadow_evaluation(
    vacancy_text: str, *, vacancy_url: Optional[str], company_name: Optional[str], source: str = "queue"
) -> None:
    """Evalúa en segundo plano una vacante encolada. Desactivado salvo ``CV_EVALUATOR_SHADOW=1``.

    Nunca lanza ni espera: si algo falla, solo se registra en el log. Si la cola está en pausa
    por cuota del LLM, no evalúa (para no gastar la cuota que necesita la generación).
    """
    if not shadow_enabled() or not (vacancy_text or "").strip():
        return
    try:
        from .cv_queue import _quota_block_message

        if _quota_block_message():
            return
        task = asyncio.get_running_loop().create_task(
            asyncio.to_thread(
                _safe_evaluate, vacancy_text, vacancy_url, company_name, source
            )
        )
        _background.add(task)
        task.add_done_callback(_background.discard)
    except Exception:  # noqa: BLE001
        logger.exception("[evaluator] no se pudo programar la evaluación en sombra")


def _safe_evaluate(text: str, url: Optional[str], company: Optional[str], source: str) -> None:
    try:
        evaluate_and_store_sync(text, source=source, vacancy_url=url, company_name=company)
    except Exception:  # noqa: BLE001
        logger.exception("[evaluator] falló la evaluación en sombra")
