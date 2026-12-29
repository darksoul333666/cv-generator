"""Hechos del maestro y bullets de respaldo: qué se puede afirmar de cada empleo."""

from __future__ import annotations

import re

from ..locale_util import localize_cv_wording
from .cv_roles import _norm, _role_fit


def _compact_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _norm(text))


def _tech_in_vacancy(tech: str, vacancy: str) -> bool:
    token = _compact_token(tech)
    haystack = _compact_token(vacancy)
    if len(token) < 3 or not haystack:
        return False
    if len(token) <= 4:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", haystack))
    return token in haystack


# Un framework implica su plataforma: quien usó Express.js trabajó con Node.js. Sin esto, una
# vacante que pide «Node.js o similar» no reconocía un empleo hecho con Express.js.
_IMPLIED_PLATFORM = {
    "expressjs": "Node.js",
    "express": "Node.js",
    "nestjs": "Node.js",
    "fastapi": "Python",
    "django": "Python",
    "flask": "Python",
}


def _matches_vacancy(source: dict, vacancy: str) -> bool:
    """¿El empleo tiene que ver con la vacante? Decide cuántas viñetas lleva (3 en vez de 2).

    Cuenta la tecnología escrita tal cual, la plataforma que implica su framework, el puesto, y
    que el empleo tenga trabajo real del carril de la vacante (``lane_variants``): el chatbot con
    documentos vectorizados de Lumston es del carril de IA aunque la vacante no nombre SageMaker.
    """
    for tech in source.get("technologies") or []:
        if _tech_in_vacancy(str(tech), vacancy):
            return True
        implied = _IMPLIED_PLATFORM.get(_compact_token(str(tech)))
        if implied and _tech_in_vacancy(implied, vacancy):
            return True
    if any(_role_fit(str(role), vacancy) > 0 for role in (source.get("positions") or [])):
        return True
    variants = source.get("lane_variants") or {}
    return bool(variants) and vacancy_lane_for(vacancy) in variants


def _end_year(job: dict) -> int:
    """Año en que terminó el empleo (el actual cuenta como este año). 0 si no se sabe."""
    if job.get("current"):
        return 9999
    raw = str(job.get("end_date") or job.get("dates") or "")
    if re.search(r"actualidad|present|actual", raw, re.I):
        return 9999
    years = re.findall(r"(?:19|20)\d{2}", raw)
    return int(years[-1]) if years else 0


def _is_old(job: dict, master: dict, years: int = 5) -> bool:
    """Terminó hace ``years`` años o más respecto al empleo más reciente: lleva menos viñetas.

    Caso real (2026-12-14): Nano Degree (2021) y Centro Tecnológico Zongolica salían con 3 viñetas
    mientras Lumston o Monkey Cave salían con 2.
    """
    # El año de referencia es el del empleo terminado más reciente (no la fecha de hoy: así el
    # resultado no cambia solo con el calendario).
    latest = max((y for y in (_end_year(j) for j in master.get("experience") or []) if 0 < y < 9999), default=0)
    end = _end_year(job)
    return bool(latest and end and end != 9999 and latest - end >= years)


def _anchor_ym(companies: dict[str, dict]) -> str:
    anchor = ""
    for source in companies.values():
        stamp = str(source.get("start_date") or "") if source.get("current") else str(
            source.get("end_date") or source.get("start_date") or ""
        )
        if stamp > anchor:
            anchor = stamp
    return anchor


def _years_before(ym: str, years: int) -> str:
    if len(ym) < 7 or ym[4] != "-":
        return "0000-00"
    return f"{int(ym[:4]) - years:04d}{ym[4:7]}"


def _is_stale(source: dict, cutoff: str) -> bool:
    if source.get("current") or source.get("dates_verified") is False:
        return False
    end = str(source.get("end_date") or source.get("start_date") or "")
    return bool(end) and end < cutoff


def vacancy_heading(vacancy_text: str) -> str:
    """El título de la vacante: su primera línea, si parece un título (corta y sin punto final)."""
    for line in (vacancy_text or "").splitlines():
        line = line.strip()
        if not line or re.match(r"^(url|empresa|company|ubicaci[oó]n|location)\s*:", line, re.I):
            continue
        if len(line) <= 120 and not line.endswith((".", ":")) and len(line.split()) <= 14:
            return line
        return ""
    return ""


def visible_companies(master: dict, vacancy_text: str, lane: str) -> set[str]:
    """Empresas (normalizadas) que salen en el CV de esta vacante. Se decide ANTES de llamar al modelo.

    El prompt solo lleva estos empleos y el armado del CV solo muestra estos: si el modelo veía un
    empleo que luego se escondía (Grainchain fuera del carril Angular), lo citaba en el resumen o
    repetía su métrica en otro empleo.
    """
    from .cv_roles import _company_index

    companies = _company_index(master)
    allowed = {_norm(c) for c in (master.get("allowed_companies") or companies.keys())}
    personal = {_norm(n) for n in (master.get("personal_products_not_employment") or [])}
    cutoff = _years_before(_anchor_ym(companies), 6)
    visible: set[str] = set()
    for key, source in companies.items():
        if key in personal or key not in allowed:
            continue
        only = source.get("show_only_for_lanes") or []
        if only and lane not in only:
            continue
        if _is_stale(source, cutoff) and not _matches_vacancy(source, vacancy_text):
            continue
        visible.add(key)
    return visible


def vacancy_lane_for(vacancy_text: str, target_role: str = "") -> str:
    from ..title_policy import vacancy_lane

    return vacancy_lane(vacancy_heading(vacancy_text) or target_role, vacancy_text)


def _metric_label(source: dict) -> str:
    for ach in source.get("achievements") or []:
        if not isinstance(ach, dict):
            continue
        metric = ach.get("metric") or {}
        if metric.get("value") is None:
            continue
        unit = str(metric.get("unit") or "")
        value = metric.get("value")
        if unit.lower() in {"percent", "%"}:
            return f"{value}%"
        return f"{value} {unit}".strip()
    return ""


def _achievement_metric(ach: dict) -> str:
    metric = ach.get("metric") or {}
    value = metric.get("value")
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    unit = str(metric.get("unit") or "")
    if unit.lower() in {"percent", "%"}:
        return f"{value}%"
    return f"{value} {unit}".strip()


def _tech_names(source: dict, limit: int = 4) -> list[str]:
    names: list[str] = []
    for raw in source.get("technologies") or []:
        name = str(raw).strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= limit:
            break
    return names


_NOTE_RE = re.compile(
    r"\s*\([^)]*(?:cv hist[oó]rico|knowledge_base|seg[uú]n)[^)]*\)",
    re.IGNORECASE,
)


def _clean_fact(text: str) -> str:
    cleaned = _NOTE_RE.sub("", text or "")
    return " ".join(cleaned.split()).strip(" .;")


def _lower_first(text: str) -> str:
    if len(text) > 1 and text[1].isupper():
        return text  # sigla o nombre propio («UX», «Sentry»)
    return text[:1].lower() + text[1:]


_CHANGE_VERB = re.compile(
    r"^(Aument[eé]|Increment[eé]|Reduje|Disminu[ií]|Mejor[eé]|Aceler[eé]|Recort[eé]|Baj[eé]|Sub[ií]|Optimic[eé])\s+",
    re.IGNORECASE,
)


def _fact_sentences(source: dict) -> list[str]:
    return [text for _id, text in _fact_entries(source)]


def _fact_entries(source: dict) -> list[tuple[str, str]]:
    """Hechos del perfil con su id: logros con su cómo y su cifra, un hecho de alcance y responsabilidades.

    Cada logro lleva solo su propia cifra (antes se le pegaba la primera cifra del empleo a
    cualquier logro sin cifra). Los ids son los mismos que ve el modelo en el prompt (``fact_ids``).
    """
    from .fact_ids import job_slug

    slug = job_slug(source.get("company") or "")
    sentences: list[tuple[str, str]] = []
    for index, ach in enumerate(source.get("achievements") or []):
        if isinstance(ach, dict):
            desc = _clean_fact(str(ach.get("description") or ""))
            own_metric = _achievement_metric(ach)
            detail = ach.get("detail") or {}
        else:
            desc, own_metric, detail = _clean_fact(str(ach)), "", {}
        # Un logro corto con cifra sigue siendo un hecho; sin cifra, < 25 caracteres no aporta.
        if len(desc) < (3 if own_metric else 25):
            continue
        action = str(detail.get("action") or "").strip()
        # La cifra va dentro de la frase («Aumenté en 25% las actividades…»), no pegada al final
        # entre paréntesis. Solo si la frase no la dice ya (p. ej. «20,000 usuarios»).
        number = re.sub(r"\D", "", own_metric.split(" ")[0]) if own_metric else ""
        before_after = re.search(r"\bde\s+\d+(?:[.,]\d+)?\s*\w*\s+a\s+\d", desc)
        # «25 %» (con el espacio del español) es la misma cifra que «25%»: no se teje dos veces.
        says_metric = own_metric and re.sub(r"\s+%", "%", own_metric) in re.sub(r"\s+%", "%", desc)
        if own_metric and not says_metric and not before_after and not (
            number and not own_metric.endswith("%") and number in re.sub(r"[,.\s]", "", desc)
        ):
            verb = _CHANGE_VERB.match(desc) if own_metric.endswith("%") else None
            desc = f"{verb.group(1)} en {own_metric} {desc[verb.end():]}" if verb else f"{desc} ({own_metric})"
        if action and not (_how_stems(detail) & {w[:5] for w in re.findall(r"[a-z0-9]+", _plain(desc)) if len(w) >= 4}):
            desc = f"{desc} mediante {_lower_first(action)}"
        sentences.append((f"{slug}.a{index}", desc))
    scope = _scope_lines(source)
    if scope:
        sentences.append((f"{slug}.s0", scope[0]))
    for index, resp in enumerate(source.get("responsibilities") or []):
        desc = _clean_fact(str(resp))
        if len(desc) >= 25:
            sentences.append((f"{slug}.r{index}", desc))
    # Un highlight corto («Desarrollo Angular») no es una viñeta: mismo mínimo que una responsabilidad.
    sentences.extend((f"{slug}.s{i}", line) for i, line in enumerate(scope[1:], start=1) if len(line) >= 25)
    return sentences


def _focus_line(source: dict, role: str, locale: str) -> str:
    """Respaldo si el empleo no tiene ninguna frase en el perfil: solo el stack declarado.

    No inventa logros («Shipped production features…») ni pega una métrica sin su contexto.
    Vacío si el empleo tampoco tiene tecnologías.
    """
    techs = _tech_names(source)
    if not techs:
        return ""
    label = "Tecnologías" if locale == "es" else "Technologies"
    return f"{label}: {', '.join(techs)}."


def _usable_facts(source: dict, locale: str) -> list[str]:
    """Todos los hechos del perfil. El idioma lo resuelve el paso de traducción, no un filtro."""
    return _fact_sentences(source)


def _role_names_single_tech(source: dict, role: str) -> str:
    techs = _tech_names(source, 2)
    if len(techs) == 1 and _norm(techs[0]) in _norm(role):
        return techs[0]
    return ""


def _real_bullets_with_ids(source: dict, role: str, locale: str, limit: int) -> list[tuple[str, str]]:
    """Como ``_real_bullets``, con el id de cada hecho."""
    texts = _real_bullets(source, role, locale, limit)
    ids = [fact_id for fact_id, _text in _fact_entries(source)][: len(texts)]
    return list(zip(ids, texts))


def _real_bullets(source: dict, role: str, locale: str, limit: int) -> list[str]:
    """Un bullet por hecho del perfil. No funde varias responsabilidades en una frase.

    Solo añade «con <tecnología>» cuando el empleo declara una única tecnología y el cargo la
    nombra (Ionic Developer → Ionic): ahí no es una inferencia.
    """
    facts = _usable_facts(source, locale)
    if not facts:
        return []
    single = _role_names_single_tech(source, role)
    out: list[str] = []
    for index, fact in enumerate(facts):
        line = fact
        if index == 0 and single and _norm(single) not in _norm(line):
            line = f"{line} con {single}" if locale == "es" else f"{line} with {single}"
        out.append(localize_cv_wording(line.rstrip(".") + ".", locale))
        if len(out) >= limit:
            break
    return out


# --- Palabras del «cómo» de un logro ----------------------------------------------------------

_HOW_STOPWORDS = {"como", "para", "mediante", "entre", "sobre", "with", "using", "through", "from", "into"}


def _plain(text: str) -> str:
    import unicodedata

    nfkd = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _how_stems(detail: dict) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _plain(" ".join([str(detail.get("action") or "")] + list(detail.get("technologies") or []))))
    return {w[:5] for w in words if len(w) >= 4 and w not in _HOW_STOPWORDS}


# --- Alcance del cargo (equipo, responsabilidad, liderazgo) -----------------------------------

_SCOPE_STEMS = (
    "equipo", "team", "lider", "lead", "mentor", "code review", "arquitect", "architect",
    "responsable", "owner", "punta a punta", "end-to-end", "end to end", "decisi", "estandar",
    "standard", "calidad", "quality", "personas", "people", "developers", "desarrolladores",
)


def _shows_scope(text: str) -> bool:
    plain = _plain(text)
    return any(stem in plain for stem in _SCOPE_STEMS)


def _scope_lines(source: dict) -> list[str]:
    scope = source.get("scope") or {}
    highlights = [str(h).strip() for h in scope.get("highlights") or [] if str(h).strip()]
    if not highlights:
        return []
    team = scope.get("team_size")
    first = highlights[0]
    if team not in (None, "") and str(team) not in first:
        first = f"{first} en un equipo de {team} personas"
    return [first, *highlights[1:]]
