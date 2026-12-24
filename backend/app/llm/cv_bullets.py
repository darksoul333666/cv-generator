"""Bullets finales de cada empleo: los del modelo verificados y completados con hechos reales."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from ..compact_master import protected_terms
from ..language_guard import protected_in
from .cv_roles import _norm
from .cv_facts import _focus_line, _is_old, _matches_vacancy, _real_bullets_with_ids
from .fact_ids import job_slug
from .fact_owner import _topics, foreign_reason, same_fact_any_language, same_topic
from .fact_rank import fact_scores
from .cv_claims import (
    _claim_problem,
    _fix_how,
    _job_terms,
    _mentions,
    _metric_values,
    _missing_how,
    _strip_methodology,
    _trim_unbacked_how,
    _unbacked_tokens,
)


def _all_tools(master: dict) -> list[str]:
    tools: set[str] = set()
    for job in master.get("experience") or []:
        tools.update(str(t) for t in job.get("technologies") or [])
        for ach in job.get("achievements") or []:
            if isinstance(ach, dict):
                tools.update(str(t) for t in (ach.get("detail") or {}).get("technologies") or [])
    return sorted(tools)


def _covered_by(fact: str, chosen: list[str], master: dict) -> bool:
    """Un hecho del maestro ya está cubierto si un bullet elegido nombra todas sus tecnologías.

    Compara nombres protegidos (no se traducen), así detecta el duplicado aunque el bullet del
    modelo esté en inglés y el hecho del maestro en español. Pide al menos dos nombres para no
    descartar hechos distintos que comparten una sola tecnología.
    """
    terms = protected_in(fact, protected_terms(master), collapse=False) if master else set()
    if len(terms) < 2:
        return False
    return any(all(t.lower() in bullet.lower() for t in terms) for bullet in chosen)


_STOP = set("""a al and con de del el en for from in la las los of on para por the to un una using usando with y que
se sus su its their into e o or as como mediante via""".split())


def _content_words(text: str) -> set[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", plain) if w not in _STOP and len(w) > 2}


def _near_duplicate(text: str, chosen: list[str]) -> bool:
    """Misma idea con otras palabras: una viñeta contenida en otra (≥60 %) o mismas 5 primeras palabras.

    Segunda defensa del relleno; la primera son los ids de los hechos.
    """
    words = _content_words(text)
    first = re.findall(r"\w+", text.lower())[:5]
    for other in chosen:
        other_words = _content_words(other)
        small = min(len(words), len(other_words))
        if small >= 4 and len(words & other_words) / small >= 0.6:
            return True
        if len(first) == 5 and first == re.findall(r"\w+", other.lower())[:5]:
            return True
    return False


_SPECIALTY_LANES = {"ai", "react", "angular", "react_native"}


def _ensure_lane_fact(source: dict, vacancy: str, chosen: list[str], cited: set[str], cap: int, add) -> None:
    """Si el empleo tiene trabajo del carril de la vacante, al menos una viñeta sale de ahí.

    Caso real (2026-12-14): en el CV de «Desarrollador IA BackEnd», UffPay salió solo con backoffice
    y pagos; la verificación de identidad con Python, InsightFace y Gemini (su hecho de IA) no salió.
    Entra al final si hay lugar; si no, reemplaza la última viñeta sin cifra.
    """
    from .cv_facts import vacancy_lane_for

    lane = vacancy_lane_for(vacancy)
    if lane not in _SPECIALTY_LANES:
        return  # full stack o líder: el trabajo principal del empleo ya es de ese carril
    variant = (source.get("lane_variants") or {}).get(lane) or {}
    facts = [str(f).strip() for f in variant.get("responsibilities") or [] if str(f).strip()]
    if not facts:
        return
    slug = job_slug(source.get("company") or "")
    if any(i.startswith(f"{slug}.{lane}.") for i in cited):
        return
    techs = [str(t) for t in variant.get("technologies") or [] if str(t).strip()]
    shared = {str(t).lower() for job_lane, v in (source.get("lane_variants") or {}).items() if job_lane != lane
              for t in (v or {}).get("technologies") or []}
    own = [t for t in techs if t.lower() not in shared]  # lo que distingue a este carril
    if own and any(_mentions(t, b) for t in own for b in chosen):
        return
    # Una viñeta que ya cuenta ese trabajo con otras palabras («KYC con Python/FastAPI») también vale.
    lane_topics = set().union(*[_topics(f) for f in facts])
    if lane_topics and any(lane_topics & _topics(b) for b in chosen):
        return
    if not own and chosen:
        return
    fact = facts[0].rstrip(" .") + "."
    if len(chosen) >= cap:
        drop = next((k for k in range(len(chosen) - 1, -1, -1) if not re.search(r"\d", chosen[k])), None)
        if drop is None:
            return
        chosen.pop(drop)
    before = len(chosen)
    add(fact, from_master=True)
    if len(chosen) > before:
        cited.add(f"{slug}.{lane}.r0")


def refill_job(
    source: dict,
    bullets: list[str],
    budget: int,
    vacancy: str,
    role: str,
    locale: str,
    master: dict,
    elsewhere: list[str],
) -> list[str]:
    """Hechos del perfil para completar un empleo que quedó corto después de la compuerta.

    La compuerta quita viñetas repetidas o de otra empresa pero no reponía (Applaudo y CyberPuerta,
    22 dic: 12 y 11 viñetas en vez de 13). Entra el siguiente hecho del ranking que no esté ya en
    el CV (en ningún empleo, en ningún idioma). Devuelve solo las viñetas nuevas, en español del
    perfil: el que llama las traduce si el CV va en otro idioma.
    """
    from ..cv_gate import _same_fact

    scores = fact_scores(source, master, vacancy) if vacancy else {}
    entries = _real_bullets_with_ids(source, role, locale, 60)
    entries.sort(key=lambda e: -scores.get(e[0], 0.0))
    present = list(bullets) + list(elsewhere)
    added: list[str] = []
    for fact_id, fact in entries:
        if len(bullets) + len(added) >= budget:
            break
        slug_len = len(fact_id.split(".")[0])
        if ".s" in fact_id[slug_len:]:
            continue
        if _near_duplicate(fact, present) or any(_same_fact(fact, b) or same_fact_any_language(fact, b) for b in present):
            continue
        if _covered_by(fact, present, master):
            continue
        added.append(fact)
        present.append(fact)
    return added


def _bullets_for_job(
    source: dict,
    model_bullets: list[str],
    vacancy: str,
    role: str,
    locale: str,
    *,
    master: Optional[dict] = None,
    vacancy_only: Optional[list[str]] = None,
    rejected: Optional[list[dict]] = None,
    weak: Optional[list[dict]] = None,
    model_ids: Optional[list[set[str]]] = None,
    budget: Optional[int] = None,
    taken: Optional[list[str]] = None,
) -> list[str]:
    """Bullets del modelo que pasan la verificación de hechos; si faltan, hechos del perfil.

    ``model_ids``: ids de los hechos que usa cada bullet del modelo (``fact_ids``). Un bullet cuyos
    hechos ya están en otro no entra, y el relleno nunca usa un hecho que el modelo ya contó.

    Además: si el empleo tiene alcance declarado (equipo, liderazgo, responsabilidad) y ningún
    bullet lo muestra, agrega el hecho de alcance del perfil cuando hay lugar. Un bullet con
    cifra que no dice cómo se logró se conserva, pero se reporta en ``weak``.

    ``taken``: viñetas ya elegidas para empleos más recientes del mismo CV. Un hecho que está en
    varios empleos (las pantallas desde Figma) sale una vez; si el modelo lo repite aquí, se
    descarta y el relleno pone otro hecho propio. Al final se añaden a ``taken`` las elegidas.

    El idioma no se filtra aquí: un bullet en el idioma equivocado se traduce después
    (``_apply_language``), nunca se descarta por idioma.
    """
    from ..cv_gate import _same_fact

    def repeated_elsewhere(text: str) -> bool:
        return any(_same_fact(text, other) for other in (taken or []))

    if budget:
        # Presupuesto por recencia (fact_rank.bullet_budgets). El prompt manda exactamente ``budget``
        # hechos, los mejores para la vacante; si el modelo tira uno, el relleno pone ese mismo hecho
        # (entra en orden de relevancia, y los ya citados no se repiten), hasta completar el presupuesto.
        cap = budget
        floor = budget
    else:
        matched = _matches_vacancy(source, vacancy) and not _is_old(source, master or {})
        cap = 4 if matched else 3
        floor = 3 if matched else 2
    chosen: list[str] = []
    seen: set[str] = set()
    metrics_used: set[str] = set()

    unbacked = _unbacked_tokens(source)
    keep_terms = _job_terms(source, master or {})
    tools = _all_tools(master or {})

    def add(text: str, *, from_master: bool = False) -> None:
        cleaned = " ".join(str(text).split()).strip()
        if not from_master:
            cleaned = _strip_methodology(cleaned, tools)
            trimmed, changed = _trim_unbacked_how(cleaned, unbacked, keep_terms)
            if changed and weak is not None:
                weak.append({"company": source.get("company"), "bullet": cleaned, "how": "", "trimmed": trimmed})
            cleaned = trimmed.rstrip(",;: ")
            if cleaned and not cleaned.endswith("."):
                cleaned += "."
            fixed, how = _fix_how(cleaned, source, locale, tools)
            if how:
                if weak is not None:
                    weak.append({"company": source.get("company"), "bullet": cleaned, "how": how, "fixed": fixed})
                cleaned = fixed
        key = _norm(cleaned)
        if not cleaned or not key or key in seen:
            return
        if not from_master:
            problem = _claim_problem(cleaned, source, master or {}, vacancy_only or [])
            if problem:
                if rejected is not None:
                    rejected.append({"company": source.get("company"), "bullet": cleaned, "reason": problem})
                return
        values = _metric_values(cleaned)
        if from_master and values & metrics_used:
            return  # la cifra ya está en otro bullet (posible duplicado traducido)
        if from_master and _covered_by(cleaned, chosen, master or {}):
            return  # el mismo hecho ya está escrito por el modelo, quizá en otro idioma
        if not from_master and weak is not None:
            how = _missing_how(cleaned, source)
            if how:
                weak.append({"company": source.get("company"), "bullet": cleaned, "how": how})
        seen.add(key)
        metrics_used.update(values)
        chosen.append(cleaned)

    cited: set[str] = set()
    ids_per_bullet = list(model_ids or [])
    for index, bullet in enumerate(model_bullets):
        ids = ids_per_bullet[index] if index < len(ids_per_bullet) else set()
        if ids and ids <= cited:
            continue  # el modelo repitió un hecho que ya está en otro bullet
        alien = foreign_reason(bullet, str(source.get("company") or ""), master or {}, ids)
        if alien:
            # Trabajo de otra empresa escrito en este empleo: no entra; el relleno usa hechos propios.
            if rejected is not None:
                rejected.append({"company": source.get("company"), "bullet": bullet, "reason": alien})
            continue
        if _near_duplicate(bullet, chosen) or repeated_elsewhere(bullet):
            continue  # dos hechos del perfil que dicen lo mismo, o uno ya contado en otro empleo
        twin = next((c for c in chosen if same_topic(bullet, c)), None)
        if twin is not None:
            # El mismo módulo contado dos veces: queda una sola, la que trae cifra. Se decide aquí y
            # no en la compuerta, para que el relleno complete el empleo con otro hecho propio.
            if not (re.search(r"\d", bullet) and not re.search(r"\d", twin)):
                continue
            chosen.remove(twin)
        before = len(chosen)
        add(bullet)
        if len(chosen) > before:
            cited |= ids
        if len(chosen) >= cap:
            break
    if len(chosen) < floor:
        # Relleno en orden de relevancia para la vacante, no en el orden del perfil.
        scores = fact_scores(source, master or {}, vacancy) if vacancy else {}
        entries = _real_bullets_with_ids(source, role, locale, 60)
        entries.sort(key=lambda e: -scores.get(e[0], 0.0))
        for fact_id, fact in entries:
            if fact_id in cited or _near_duplicate(fact, chosen) or repeated_elsewhere(fact):
                continue
            if f".s" in fact_id[len(fact_id.split(".")[0]):]:
                continue  # frases de alcance (equipo, liderazgo): entran solo como responsabilidad escrita
            if any(same_fact_any_language(fact, c) for c in chosen):
                continue  # ya está escrito, quizá en otro idioma
            before = len(chosen)
            add(fact, from_master=True)
            if len(chosen) > before:
                cited.add(fact_id)
            if len(chosen) >= floor:
                break
    _ensure_lane_fact(source, vacancy, chosen, cited, cap, add)
    # El alcance (equipo, liderazgo) ya no se pide ni se avisa: entra solo cuando un hecho del perfil
    # lo dice. Pedirlo aparte daba «Lideré el backoffice en un equipo de 4 personas.» (13 de 13 CVs
    # del 14 dic) y, dentro de la viñeta, «Led a 4-person team building…» (5 de 6 CVs del 15 dic).
    if not chosen:
        fallback = _focus_line(source, role, locale)
        return [fallback] if fallback else []
    if taken is not None:
        taken.extend(chosen[:cap])
    return chosen[:cap]
