"""Qué hechos de cada empleo van al CV de esta vacante, y cuántas viñetas lleva cada empleo.

Hasta el 2026-12-14 el código no ordenaba nada: el modelo recibía todos los hechos de todos los
carriles y el relleno iba en el orden del perfil (logros, alcance, r0, r1…). Resultado medido en
281 CVs: solo el 30 % de las tecnologías que pedía la vacante llegaba a las viñetas, y en una
vacante de IA backend UffPay salía con «equipo de 4 personas», «25 % menos errores de pago» y
«8 s → 3 s», sin el KYC en Python/FastAPI ni los agentes con Claude Code.

Aquí cada hecho recibe puntos por lo que la vacante pide (tecnologías con sus alias, tema de
negocio, palabras de la descripción, carril) y los empleos reciben un presupuesto de viñetas según
su recencia. El prompt manda solo los hechos mejor puntuados, en ese orden; el relleno usa el mismo
orden.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from ..skill_stack import _alias_index, _in_vacancy, _norm as _skill_norm
from .fact_ids import job_slug

# Un framework respalda su plataforma: una vacante que pide Node.js reconoce un hecho con NestJS.
_IMPLIES: dict[str, tuple[str, ...]] = {
    "node.js": ("nestjs", "express", "adonisjs", "node"),
    "python": ("fastapi", "django", "flask", "lambdas en python", "lambda en python"),
    "aws": ("aws", "lambda", "sqs", "s3", "cloudwatch", "cdk", "amplify", "cognito", "sagemaker"),
    "typescript": ("angular", "nestjs", "next.js", "react native"),
    "react": ("next.js", "react 19", "react native"),
    "llm": ("gemini", "openai", "chatbot", "vectoriz", "rag", "agente", "agent", "claude code"),
    "llms": ("gemini", "openai", "chatbot", "vectoriz", "rag", "agente", "agent", "claude code"),
    "rag": ("vectoriz", "pinecone", "chatbot"),
    "bases de datos vectoriales": ("vectoriz", "pinecone"),
    "vector databases": ("vectoriz", "pinecone"),
    "inteligencia artificial": ("gemini", "openai", "insightface", "reconocimiento facial", "chatbot", "agente", "sagemaker"),
    "ai": ("gemini", "openai", "insightface", "chatbot", "agent", "sagemaker"),
    "docker": ("docker",),
}

_STOP = set("""a al algo and ante aqui as at be by cada como con contra de del desde donde e el ella ellos en entre es esa
ese eso esta este esto for from hacia hasta in into la las le lo los mas mediante mi mis muy nos nuestra nuestro o of on
or otra otro para pero por que quien se sin sobre su sus the their this to tu tus un una unas unos using usando via with
y ya you your años year years experiencia experience trabajo work equipo team empresa company cliente client clientes
clients desarrollo development desarrollador developer ingeniero engineer software senior junior puesto role buscamos
looking ofrecemos offer requisitos requirements deseable nice have must plus conocimiento knowledge habilidades skills
nivel level tiempo time dias days horas hours semana week mes month""".split())


@dataclass
class RankedFact:
    id: str
    text: str
    kind: str  # responsibility | achievement | lane | scope
    score: float
    hits: list[str] = field(default_factory=list)
    payload: dict = field(default_factory=dict)  # el logro con sus campos (metric, how…)


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


_SHORT_OK = {"api", "apis", "rest", "sql", "aws", "llm", "llms", "rag", "ia", "ai", "ml", "etl", "kyc", "aml", "ocr", "poo", "oop"}


def _stem(word: str) -> str:
    if word.endswith("s") and word[:-1] in _SHORT_OK:
        return word[:-1]  # apis → api
    if word.startswith("rest"):
        return "rest"  # restful → rest
    return word[:6]


def _stems(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    return {_stem(w) for w in words if (len(w) >= 5 or w in _SHORT_OK) and w not in _STOP}


def vacancy_asks(master: dict, vacancy_text: str) -> list[str]:
    """Tecnologías del inventario del perfil que la vacante menciona (con alias: «Node» cuenta como Node.js)."""
    from ..cv_review import _vacancy_terms

    return _vacancy_terms(master, vacancy_text or "", [])


class _Vacancy:
    """Lo que la vacante pide, precalculado una vez por CV."""

    def __init__(self, master: dict, vacancy_text: str, lane: str = "") -> None:
        from .cv_facts import vacancy_lane_for
        from .fact_owner import _topics

        self.text = vacancy_text or ""
        self.lane = lane or (vacancy_lane_for(self.text) if self.text else "")
        self.aliases = _alias_index(master)
        self.asks = vacancy_asks(master, self.text) if self.text else []
        self.topics = _topics(self.text) if self.text else set()
        self.stems = _stems(self.text) if self.text else set()
        self.empty = not self.text

    def tech_hits(self, fact_text: str) -> list[str]:
        folded = _fold(fact_text)
        normalized = _skill_norm(fact_text)
        hits: list[str] = []
        for term in self.asks:
            if _in_vacancy(term, normalized, self.aliases):
                hits.append(term)
                continue
            implied = _IMPLIES.get(term.lower())
            if implied and any(h in folded for h in implied):
                hits.append(term)
        return hits


def _score(vac: _Vacancy, text: str, kind: str, lane: str, has_metric: bool) -> tuple[float, list[str]]:
    from .fact_owner import _topics

    if vac.empty:
        return 0.0, []
    hits = vac.tech_hits(text)
    score = min(3.0 * len(hits), 9.0)
    topics = _topics(text) & vac.topics
    score += min(2.0 * len(topics), 4.0)
    score += min(0.5 * len(_stems(text) & vac.stems), 2.0)
    if kind == "lane":
        score += 2.0 if lane == vac.lane else -3.0
    if kind == "achievement" and has_metric:
        score += 1.0
    if kind == "scope":
        score -= 2.0
    if len(text.split()) > 35:
        score -= 1.0
    return score, hits + sorted(topics)


def rank_job_facts(job: dict, master: dict, vacancy_text: str, lane: str = "") -> list[RankedFact]:
    """Todos los hechos del empleo (responsabilidades, logros, carril de la vacante, alcance), mejor primero.

    Los ids son los mismos que usa el prompt y el armado del CV (``fact_ids``). Los hechos de otros
    carriles de especialidad no entran: los de React Native no sirven en una vacante de IA.
    """
    vac = _Vacancy(master, vacancy_text, lane)
    slug = job_slug(job.get("company") or "")
    out: list[RankedFact] = []
    for index, ach in enumerate(job.get("achievements") or []):
        if isinstance(ach, dict):
            text = str(ach.get("description") or ach.get("result") or "").strip()
            how = str((ach.get("detail") or {}).get("action") or ach.get("how") or "")
            metric = ach.get("metric")
            has_metric = bool(metric and (not isinstance(metric, dict) or metric.get("value") is not None))
        else:
            text, how, has_metric, ach = str(ach).strip(), "", False, {}
        if not text:
            continue
        score, hits = _score(vac, f"{text} {how}", "achievement", "", has_metric)
        out.append(RankedFact(f"{slug}.a{index}", text, "achievement", score, hits, ach if isinstance(ach, dict) else {}))
    for index, resp in enumerate(job.get("responsibilities") or []):
        text = str(resp or "").strip()
        if len(text) < 25:
            continue
        score, hits = _score(vac, text, "responsibility", "", False)
        out.append(RankedFact(f"{slug}.r{index}", text, "responsibility", score, hits))
    for job_lane, variant in (job.get("lane_variants") or {}).items():
        if vac.lane and job_lane != vac.lane:
            continue
        for index, resp in enumerate((variant or {}).get("responsibilities") or []):
            text = str(resp or "").strip()
            if not text:
                continue
            score, hits = _score(vac, text, "lane", job_lane, False)
            out.append(RankedFact(f"{slug}.{job_lane}.r{index}", text, "lane", score, hits))
    scope = job.get("scope") or {}
    for index, line in enumerate(scope.get("highlights") or []):
        text = str(line or "").strip()
        if len(text) >= 25:
            score, hits = _score(vac, text, "scope", "", False)
            out.append(RankedFact(f"{slug}.s{index}", text, "scope", score, hits))
    # Estable: a igual puntaje, el orden del perfil. Un hecho repetido en la lista principal y en
    # su carril (Lumston: el chatbot está en r3 y en ai.r0) entra una sola vez, con el id del carril.
    out.sort(key=lambda f: (-f.score, 0 if f.kind == "lane" else 1))
    seen: set[str] = set()
    unique: list[RankedFact] = []
    for fact in out:
        key = _fold(fact.text)[:80]
        if key in seen:
            continue
        seen.add(key)
        unique.append(fact)
    return unique


def fact_scores(job: dict, master: dict, vacancy_text: str, lane: str = "") -> dict[str, float]:
    return {f.id: f.score for f in rank_job_facts(job, master, vacancy_text, lane)}


# --- Presupuesto de viñetas -----------------------------------------------------------------------

_BUDGET_BY_RECENCY = (5, 4, 3)  # empleo actual, el anterior, el tercero
_OLD_YEARS = 4


def bullet_budgets(master: dict, vacancy_text: str) -> dict[str, int]:
    """Viñetas por empleo visible (clave: empresa normalizada), según su recencia.

    Actual 5, anterior 4, tercero 3, después 2; un empleo que terminó ``_OLD_YEARS`` o más años
    antes del último terminado lleva 1 (la mejor viñeta). Antes era 3 o 2 plano y la mitad del CV
    eran empleos de 2019–2022 (medido: 48 % de las viñetas).
    """
    from .cv_facts import _is_old, vacancy_lane_for, visible_companies
    from .cv_roles import _company_index, _ordered_keys

    companies = _company_index(master)
    visible = visible_companies(master, vacancy_text, vacancy_lane_for(vacancy_text))
    ordered = _ordered_keys([k for k in companies if k in visible], companies)
    budgets: dict[str, int] = {}
    for position, key in enumerate(ordered):
        source = companies[key]
        if _is_old(source, master, years=_OLD_YEARS):
            budgets[key] = 1
        else:
            budgets[key] = _BUDGET_BY_RECENCY[position] if position < len(_BUDGET_BY_RECENCY) else 2
    return budgets


def budget_for(budgets: Optional[dict[str, int]], company: str, default: int) -> int:
    from .cv_roles import _norm

    if not budgets:
        return default
    return budgets.get(_norm(company), default)
