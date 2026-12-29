"""Qué hechos de cada empleo van al CV de esta vacante, y cuántas viñetas lleva cada empleo.

Hasta el 2026-12-14 el código no ordenaba nada: el modelo recibía todos los hechos de todos los
carriles y el relleno iba en el orden del perfil (logros, alcance, r0, r1…). Resultado medido en
281 CVs: solo el 30 % de las tecnologías que pedía la vacante llegaba a las viñetas, y en una
vacante de IA backend UffPay salía con «equipo de 4 personas», «25 % menos errores de pago» y
«8 s → 3 s», sin el KYC en Python/FastAPI ni los agentes con Claude Code.

Aquí cada hecho recibe puntos por lo que la vacante pide (tecnologías con sus alias, tema de
negocio, palabras de la descripción) y los empleos reciben un presupuesto de viñetas según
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
    "javascript": ("javascript", "typescript", "node", "react", "angular", "next.js"),
    "sql": ("postgresql", "postgres", "mysql", "sql"),
    "git": ("git", "github", "pull request"),
    "github": ("github",),
    "ai agents": ("agente", "agent", "claude code"),
    "agentes de ia": ("agente", "agent", "claude code"),
    "serverless": ("lambda", "serverless"),
    "agile": ("sprint", "scrum", "agil", "safe"),
    "scrum": ("sprint", "scrum"),
    "html5": ("css", "scss", "tailwind", "figma", "html"),
    "css3": ("css", "scss", "tailwind", "figma"),
    "design patterns": ("patrones", "patterns", "arquitectura limpia", "clean architecture"),
    "patrones de diseño": ("patrones", "patterns", "arquitectura limpia", "clean architecture"),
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
    strength: str = "delivery"  # result | delivery | process (fact_kind)


# --- Tipo de hecho: qué vale por sí mismo, antes de ver la vacante ---------------------------------
#
# Hasta el 2026-12-22 el puntaje era solo «cuántas palabras de la vacante contiene»: «Probé las APIs
# con Postman» y «Automaticé la conciliación diaria con el procesador de tarjetas» valían lo mismo, y
# si la vacante decía Postman ganaba el primero (medido: 19 viñetas de herramienta en 17 CVs, 14 en
# el empleo actual). Tres tipos:
#   result   — logro con cifra o cambio medible: siempre suma puntos extra.
#   delivery — construí, lideré, diseñé algo: lo normal.
#   process  — usé X, probé con Y, trabajé por sprints: va al final; entra solo si sobra lugar o si
#              el puesto es sobre esa herramienta (la vacante la nombra en el título).
#   overview — describe el puesto entero («Diseñé, desarrollé y desplegué la app X (stack)»): nombra
#              cuatro tecnologías y por eso ganaba en cualquier vacante (Nano Degree, 15 de 17 CVs).
#              Con la línea de descripción del empleo (``cv_context``) ya está dicho: va después de
#              los hechos específicos, antes que los de proceso.
# El tipo se infiere del texto; el perfil puede fijarlo por hecho en ``factKinds`` (texto → tipo).

FACT_KINDS = ("result", "delivery", "process", "overview")

_PROCESS_START = re.compile(
    r"^(?:us[eéo]|utilic[eé]|uso de|trabaj[eé] (?:por sprints|con metodolog|en un agile|en sprints)|prob[eé]|"
    r"document[eé]|acompa[nñ][eé]|mentore[eé]|revis[eé] (?:pull|el c[oó]digo|c[oó]digo)|hice (?:code )?revis|"
    r"entregu[eé] el trabajo en github|particip[eé] en (?:sprints|ceremonias|dailys))"
)
_DELIVERY_START = re.compile(
    r"^(?:constru|desarroll|implement|dise[nñ]|lider|propuse|automatic|defin|integr|migr|public|cre[eé]|"
    r"elimin|reduj|aument|optimic|digitalic|instrument|internacionalic|configur|escrib|apliqu|fui |"
    r"mejor[eé]|entregu[eé] (?!el trabajo en github)|refactoric|dirig)"
)
_TOOL_WORDS = re.compile(
    r"\b(?:claude code|cursor|codeium|copilot|postman|trello|jira|clickup|notion|slack|swagger)\b"
)


def fact_kind(text: str, has_metric: bool = False, override: Optional[str] = None) -> str:
    """result | delivery | process. ``override`` (de ``factKinds`` del perfil) manda si es válido."""
    if override in FACT_KINDS:
        return override
    if has_metric:
        return "result"
    folded = _fold(text).strip()
    if _PROCESS_START.match(folded):
        return "process"
    if _TOOL_WORDS.search(folded) and not _DELIVERY_START.match(folded):
        return "process"
    return "delivery"


_STRENGTH_BONUS = {"result": 3.0, "delivery": 0.0, "process": -2.0, "overview": 0.0}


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
        # Lo que el puesto ES (su título): ahí una herramienta deja de ser accesoria («AI-Native
        # Developer» sí quiere oír de Claude Code; «Senior Backend» no quiere oír de Postman).
        heading = self.text.strip().split("\n", 1)[0][:160] if self.text else ""
        self.core = set(vacancy_asks(master, heading)) if heading else set()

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


def _score(vac: _Vacancy, text: str, kind: str, has_metric: bool) -> tuple[float, list[str]]:
    """Puntos por lo que la vacante pide. Estar en el carril de la vacante no suma.

    Hasta el 2026-12-24 un hecho del carril sumaba 2. Ya no entran los hechos de otros carriles, y el
    carril duplica la lista principal (Lumston 25 de 25, Monkey Cave 14 de 14, Nano Degree 12 de 12),
    así que el +2 iba a toda responsabilidad y a ningún logro: un logro con cifra (+4) le ganaba a una
    responsabilidad del carril por 2 y perdía con un solo stem más. Medido en 90 vacantes: cambiaba lo
    elegido en 40 de 368 empleos×vacante, y lo que metía era lo flojo del carril (plantillas de correo,
    pantallas desde Figma, la certificación de Stripe en un puesto de QA) sobre el KYC en Python, la
    seguridad con Cognito y mTLS o «5 días → 1 día» en Nano Degree.
    """
    from .fact_owner import _topics

    if vac.empty:
        return 0.0, []
    hits = vac.tech_hits(text)
    score = min(3.0 * len(hits), 9.0)
    topics = _topics(text) & vac.topics
    score += min(2.0 * len(topics), 4.0)
    score += min(0.5 * len(_stems(text) & vac.stems), 2.0)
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
    overrides = {str(k).strip(): v for k, v in (job.get("fact_kinds") or {}).items()}
    context = str(job.get("cv_context") or "").strip()
    out: list[RankedFact] = []

    def push(fact: RankedFact, has_metric: bool = False) -> None:
        from ..cv_gate import _same_fact

        kind = fact_kind(fact.text, has_metric, overrides.get(fact.text))
        if kind == "delivery" and context and _same_fact(fact.text, context):
            kind = "overview"  # repite la línea de descripción del empleo
        fact.strength = kind
        fact.score += _STRENGTH_BONUS[fact.strength]
        out.append(fact)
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
        score, hits = _score(vac, f"{text} {how}", "achievement", has_metric)
        push(RankedFact(f"{slug}.a{index}", text, "achievement", score, hits, ach if isinstance(ach, dict) else {}), has_metric)
    for index, resp in enumerate(job.get("responsibilities") or []):
        text = str(resp or "").strip()
        if len(text) < 25:
            continue
        score, hits = _score(vac, text, "responsibility", False)
        push(RankedFact(f"{slug}.r{index}", text, "responsibility", score, hits))
    for job_lane, variant in (job.get("lane_variants") or {}).items():
        if vac.lane and job_lane != vac.lane:
            continue
        for index, resp in enumerate((variant or {}).get("responsibilities") or []):
            text = str(resp or "").strip()
            if not text:
                continue
            score, hits = _score(vac, text, "lane", False)
            push(RankedFact(f"{slug}.{job_lane}.r{index}", text, "lane", score, hits))
    scope = job.get("scope") or {}
    for index, line in enumerate(scope.get("highlights") or []):
        text = str(line or "").strip()
        if len(text) >= 25:
            score, hits = _score(vac, text, "scope", False)
            push(RankedFact(f"{slug}.s{index}", text, "scope", score, hits))
    # Estable: a igual puntaje, el orden del perfil, y el carril antes que la lista principal. Un hecho
    # repetido en la lista principal y en su carril (Lumston: el chatbot está en r3 y en ai.r0) entra
    # una sola vez, con el id del carril.
    out.sort(key=lambda f: (-f.score, 0 if f.kind == "lane" else 1))
    seen: set[str] = set()
    unique: list[RankedFact] = []
    for fact in out:
        key = _fold(fact.text)[:80]
        if key in seen:
            continue
        seen.add(key)
        unique.append(fact)
    # Un hecho de proceso va al final, salvo que el puesto sea sobre esa herramienta (está en el
    # título de la vacante): entonces compite como cualquier otro.
    main: list[RankedFact] = []
    overview: list[RankedFact] = []
    tools: list[RankedFact] = []
    for fact in unique:
        if fact.strength == "process" and vac.core and set(fact.hits) & vac.core:
            fact.score -= _STRENGTH_BONUS["process"]  # es el trabajo, no un accesorio: compite sin castigo
            main.append(fact)
        elif fact.strength == "process":
            tools.append(fact)
        elif fact.strength == "overview" and context:
            overview.append(fact)  # sin línea de descripción, el hecho que describe el puesto compite normal
        else:
            main.append(fact)
    main.sort(key=lambda f: (-f.score, 0 if f.kind == "lane" else 1))
    return _result_second(_cover_first(main)) + overview + tools


def _result_second(facts: list[RankedFact]) -> list[RankedFact]:
    """El mejor logro con cifra del empleo va, como tarde, en segundo lugar.

    Un hecho con dos o tres tecnologías pedidas (6–9 puntos) le gana siempre a un resultado con una
    (3 + 4), así que el empleo actual salía sin ninguna cifra: 19 de 31 CVs del 21 al 28 dic, y 65
    de 130 empleos. El presupuesto mínimo es 2, luego en segundo lugar entra en todos los empleos.
    El primero sigue siendo el hecho más relevante para la vacante.
    """
    best = next((f for f in facts if f.strength == "result"), None)
    if best is None or facts.index(best) <= 1:
        return facts
    rest = [f for f in facts if f is not best]
    return rest[:1] + [best] + rest[1:]


def _cover_first(facts: list[RankedFact]) -> list[RankedFact]:
    """Primero los hechos que suman algo pedido que ningún hecho anterior cubre, por puntaje; después el resto.

    Sin esto, un empleo con cinco hechos de NestJS dejaba fuera el único que dice «Scrum» o «code
    reviews» aunque la vacante los pidiera (medido: 10 de 57 vacantes fullstack).
    """
    covered: set[str] = set()
    first: list[RankedFact] = []
    rest = list(facts)
    while True:
        pick = next((f for f in rest if set(f.hits) - covered), None)
        if pick is None:
            break
        first.append(pick)
        rest.remove(pick)
        covered |= set(pick.hits)
    return first + rest


def fact_scores(job: dict, master: dict, vacancy_text: str, lane: str = "") -> dict[str, float]:
    """Valor por id para ordenar el relleno: el orden del ranking (los de proceso quedan al final)."""
    ranked = rank_job_facts(job, master, vacancy_text, lane)
    return {f.id: float(len(ranked) - i) for i, f in enumerate(ranked)}


# --- Presupuesto de viñetas -----------------------------------------------------------------------

_BUDGET_BY_RECENCY = (5, 4, 3)  # empleo actual, el anterior, el tercero
_OLD_YEARS = 4
_OLD_BUDGET = 2  # era 1 cuando Zongolica y Nano Degree pesaban más que Lumston; Zongolica ya no existe (22 dic)


def bullet_budgets(master: dict, vacancy_text: str) -> dict[str, int]:
    """Viñetas por empleo visible (clave: empresa normalizada), según su recencia.

    Actual 5, anterior 4, tercero 3, después 2; un empleo que terminó ``_OLD_YEARS`` o más años
    antes del último terminado lleva ``_OLD_BUDGET`` (las dos mejores: el logro con cifra y una
    entrega). Antes era 3 o 2 plano y la mitad del CV eran empleos de 2019–2022 (medido: 48 % de
    las viñetas); luego 1, y Nano Degree (16 meses, 12 hechos) salía con una línea genérica en 15
    de 17 CVs (23 dic).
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
            budgets[key] = _OLD_BUDGET
        else:
            budgets[key] = _BUDGET_BY_RECENCY[position] if position < len(_BUDGET_BY_RECENCY) else 2
    return budgets


def budget_for(budgets: Optional[dict[str, int]], company: str, default: int) -> int:
    from .cv_roles import _norm

    if not budgets:
        return default
    return budgets.get(_norm(company), default)
