"""Empaqueta JSON del optimizer (Gemini, OpenAI, etc.) al CvDocument."""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..compact_master import protected_terms
from ..fact_i18n import curated_translator
from ..language_guard import Translator
from ..models import CvDocument
from .cv_builder import Proofreader, _build_cv
from .parse_json import parse_json_object
from .prompts import build_proofread_prompt, build_translation_prompt

logger = logging.getLogger(__name__)


def pack_optimizer(
    data: dict,
    cv: CvDocument,
    master: dict,
    locale: str,
    vacancy_text: str,
    *,
    provider: str,
    model: str,
    attempts: int = 1,
    extra_meta: Optional[Dict[str, Any]] = None,
    translator: Optional[Translator] = None,
    proofreader: Optional[Proofreader] = None,
) -> Tuple[CvDocument, float, str, List[str], List[str], List[str], Dict[str, Any]]:
    translator = curated_translator(master, translator)  # responde desde el perfil; el modelo solo para lo que falta
    cv_out, report = _build_cv(data, cv, master, locale, vacancy_text, translator, proofreader)
    for note in report.get("notes") or []:
        logger.warning("[verify] %s", note)
    match_percent = coverage_match(report.get("coverage") or {})
    reason = str(data.get("target_role") or cv_out.title or f"CV optimizado con {provider}")
    raw_meta: Dict[str, Any] = {
        "llm_provider": provider,
        "llm_model": model,
        "source": "master_profile",
        "keywords": data.get("keywords") or [],
        "attempts": attempts,
        "locale": locale,
        "verification": {k: v for k, v in report.items() if k != "notes"},
        "quality_score": (report.get("quality") or {}).get("score"),
        "review": report.get("review"),
    }
    if extra_meta:
        raw_meta.update(extra_meta)
    return cv_out, match_percent, reason, list(report.get("notes") or []), [], [], raw_meta


def coverage_match(coverage: dict) -> float:
    """El «match» del historial: de las tecnologías que pide la vacante, el % que respalda una viñeta.

    Hasta el 2026-12-28 era un número que el modelo devolvía (``match_score``); el prompt dejó de
    pedirlo y desde el 22 dic todos los CVs decían 0 %. La cobertura total (la palabra está en el
    CV) casi siempre da 100 porque la sección de skills lo trae todo; la de viñetas es la que varía
    (21–100 % en los 30 CVs del 21 al 25 dic) y la que ve quien lee el CV.
    """
    for key in ("experience_percent", "percent"):
        value = coverage.get(key)
        if value is not None:
            return max(0.0, min(100.0, float(value)))
    return 0.0


def make_translator(
    call_json: Callable[[str], Any], master: dict
) -> Translator:
    """Envuelve una llamada JSON del proveedor como traductor por lotes.

    ``call_json(prompt)`` devuelve el texto o el dict de la respuesta. Errores y formas
    inesperadas se propagan; ``repair_language`` los captura y reporta.
    """
    protected = protected_terms(master)

    def translate(texts: list[str], locale: str) -> list[str]:
        raw = call_json(build_translation_prompt(texts, locale, protected))
        data = raw if isinstance(raw, dict) else parse_json_object(str(raw), context="translate")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError("la traducción no trajo items[]")
        return [str(item) for item in items]

    return translate


def proofread_enabled() -> bool:
    """CV_PROOFREAD=0 apaga la revisión de redacción con el LLM (una llamada extra por CV)."""
    return os.getenv("CV_PROOFREAD", "1").strip().lower() not in {"0", "false", "no", "off"}


def make_proofreader(call_json: Callable[[str], Any], master: dict) -> Optional[Proofreader]:
    """Envuelve una llamada JSON del proveedor como corrector de estilo por lotes.

    Lo que devuelve se valida en ``cv_builder`` (cifras, nombres protegidos, longitud); un texto
    que no pasa se queda como estaba.
    """
    if not proofread_enabled():
        return None
    protected = protected_terms(master)

    def proofread(
        texts: list[str], locale: str, hints: list[list[str]], contexts: Optional[list[str]] = None
    ) -> list[str]:
        raw = call_json(build_proofread_prompt(texts, locale, protected, hints, contexts))
        data = raw if isinstance(raw, dict) else parse_json_object(str(raw), context="proofread")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(texts):
            raise ValueError("la revisión de redacción no trajo items[] completos")
        return [str(item.get("text") if isinstance(item, dict) else item) for item in items]

    return proofread


