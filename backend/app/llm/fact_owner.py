"""¿De qué empleo es este hecho? Detecta viñetas que cuentan el trabajo de otra empresa.

Caso real (2026-12-14): bajo Lumston salió «Built React and Next.js backoffice modules for
accounting, card reconciliation, and bulk document review», que es trabajo de UffPay. La
verificación de hechos solo mira tecnologías y cifras; esto mira de qué habla la viñeta.

Cada tema se reconoce en español y en inglés (los hechos del maestro están en español y muchas
viñetas en inglés). Un tema es «ajeno» a un empleo si sus hechos nunca lo mencionan y los de otro
empleo sí. Solo hay temas de negocio concretos: nada genérico como «APIs» o «frontend».
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Optional

from .fact_ids import job_slug

# (tema, patrón sobre texto en minúsculas y sin acentos)
_TOPICS: list[tuple[str, re.Pattern[str]]] = [
    (name, re.compile(pattern))
    for name, pattern in [
        ("backoffice", r"\bback ?-?office"),
        ("conciliación", r"concilia|reconcil"),
        ("internacionalización", r"internacionaliz|internationaliz|\bi18n\b"),
        ("cierre de sesión", r"cierre (automatico )?de (la )?sesion|session (close|closing|timeout)|auto(matic)? (session|logout)"),
        ("tesorería", r"tesoreri|treasury"),
        ("contabilidad", r"contab|accounting|\bledgers?\b"),
        ("transferencias SWIFT", r"\bswift (batch|transfer|lote)|lotes? (de transferencias )?swift"),
        ("revisión masiva", r"revision(es)? masiv|bulk (user |document )?review"),
        ("verificación de identidad", r"\bkyc\b|verificacion de identidad|identity verification|reconocimiento facial|face recognition"),
        ("tarjetas", r"tarjeta|\bcard (lifecycle|management|processor|settlement|issuing)|\bcards\b"),
        ("vuelos", r"\bvuelos?\b|\bflights?\b|manifiesto|manifest"),
        ("enrolamiento", r"enrolamiento|enrol?l?ment"),
        ("inventario", r"inventario|inventory"),
        ("chatbot con documentos", r"chatbot|vectoriz"),
        ("carrusel", r"carrusel|carousel"),
        ("apps de reparto", r"\bdidi\b|uber eats|rappi"),
        ("préstamos", r"prestamo|\bloans?\b"),
    ]
]


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


def _topics(text: str) -> set[str]:
    folded = _fold(text)
    return {name for name, pat in _TOPICS if pat.search(folded)}


def _job_text(job: dict) -> str:
    """Todo lo que el perfil dice del empleo (hechos, logros, alcance, variantes por carril)."""
    keep = {k: v for k, v in job.items() if k not in {"sources", "sourceRefs", "conflicts", "date_candidates"}}
    return json.dumps(keep, ensure_ascii=False)


def topics_by_company(master: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for job in master.get("experience") or []:
        company = str(job.get("company") or "").strip()
        if company:
            out[company] = _topics(_job_text(job))
    return out


def foreign_topics(bullet: str, company: str, master: dict) -> list[tuple[str, str]]:
    """Temas de la viñeta que el empleo no tiene y otro sí: [(tema, empresa dueña)]."""
    owners = topics_by_company(master)
    mine = owners.get(company)
    if mine is None:
        return []
    out = []
    for topic in sorted(_topics(bullet) - mine):
        owner = next((c for c, topics in owners.items() if c != company and topic in topics), None)
        if owner:
            out.append((topic, owner))
    return out


def foreign_fact_ids(ids: set[str], company: str) -> set[str]:
    """Ids que el modelo citó y son de otro empleo («uffpay.r2» en una viñeta de Lumston)."""
    slug = job_slug(company)
    return {i for i in ids or set() if i.split(".", 1)[0] != slug}


def foreign_reason(bullet: str, company: str, master: dict, ids: Optional[set[str]] = None) -> str:
    """Motivo en palabras, o "" si la viñeta es de este empleo."""
    alien_ids = foreign_fact_ids(ids or set(), company)
    if alien_ids:
        return f"usa hechos de otro empleo ({', '.join(sorted(alien_ids))})"
    topics = foreign_topics(bullet, company, master)
    if topics:
        return "habla de " + ", ".join(f"{t} (eso es de {o})" for t, o in topics)
    return ""


_STOP = set("""a al and con de del el en for from in la las los of on para por the to un una using usando with y que
se sus su its their into e o or as como mediante via""".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _fold(text)) if w not in _STOP and len(w) > 2}


def same_topic(a: str, b: str) -> bool:
    """Dos viñetas del mismo empleo sobre el mismo tema con casi las mismas palabras.

    «Built loan group capture and enrollment flows for Compartamos Banco» y «Processed about 20,000
    users per day in the field enrollment module for Compartamos Banco»: el mismo módulo dos veces.
    Pide tema en común y ≥3 palabras de contenido compartidas, para no castigar que UffPay nombre
    su backoffice en viñetas distintas.
    """
    if not (_topics(a) & _topics(b)):
        return False
    return len(_words(a) & _words(b)) >= 3


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,]", "", n) for n in re.findall(r"\d[\d.,]*\d|\d", text or "")}


def same_fact_any_language(a: str, b: str) -> bool:
    """El mismo hecho en otro idioma: mismo tema y mismas cifras.

    «Reduced inventory time from 5 days to 1 day for 1,100 products» y «Reduje el tiempo de
    inventario de 5 días a 1 día… 1,100 productos»: las palabras no coinciden, el tema y las cifras sí.
    """
    shared = _numbers(a) & _numbers(b)
    return bool(_topics(a) & _topics(b)) and len(shared) >= 2
