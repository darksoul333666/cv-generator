"""Evaluación de una vacante contra el perfil ANTES de generar el CV (modo sombra).

Regla central: **el LLM extrae, el código decide**.

1. Prefiltro determinista (sin LLM): texto insuficiente o un título que solo pide Java/C#/.NET
   sin mencionar ninguna tecnología tuya.
2. Extracción: el LLM devuelve hechos estructurados (modalidad, alcance remoto, inglés,
   tecnologías obligatorias con alternativas, responsabilidades…), cada uno con una cita.
3. Verificación: cada cita debe existir en el texto de la vacante. Una cita que no aparece
   invalida ese hecho: queda como ``unspecified`` y se registra. Una tecnología o alternativa
   que no aparece en el texto se descarta. Ningún rechazo se apoya en una cita no verificada.
4. Filtros duros (G1–G5) y ``vacancy_fit_score`` (0–100) con pesos fijos y versionados.

El resultado nunca bloquea nada: en modo sombra solo se guarda para compararlo después.
El ``match_percent`` que calcula el LLM al generar el CV no se usa aquí.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Iterable, List, Optional

from pydantic import BaseModel, Field

# fit-v1: primera corrida real. fit-v2: requisitos sin nivel cuentan, nombres compuestos,
# conceptos genéricos, CSS3≈CSS, rol deducido del título. Ver informe del modo sombra.
# fit-v3: G5 ambiguo («TS and Python») → UNKNOWN; modalidad respaldada por la cita; «ES6+».
# fit-v4: «Amazon S3» ya no se confunde con «Amazon SageMaker»; servicio AWS no usado = 0.5.
# fit-v5: calibrado con 21 etiquetas. El nivel de inglés lo decide la cita (fluent/fluido/C1
# rechazan aunque el LLM diga B2); «APIs»/«servicios REST» ≈ REST APIs; talent pools → REVIEW;
# el perfil también lee projects[].platforms (Android, iOS, macOS).
# fit-v6: Python pasa a tecnología profesional (decisión del usuario, 2026-11-12). Django, Flask y
# FastAPI ya no rechazan por filtro: si no están en el perfil solo restan puntaje.
# fit-v7: medido con 55 vacantes nuevas etiquetadas a ciegas. Los fundamentos de lo que dominas
# cuentan (hooks, reactive forms, interceptors, AJAX, Git…); se ignoran versiones («v6+», «16 o
# superior»); «Angular Signals» incluye tu «Signals»; híbrido en todo CDMX y Estado de México;
# una vacante en español que no menciona inglés no lo pide (no es un dato dudoso).
# fit-v8: estabilidad entre re-extracciones (47/55 → 51/55). La línea de inglés se busca en el texto
# sin depender del LLM («Excellent English communication skills» rechaza, decisión del usuario);
# «(deseable)», «nice to have», «plus» en la cita no son obligatorios; más fundamentos de
# Angular/React (decorators, DI, routing, services, components, lifecycle, props, state).
# fit-v9: los puntajes cerca del umbral (80 a 86.9) van a REVIEW: el LLM los mueve 3-8 puntos
# entre lecturas y no son una decisión estable (decisión del usuario, 2026-11-13).
# fit-v10: en «X (Y)» cuenta X o cualquiera de Y («Sass (SCSS)», «Frameworks (React, Vue)»).
# fit-v11: fundamentos de Linux (Ubuntu, bash…), «AI-assisted coding» ≈ Cursor/Claude Code, Electron.
# fit-v14: seis carriles. Backend con Node o FastAPI; fuera Ionic, Vue sin React/Angular y Full Stack con
# stack ajeno (.NET, Java, PHP…).
# fit-v13: G6_carril también rechaza «Head de…», «Directora», «Jefa» (antes solo «Head of»).
# fit-v12: G6_carril. Solo cuatro carriles: frontend, fullstack (Node o Python), móvil (React Native,
# Ionic), IA de producto y backend Node (NestJS, AdonisJS; respaldado por UffPay). Liderazgo
# (Staff, Principal, Manager), plataforma/infra, datos/ML/QA y otros stacks (Java, .NET,
# PHP/Laravel, Go, backend puro en Python…) se rechazan (decisión del usuario, 2026-11-24).
SCORING_VERSION = "fit-v14"
# Versión del prompt de extracción. Cambiarla obliga a volver a llamar al LLM; cambiar solo
# SCORING_VERSION permite re-puntuar con la extracción guardada, sin LLM.
EXTRACTOR_VERSION = "ext-v2"
THRESHOLD = 85.0
# Franja dudosa [BORDERLINE_LOW, BORDERLINE_HIGH): ni se admite ni se rechaza sola.
BORDERLINE_LOW = 80.0
BORDERLINE_HIGH = 87.0
# Con 0.6 una vacante de dos líneas (sin inglés, años ni modalidad) se admitía solo con puntos
# neutros. 0.8 admite como mucho dos componentes desconocidos; con más, pasa a REVIEW.
MIN_CONFIDENCE = 0.8
MIN_TEXT_CHARS = 80
MAX_QUOTE_FAILURE_RATIO = 0.3

DECISION_ADMITTED = "ADMITTED"
DECISION_REVIEW = "REVIEW"
DECISION_REJECTED_GATE = "REJECTED_GATE"
DECISION_REJECTED_SCORE = "REJECTED_SCORE"
DECISION_INSUFFICIENT = "INSUFFICIENT_TEXT"
DECISION_ERROR = "ERROR"

WEIGHTS = {"T": 45, "R1": 10, "R2": 10, "L": 10, "M": 10, "D": 10, "N": 5}

# Zona metropolitana de CDMX: lista PROVISIONAL (decisión pendiente del usuario).
DEFAULT_HYBRID_PLACES = [
    "ciudad de mexico", "cdmx", "mexico city", "distrito federal",
    "naucalpan", "tlalnepantla", "ecatepec", "nezahualcoyotl", "huixquilucan", "interlomas",
    "cuautitlan izcalli", "cuautitlan", "atizapan", "coacalco", "tultitlan", "tecamac",
    "chimalhuacan", "nicolas romero", "ixtapaluca", "chalco", "valle de chalco", "texcoco",
    "la paz", "tultepec", "zumpango", "melchor ocampo", "teoloyucan", "huehuetoca",
    "veracruz", "boca del rio", "puebla", "xalapa", "jalapa",
    # fit-v7: cualquier lugar de CDMX y del Estado de México (decisión del usuario).
    "estado de mexico", "edomex", "edo. mex", "edo mex", "toluca", "metepec", "lerma",
    "alvaro obregon", "azcapotzalco", "benito juarez", "coyoacan", "cuajimalpa", "cuauhtemoc",
    "gustavo a. madero", "gustavo a madero", "iztacalco", "iztapalapa", "magdalena contreras",
    "miguel hidalgo", "milpa alta", "tlahuac", "tlalpan", "venustiano carranza", "xochimilco",
    "santa fe", "polanco", "reforma", "insurgentes", "condesa", "roma norte", "roma sur", "del valle",
    "napoles", "lomas de chapultepec", "anzures", "granada", "nuevo polanco", "periferico sur", "pedregal",
]

# Familias de tecnologías que el usuario NO domina profesionalmente. Python salió de la lista en
# fit-v6; su familia se conserva para poder volver a declararla en master["evaluationPolicy"].
NON_PROFESSIONAL_FAMILIES: dict[str, list[str]] = {
    "Java": ["Java", "Spring", "Spring Boot", "Java EE", "J2EE", "Jakarta EE", "Hibernate"],
    "C#": ["C#", "CSharp", "C Sharp"],
    ".NET": [".NET", "dotnet", ".NET Core", "ASP.NET", "ASP.NET Core", "ASP.NET MVC",
             "Entity Framework", "EF Core", "Blazor", "VB.NET"],
    "Python": ["Python", "Django", "Flask", "FastAPI"],
}

DEFAULT_POLICY: dict[str, Any] = {
    "nonProfessionalTechs": ["Java", "C#", ".NET"],
    # Si la frase que pide una tecnología no profesional también nombra una de estas, el «y/o»
    # es ambiguo («TypeScript and Java», «Java, Node… or similar»): G5 queda UNKNOWN, no REJECT.
    "coreTechs": ["JavaScript", "TypeScript", "React", "Angular", "Node.js", "NestJS", "Next.js"],
    "hybridAllowedPlaces": DEFAULT_HYBRID_PLACES,
    "hybridAllowedPlacesStatus": "provisional",
}

_ENGLISH_REJECT = {"advanced", "fluent", "bilingual", "C1", "C2"}

# El LLM tiende a bajar el nivel («Fluent… B2 or higher» → B2, «conversacional fluido» → B1).
# Si la cita verificada contiene una de estas palabras, la cita manda sobre el nivel elegido.
_ENG_HIGH = re.compile(r"\b(?:fluent|fluency|fluid[oa]|fluidez|bilingu[ae]l?|bilingue|nativ[oe]|native|c1|c2|"
                       r"excellent|excelente)\b")
_ENG_ADVANCED = re.compile(r"\b(?:advanced|avanzad[oa])\b")
# «intermedio/avanzado», «B2 o avanzado»: hay una cota baja aceptable, no se escala.
_ENG_LOWER = re.compile(r"\b(?:intermedi[oa]|intermediate|basic[oa]?|basico|b1|b2)\b")
_ENG_NEGATED = re.compile(r"\bno (?:es |se )?(?:necesari|requerid|indispensable|obligatori)|\bnot (?:required|necessary)")
# fit-v8: el LLM a veces omite la línea de inglés; se busca en el texto completo de forma determinista.
_ENG_LINE = re.compile(r"(?:excellent|fluent|advanced|strong|native|proficient)[^.\n]{0,40}\benglish\b|"
                       r"\benglish\b[^.\n]{0,30}(?:fluent|fluency|advanced|c1|c2|native)|"
                       r"ingles[^.\n]{0,25}(?:avanzado|fluido|bilingue|c1|c2)|(?:avanzado|fluido)[^.\n]{0,15}ingles")
# fit-v8: «(deseable)», «nice to have», «plus» en la cita: el requisito no es obligatorio aunque el LLM diga lo contrario.
_NICE = re.compile(r"deseable|nice to have|nice-to-have|\bplus\b|preferred|preferible|valorable|bonus|ideally|idealmente")


def english_line_in_text(vacancy_text: str) -> Optional[dict[str, Any]]:
    """Primera línea del texto que exige inglés alto (no negada), como requisito verificado."""
    for line in vacancy_text.splitlines():
        f = _fold(line)
        if _ENG_LINE.search(f) and not _ENG_NEGATED.search(f):
            return {"value": "fluent", "quote": line.strip()[:200], "status": "verified",
                    "requirement": "nice" if _NICE.search(f) else "mandatory", "from": "texto"}
    return None


def english_level_from_quote(llm_level: str, quote: str) -> tuple[str, Optional[str]]:
    """Corrige el nivel de inglés con la propia cita. Devuelve (nivel, motivo del cambio o None)."""
    q = _fold(quote)
    if _ENG_NEGATED.search(q):
        return llm_level, None
    high = _ENG_HIGH.search(q)
    if high and llm_level not in {"fluent", "bilingual", "C1", "C2"}:
        word = high.group(0)
        level = word.upper() if word in {"c1", "c2"} else ("bilingual" if word.startswith("biling") else "fluent")
        return level, f"la cita dice «{word}»"
    if _ENG_LOWER.search(q):
        if llm_level == "advanced" and _ENG_ADVANCED.search(q) and not high:
            return "B2", "la cita acepta un nivel intermedio"
        return llm_level, None
    if _ENG_ADVANCED.search(q) and llm_level in {"basic", "B1", "B2", "unspecified"}:
        return "advanced", "la cita dice «avanzado» sin cota menor"
    return llm_level, None


# Listados que no son una vacante abierta: se muestran (REVIEW) pero no se admiten ni rechazan.
_TALENT_POOL = re.compile(r"talent (?:community|pool|network)|not an active (?:job )?(?:opening|position)|"
                          r"bolsa de talento|comunidad de talento")


def talent_pool_quote(vacancy_text: str) -> Optional[str]:
    m = _TALENT_POOL.search(_fold(vacancy_text))
    if not m:
        return None
    return m.group(0)


# --------------------------------------------------------------------------- extracción LLM


class EvidencedValue(BaseModel):
    value: str = Field(description="Valor normalizado o 'unspecified'")
    quote: str = Field(description="Cita literal copiada del texto de la vacante; vacía si unspecified")


class YearsRequirement(BaseModel):
    years: float = Field(description="Años mínimos pedidos; -1 si no se mencionan")
    quote: str


class EnglishRequirement(BaseModel):
    level: str = Field(description="basic|B1|B2|advanced|fluent|bilingual|C1|C2|unspecified")
    requirement: str = Field(description="mandatory|nice|unspecified")
    quote: str


class TechRequirement(BaseModel):
    any_of: List[str] = Field(description="Alternativas aceptables; una sola si no hay alternativas")
    requirement: str = Field(description="mandatory|nice")
    quote: str


class ResponsibilityItem(BaseModel):
    text: str
    quote: str
    evidence_ids: List[str] = Field(description="ids de experiencia/proyecto del perfil que la cubren")


class VacancyFactsOut(BaseModel):
    title: EvidencedValue
    company: EvidencedValue
    role_family: EvidencedValue
    years_required: YearsRequirement
    modality: EvidencedValue
    remote_scope: EvidencedValue
    location: EvidencedValue
    english: EnglishRequirement
    tech_requirements: List[TechRequirement]
    responsibilities: List[ResponsibilityItem]


_JSON_SHAPE = (
    '{"title":{"value":"","quote":""},"company":{"value":"","quote":""},'
    '"role_family":{"value":"","quote":""},"years_required":{"years":-1,"quote":""},'
    '"modality":{"value":"","quote":""},"remote_scope":{"value":"","quote":""},'
    '"location":{"value":"","quote":""},'
    '"english":{"level":"","requirement":"","quote":""},'
    '"tech_requirements":[{"any_of":[""],"requirement":"","quote":""}],'
    '"responsibilities":[{"text":"","quote":"","evidence_ids":[""]}]}'
)

ExtractFn = Callable[[str], str]
"""Recibe el prompt y devuelve el JSON (texto) del modelo."""


def build_extraction_prompt(vacancy_text: str, master: dict) -> str:
    evidence = profile_evidence_catalog(master)
    return (
        "Eres un extractor de hechos de vacantes. NO evalúas ni opinas: solo copias hechos.\n"
        "Devuelve JSON con el esquema indicado. Reglas estrictas:\n"
        "- Cada 'quote' debe ser una copia LITERAL y contigua del texto de la vacante (máx. 200 "
        "caracteres). Si el dato no aparece, value='unspecified' y quote=''. No inventes ni "
        "parafrasees citas.\n"
        "- role_family: frontend|fullstack|backend|mobile|tech_lead|other. Dedúcelo del título del "
        "puesto (quote = el título) y, si el título es ambiguo, de las responsabilidades. Usa "
        "'unspecified' solo si no hay título ni responsabilidades.\n"
        "- modality: remote|hybrid|onsite|unspecified. 'onsite' SOLO si el texto dice que es 100% "
        "presencial / on-site sin días remotos. Si menciona días en oficina y días remotos es hybrid.\n"
        "- remote_scope: mexico|latam|americas|global|us_only|other_only|unspecified. us_only solo "
        "si el texto exige residir/estar autorizado a trabajar en EE. UU. Que la empresa sea de "
        "EE. UU. NO implica us_only. other_only si exige residir en otro país que no es México.\n"
        "- location: ciudad/estado/país tal como lo dice el texto, o 'unspecified'.\n"
        "- english.level: basic|B1|B2|advanced|fluent|bilingual|C1|C2|unspecified. Si dice "
        "'avanzado (B2)' usa B2. 'Conversacional' = B1. 'Fluido/fluent' = fluent. "
        "english.requirement: mandatory si está en requisitos/indispensable; nice si es deseable/"
        "plus; unspecified si no se puede distinguir.\n"
        "- tech_requirements: SOLO tecnologías concretas (lenguajes, frameworks, librerías, bases "
        "de datos, nube, herramientas). Si el texto ofrece alternativas ('Java o Node.js', "
        "'C#, Java or JavaScript') ponlas juntas en any_of de UN requisito. Si pide varias a la vez "
        "('Node and React', 'React y TypeScript') crea un requisito por tecnología. "
        "requirement es SIEMPRE mandatory o nice: nice si dice deseable/plus/nice to have/preferred/"
        "bonus; en cualquier otro caso (requisitos, 'experience with', 'knowledge of') mandatory. "
        "Usa los nombres tal como aparecen en el texto. No agregues alternativas que el texto no "
        "menciona. No listes habilidades blandas ni metodologías (Agile, Scrum, liderazgo).\n"
        "- responsibilities: hasta 8 responsabilidades principales. evidence_ids: ids del catálogo "
        "del candidato (abajo) cuya experiencia cubre esa responsabilidad; lista vacía si ninguna.\n"
        "- years_required.years: años mínimos pedidos (número) o -1.\n\n"
        f"FORMA EXACTA DEL JSON:\n{_JSON_SHAPE}\n\n"
        f"CATÁLOGO DEL CANDIDATO (solo para evidence_ids):\n{evidence}\n\n"
        f"VACANTE:\n<<<\n{vacancy_text}\n>>>\n"
    )


def profile_evidence_catalog(master: dict, *, max_items: int = 6) -> str:
    lines: list[str] = []
    for exp in master.get("experience") or []:
        if not exp.get("id"):
            continue
        roles = ", ".join(exp.get("roles") or [])
        resp = "; ".join(str(r)[:140] for r in (exp.get("responsibilities") or [])[:max_items])
        techs = ", ".join(exp.get("technologies") or [])
        lines.append(f"- {exp['id']} ({exp.get('company', '')} · {roles}): {resp} [{techs}]")
    for proj in master.get("projects") or []:
        if not proj.get("id"):
            continue
        desc = str(proj.get("description") or "")[:220]
        techs = ", ".join(proj.get("technologies") or [])
        lines.append(f"- {proj['id']} ({proj.get('name', '')}): {desc} [{techs}]")
    return "\n".join(lines)


# --------------------------------------------------------------------------- normalización


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text or ""))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"[‐-―]", "-", t)
    return " ".join(t.split())


def canon_tech(name: str) -> str:
    s = _fold(name)
    s = re.sub(r"\(.*?\)", " ", s)
    s = s.replace("c#", "csharp").replace(".net", "dotnet")
    s = re.sub(r"[^a-z0-9+#]", "", s)
    s = re.sub(r"^amazon(?:webservices)?", "aws", s.replace("restful", "rest"))
    # «Angular 17» → angular, «CSS3» → css, «Vue 3» → vue. «S3», «EC2», «ES6», «Amazon S3» se
    # conservan: un número pegado a una palabra de 1–2 letras es parte del nombre, no versión.
    last_word = re.sub(r"\(.*?\)", " ", _fold(name)).split()[-1:] or [""]
    m = re.match(r"^(.*?[a-z+#])\d+(?:x)?$", s)
    if m and len(m.group(1)) >= 3 and not s.startswith("es") and not re.fullmatch(r"[a-z]{1,2}\d+", last_word[0]):
        s = m.group(1)
    if s.endswith("js") and len(s) > 4:
        s = s[:-2]
    return s


def content_hash(vacancy_text: str) -> str:
    return hashlib.sha256(_fold(vacancy_text).encode("utf-8")).hexdigest()[:24]


def verify_quote(quote: str, vacancy_text: str) -> bool:
    """True si la cita (o cada fragmento separado por «…») aparece literalmente en la vacante."""
    q = _fold(quote).strip(" \"'.,;:")
    if len(q) < 3:
        return False
    hay = _fold(vacancy_text)
    parts = [p.strip(" \"'.,;:") for p in re.split(r"\.\.\.|…", q)]
    parts = [p for p in parts if p]
    return bool(parts) and all(len(p) >= 3 and p in hay for p in parts)


# --------------------------------------------------------------------------- perfil


@dataclass
class ProfileView:
    yours: set[str]
    alias_to_canon: dict[str, str]
    needles: dict[str, list[str]]
    non_professional: dict[str, str]  # canon → familia
    families: set[str]
    years: float
    evidence_ids: set[str]
    hybrid_places: list[str]
    hybrid_status: str
    master: dict
    core_techs: list[str] = None  # type: ignore[assignment]


def load_policy(master: dict) -> dict[str, Any]:
    policy = dict(DEFAULT_POLICY)
    custom = master.get("evaluationPolicy")
    if isinstance(custom, dict):
        policy.update({k: v for k, v in custom.items() if v is not None})
    return policy


def _role_families_from_titles(titles: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for t in titles:
        f = _fold(t)
        if "full stack" in f or "fullstack" in f:
            out.add("fullstack")
        if "react native" in f or "mobile" in f or "movil" in f:
            out.add("mobile")
        if "frontend" in f or "front end" in f or "angular" in f or ("react" in f and "native" not in f):
            out.add("frontend")
        if "leader" in f or "lead" in f or "lider" in f:
            out.add("tech_lead")
        if "backend" in f or "back end" in f:
            out.add("backend")
    return out


def build_profile_view(master: dict) -> ProfileView:
    from .skill_stack import _alias_index

    policy = load_policy(master)
    non_prof: dict[str, str] = {}
    for fam in policy.get("nonProfessionalTechs") or []:
        for name in NON_PROFESSIONAL_FAMILIES.get(fam, [fam]):
            non_prof[canon_tech(name)] = fam

    aliases = _alias_index(master)
    alias_to_canon: dict[str, str] = {}
    needles: dict[str, list[str]] = {}
    for canon_name, alts in aliases.items():
        c = canon_tech(canon_name)
        needles.setdefault(c, [canon_name])
        for a in alts:
            alias_to_canon[canon_tech(a)] = c
            needles[c].append(a)

    raw: list[str] = []
    skills = master.get("skills") or {}
    if isinstance(skills, dict):
        for vals in skills.values():
            raw.extend(str(v) for v in vals or [] if isinstance(v, str))
    for item in list(master.get("experience") or []) + list(master.get("projects") or []):
        raw.extend(str(t) for t in item.get("technologies") or [])
        raw.extend(str(t) for t in item.get("platforms") or [])  # Android, iOS, macOS
    yours = set()
    for name in raw:
        c = alias_to_canon.get(canon_tech(name), canon_tech(name))
        if c and c not in non_prof:
            yours.add(c)

    titles = list((master.get("positioningProfiles") or {}).keys())
    titles += list((master.get("profile") or {}).get("professionalTitles") or [])
    yoe = master.get("yearsOfExperience") or {}
    years = float(yoe.get("value") or 0) if isinstance(yoe, dict) else float(yoe or 0)
    ids = {str(x.get("id")) for x in list(master.get("experience") or []) + list(master.get("projects") or []) if x.get("id")}
    return ProfileView(
        yours=yours,
        alias_to_canon=alias_to_canon,
        needles=needles,
        non_professional=non_prof,
        families=_role_families_from_titles(titles),
        years=years,
        evidence_ids=ids,
        hybrid_places=[_fold(p) for p in policy.get("hybridAllowedPlaces") or []],
        hybrid_status=str(policy.get("hybridAllowedPlacesStatus") or ""),
        master=master,
        core_techs=[str(t) for t in policy.get("coreTechs") or []],
    )


def _resolve(name: str, view: ProfileView) -> str:
    c = canon_tech(name)
    return view.alias_to_canon.get(c, c)


def tech_in_text(name: str, vacancy_text: str, view: ProfileView) -> bool:
    """La tecnología (o un alias suyo) aparece en el texto de la vacante."""
    hay = _fold(vacancy_text)
    c = _resolve(name, view)
    cands = {name, *view.needles.get(c, [])}
    for n in cands:
        f = _fold(n)
        if f and re.search(rf"(?<![a-z0-9]){re.escape(f)}(?![a-z0-9])", hay):
            return True
    tokens = {canon_tech(t) for t in re.split(r"[\s,;/()|]+", hay) if t}
    tokens = {view.alias_to_canon.get(t, t) for t in tokens}
    return c in tokens


# --------------------------------------------------------------------------- verificación


def _norm_enum(value: str, allowed: set[str], mapping: Optional[dict[str, str]] = None) -> str:
    v = _fold(value).replace("-", "_").replace(" ", "_")
    if mapping and v in mapping:
        v = mapping[v]
    return v if v in allowed else "unspecified"


_ENGLISH_MAP = {
    "basico": "basic", "basic": "basic", "a1": "basic", "a2": "basic", "beginner": "basic",
    "intermediate": "B1", "intermedio": "B1", "b1": "B1", "conversational": "B1", "conversacional": "B1",
    "b2": "B2", "upper_intermediate": "B2", "intermedio_avanzado": "B2",
    "advanced": "advanced", "avanzado": "advanced",
    "fluent": "fluent", "fluido": "fluent", "fluency": "fluent", "native": "fluent", "nativo": "fluent",
    "bilingual": "bilingual", "bilingue": "bilingual", "c1": "C1", "c2": "C2",
}


def _evidenced(value: str, quote: str, vacancy_text: str, normalized: str) -> dict[str, Any]:
    if normalized == "unspecified":
        return {"value": "unspecified", "quote": "", "status": "unspecified"}
    if verify_quote(quote, vacancy_text):
        return {"value": normalized, "quote": quote.strip(), "status": "verified"}
    return {"value": "unspecified", "quote": "", "status": "rejected_quote", "claimed": value, "claimed_quote": quote}


_MODALITY_MARKERS = {
    "remote": re.compile(r"remot|home ?office|desde casa|work from home|wfh|teletrabajo|anywhere|distributed"),
    "hybrid": re.compile(r"h[iy]brid|dias? (?:a la semana )?(?:en|de) (?:la )?oficina|days? (?:a week )?(?:in|at) (?:the )?office|dias presenciales"),
    "onsite": re.compile(r"presencial|on-?site|in-?office|en oficina|en sitio"),
}


def modality_supported(value: str, quote: str) -> bool:
    """La cita debe decir lo que el modelo afirma. «Presencial» con «remoto» al lado no es onsite."""
    q = _fold(quote)
    if value == "onsite":
        return bool(_MODALITY_MARKERS["onsite"].search(q)) and not (
            _MODALITY_MARKERS["remote"].search(q) or _MODALITY_MARKERS["hybrid"].search(q))
    pattern = _MODALITY_MARKERS.get(value)
    return bool(pattern and pattern.search(q))


def verify_facts(raw: dict, vacancy_text: str, view: ProfileView) -> dict[str, Any]:
    facts = VacancyFactsOut.model_validate(raw)
    out: dict[str, Any] = {"quote_failures": [], "dropped": []}

    def fail(field: str, item: dict) -> None:
        if item["status"] == "rejected_quote":
            out["quote_failures"].append({"field": field, "claimed": item.get("claimed"), "quote": item.get("claimed_quote")})

    for field, val, allowed, mapping in (
        ("role_family", facts.role_family, {"frontend", "fullstack", "backend", "mobile", "tech_lead", "other"},
         {"full_stack": "fullstack", "front_end": "frontend", "back_end": "backend"}),
    ):
        item = _evidenced(val.value, val.quote, vacancy_text, _norm_enum(val.value, allowed, mapping))
        out[field] = item
        fail(field, item)

    mod_item = _evidenced(facts.modality.value, facts.modality.quote, vacancy_text,
                          _norm_enum(facts.modality.value, {"remote", "hybrid", "onsite"},
                                     {"remoto": "remote", "hibrido": "hybrid", "presencial": "onsite", "on_site": "onsite"}))
    if mod_item["status"] == "verified" and not modality_supported(mod_item["value"], mod_item["quote"]):
        # La cita existe pero no dice lo que el modelo afirma («Home Office» clasificado como híbrido).
        out["quote_failures"].append({"field": "modality", "claimed": mod_item["value"], "quote": mod_item["quote"],
                                      "reason": "la cita no respalda el valor"})
        mod_item = {"value": "unspecified", "quote": "", "status": "unsupported_quote",
                    "claimed": mod_item["value"], "claimed_quote": mod_item["quote"]}
    out["modality"] = mod_item

    for field, val, allowed, mapping in (
        ("remote_scope", facts.remote_scope,
         {"mexico", "latam", "americas", "global", "us_only", "other_only"}, None),
    ):
        item = _evidenced(val.value, val.quote, vacancy_text, _norm_enum(val.value, allowed, mapping))
        out[field] = item
        fail(field, item)

    for field, val in (("title", facts.title), ("company", facts.company), ("location", facts.location)):
        raw_v = (val.value or "").strip()
        norm = "unspecified" if not raw_v or _fold(raw_v) == "unspecified" else raw_v
        item = _evidenced(raw_v, val.quote, vacancy_text, norm)
        out[field] = item
        fail(field, item)

    y = facts.years_required
    years_item = _evidenced(str(y.years), y.quote, vacancy_text, "unspecified" if y.years is None or y.years < 0 else str(y.years))
    if years_item["status"] == "verified":
        years_item["value"] = float(y.years)
    out["years_required"] = years_item
    fail("years_required", years_item)

    e = facts.english
    level = _norm_enum(e.level, {"basic", "B1", "B2", "advanced", "fluent", "bilingual", "C1", "C2"}, _ENGLISH_MAP)
    eng = _evidenced(e.level, e.quote, vacancy_text, level)
    eng["requirement"] = _norm_enum(e.requirement, {"mandatory", "nice"}) if eng["status"] == "verified" else "unspecified"
    if eng["status"] == "verified":
        fixed, why = english_level_from_quote(eng["value"], eng["quote"])
        if why:
            eng["llm_value"], eng["value"], eng["override"] = eng["value"], fixed, why
    out["english"] = eng
    fail("english", eng)
    if eng["status"] != "verified" or eng["value"] == "unspecified":
        found = english_line_in_text(vacancy_text)
        if found:
            out["english"] = found

    techs: list[dict[str, Any]] = []
    for req in facts.tech_requirements:
        alts_kept, alts_dropped = [], []
        for alt in req.any_of:
            (alts_kept if alt.strip() and tech_in_text(alt, vacancy_text, view) else alts_dropped).append(alt)
        if alts_dropped:
            out["dropped"].append({"any_of": req.any_of, "not_in_text": alts_dropped})
        if not alts_kept:
            continue
        quote_ok = verify_quote(req.quote, vacancy_text)
        level_v = _norm_enum(req.requirement, {"mandatory", "nice"})
        item = {
            "any_of": alts_kept,
            "requirement": level_v if quote_ok else "unverified",
            "quote": req.quote.strip() if quote_ok else "",
            "status": "verified" if quote_ok else "rejected_quote",
        }
        if quote_ok and item["requirement"] != "nice" and _NICE.search(_fold(item["quote"])):
            item["llm_requirement"], item["requirement"] = item["requirement"], "nice"
        if not quote_ok:
            out["quote_failures"].append({"field": "tech_requirements", "claimed": req.any_of, "quote": req.quote})
        techs.append(item)
    out["tech_requirements"] = techs

    resps: list[dict[str, Any]] = []
    for r in facts.responsibilities[:8]:
        if not verify_quote(r.quote, vacancy_text):
            out["quote_failures"].append({"field": "responsibilities", "claimed": r.text, "quote": r.quote})
            continue
        valid = [i for i in r.evidence_ids if i in view.evidence_ids]
        invalid = [i for i in r.evidence_ids if i not in view.evidence_ids]
        resps.append({"text": r.text, "quote": r.quote.strip(), "evidence_ids": valid, "invalid_ids": invalid})
    out["responsibilities"] = resps
    out["claims_total"] = 10 + len(facts.tech_requirements) + len(facts.responsibilities[:8])
    return out


# --------------------------------------------------------------------------- filtros duros


def _gate(gate: str, result: str, rule: str, quote: str = "") -> dict[str, str]:
    return {"gate": gate, "result": result, "rule": rule, "quote": quote}


def _place_status(location: str, extra_text: str, view: ProfileView) -> str:
    """allowed | outside | unknown."""
    hay = _fold(f"{location} {extra_text}")
    if any(re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", hay) for p in view.hybrid_places):
        return "allowed"
    loc = _fold(location)
    if not loc or loc == "unspecified":
        return "unknown"
    vague = ("mexico", "latam", "remote", "remoto")
    if any(loc == v or loc.startswith(v) for v in vague):
        return "unknown"
    return "outside"


def apply_gates(facts: dict[str, Any], view: ProfileView) -> list[dict[str, str]]:
    gates: list[dict[str, str]] = []
    mod, scope, loc, eng = facts["modality"], facts["remote_scope"], facts["location"], facts["english"]

    if mod["value"] == "onsite":
        gates.append(_gate("G1_modalidad", "REJECT", "Vacante 100% presencial", mod["quote"]))
    else:
        gates.append(_gate("G1_modalidad", "PASS", f"Modalidad: {mod['value']}", mod["quote"]))

    if scope["value"] in {"us_only", "other_only"}:
        gates.append(_gate("G2_alcance_remoto", "REJECT", f"Remoto restringido ({scope['value']})", scope["quote"]))
    else:
        gates.append(_gate("G2_alcance_remoto", "PASS", f"Alcance: {scope['value']}", scope["quote"]))

    if mod["value"] == "hybrid":
        place = _place_status(loc["value"] if loc["status"] == "verified" else "", mod["quote"], view)
        if place == "outside":
            gates.append(_gate("G3_hibrido", "REJECT", f"Híbrido fuera de las zonas permitidas: {loc['value']}", loc["quote"]))
        else:
            gates.append(_gate("G3_hibrido", "PASS" if place == "allowed" else "UNKNOWN",
                               f"Híbrido, lugar {place}", loc.get("quote", "")))

    if eng["status"] == "verified" and eng["value"] in _ENGLISH_REJECT and eng["requirement"] == "mandatory":
        gates.append(_gate("G4_ingles", "REJECT", f"Inglés {eng['value']} obligatorio", eng["quote"]))
    else:
        gates.append(_gate("G4_ingles", "PASS", f"Inglés {eng['value']} ({eng.get('requirement')})", eng["quote"]))

    tech_gate = None
    for req in facts["tech_requirements"]:
        if req["requirement"] != "mandatory":
            continue
        fams = [view.non_professional.get(_resolve(a, view)) for a in req["any_of"]]
        if not all(fams):
            continue
        mine = [t for t in view.core_techs if tech_in_text(t, req["quote"], view)]
        if mine:
            # La misma frase nombra tecnologías tuyas: no se puede saber si es «y» u «o».
            tech_gate = tech_gate or _gate(
                "G5_tecnologia", "UNKNOWN",
                f"Pide {', '.join(req['any_of'])} en la misma frase que {', '.join(mine[:3])}: «y/o» ambiguo",
                req["quote"])
            continue
        tech_gate = _gate("G5_tecnologia", "REJECT",
                          f"Obligatorio sin alternativa aceptable: {', '.join(req['any_of'])}", req["quote"])
        break
    gates.append(tech_gate or _gate("G5_tecnologia", "PASS", "Sin tecnología obligatoria no profesional"))
    if load_policy(view.master).get("lanes", True):
        gates.append(lane_gate(facts))
    return gates


# --------------------------------------------------------------------------- carriles

_LANE_LEAD = re.compile(r"\b(principal|staff|engineering manager|manager|head|director|directora|vp|vice president|"
                        r"cto|gerente|jefe|jefa|coordinador de ingenieria)\b")
_LANE_PLATFORM = re.compile(r"\b(platform|plataforma|sre|site reliability|devops|devsecops|infrastructure|"
                            r"infraestructura|cloud engineer|cloud architect|network|redes|soporte|support|helpdesk)\b")
_LANE_DATA = re.compile(r"\b(data scientist|cientifico de datos|data engineer|ingeniero de datos|data analyst|"
                        r"analista de datos|machine learning|ml engineer|mlops|research|investigacion|qa|"
                        r"quality assurance|tester|sdet|test automation|pruebas|bi developer|business intelligence)\b")
_LANE_OTHER_STACK = re.compile(
    r"(\bjava\b|\.net\b|\bdotnet\b|\bc#|\bphp\b|\blaravel\b|\bruby\b|\brails\b|\bgolang\b|"
    r"\bgo (?:developer|engineer)\b|\belixir\b|\bscala\b|\bkotlin\b|\bswift\b|\bios (?:developer|engineer)\b|"
    r"\bandroid (?:developer|engineer)\b|\bsalesforce\b|\bsap\b|\babap\b|\bwordpress\b|\bdrupal\b|"
    r"\bmagento\b|\bshopify\b|\bunity\b|c\+\+|\brust\b|\bcobol\b|\bpower bi\b|\brpa\b|\bservicenow\b|"
    r"\bodoo\b|\bdelphi\b|\bflutter\b)"
)
_LANE_ENTRY = re.compile(r"\b(new grads?|recien egresad[oa]s?|graduate program|interns?|internship|becari[oa]s?|"
                         r"practicantes?|trainee|entry[- ]level)\b")
_LANE_FRONT_OTHER = re.compile(r"\b(vue(?:\.?js)?|nuxt|svelte|ember)\b")
_LANE_ARCHITECT = re.compile(r"\b(architect|arquitect[oa])\b")
_LANE_WORDS = re.compile(r"\b(front ?end|front-end|react|angular|next\.?js|full[ -]?stack|mobile|movil|"
                         r"react native|ionic|javascript|typescript|node)\b")
_LANE_AI = re.compile(r"(\bai\b|\bia\b|\bllm|genai|generative|inteligencia artificial|\bagent)")
_LANE_PYTHON = re.compile(r"\b(python|django|flask|fastapi)\b")
_LANE_BACKEND = re.compile(r"\b(back ?end|back-end)\b")
_LANE_FULLSTACK = re.compile(r"full[ -]?stack")
_LANE_MOBILE = re.compile(r"react native|mobile|movil")
_LANE_NODE = ("node", "nest", "typescript", "javascript", "express", "adonis")


def lane_gate(facts: dict[str, Any]) -> dict[str, str]:
    """G6_carril: la vacante cae en uno de tus carriles o no se gasta un CV en ella.

    Carriles (2026-12-02): frontend Angular, frontend React, React Native, full stack TypeScript, IA de
    producto y líder técnico, más backend con NestJS, Express, AdonisJS o FastAPI.
    """
    title = facts.get("title") or {}
    t = _fold(title.get("value") or "") if title.get("status") == "verified" else ""
    quote = title.get("quote", "") if t else ""
    family = (facts.get("role_family") or {}).get("value")
    if not t:
        return _gate("G6_carril", "PASS", "Sin título verificado: lo decide el puntaje")
    m = _LANE_ENTRY.search(t)
    if m:
        return _gate("G6_carril", "REJECT", f"Puesto de entrada, no para tu nivel («{m.group(0)}»)", quote)
    m = _LANE_LEAD.search(t)
    if m:
        return _gate("G6_carril", "REJECT", f"Fuera de tus carriles: liderazgo o gestión («{m.group(0)}»)", quote)
    m = _LANE_PLATFORM.search(t)
    # «Coordinador de Plataforma del Cliente (Full Stack - NestJS & Next.js)»: «plataforma» es el producto, no el rol.
    if m and not (m.group(0) in {"plataforma", "platform"} and re.search(r"full[ -]?stack|nest|next|react|angular", t)):
        return _gate("G6_carril", "REJECT", f"Fuera de tus carriles: plataforma o infraestructura («{m.group(0)}»)",
                     quote)
    m = _LANE_DATA.search(t)
    if m and not _LANE_AI.search(t):
        return _gate("G6_carril", "REJECT", f"Fuera de tus carriles: datos, ML o QA («{m.group(0)}»)", quote)
    m = _LANE_OTHER_STACK.search(t)
    # «Full Stack (.NET / C#)» también queda fuera: el stack ajeno es el principal. Solo se salva un
    # título móvil que acepta React Native («Flutter / React Native»).
    if m and not re.search(r"react native", t):
        return _gate("G6_carril", "REJECT", f"Fuera de tus carriles: otro stack («{m.group(0)}»)", quote)
    m = _LANE_FRONT_OTHER.search(t)
    if m and not re.search(r"\b(react|angular|next)", t):
        return _gate("G6_carril", "REJECT", f"Fuera de tus carriles: framework sin experiencia («{m.group(0)}»)", quote)
    if re.search(r"\bionic\b", t) and not re.search(r"react native|full[ -]?stack", t):
        return _gate("G6_carril", "REJECT", "Fuera de tus carriles: Ionic", quote)
    if _LANE_ARCHITECT.search(t) and not _LANE_WORDS.search(t):
        return _gate("G6_carril", "REJECT", "Fuera de tus carriles: arquitectura", quote)
    if _LANE_AI.search(t):
        return _gate("G6_carril", "PASS", "Carril IA de producto", quote)
    fullstack = bool(_LANE_FULLSTACK.search(t)) or family == "fullstack"
    mandatory = " ".join(
        _fold(a) for r in facts.get("tech_requirements") or [] if r.get("requirement") == "mandatory"
        for a in r.get("any_of") or []
    )
    if _LANE_PYTHON.search(t) and not fullstack:
        # Backend Python: solo con FastAPI (lo usaste en Steren y en el KYC de UffPay); Django o Flask no.
        if "fastapi" in t or ("fastapi" in mandatory and not re.search(r"django|flask", mandatory + " " + t)):
            return _gate("G6_carril", "PASS", "Carril backend Python (FastAPI)", quote)
        return _gate("G6_carril", "REJECT", "Fuera de tus carriles: backend Python sin FastAPI", quote)
    if (_LANE_BACKEND.search(t) and not fullstack) or (family == "backend" and not _LANE_WORDS.search(t)):
        if any(n in mandatory for n in _LANE_NODE):
            return _gate("G6_carril", "PASS", "Carril backend Node", quote)
        if "fastapi" in mandatory:
            return _gate("G6_carril", "PASS", "Carril backend Python (FastAPI)", quote)
        return _gate("G6_carril", "REJECT", "Fuera de tus carriles: backend en otro stack", quote)
    if _LANE_MOBILE.search(t):
        return _gate("G6_carril", "PASS", "Carril móvil", quote)
    if fullstack:
        return _gate("G6_carril", "PASS", "Carril fullstack", quote)
    return _gate("G6_carril", "PASS", "Carril frontend" if family == "frontend" else "Título genérico: lo decide el puntaje", quote)


# --------------------------------------------------------------------------- puntaje


# Conceptos genéricos que una vacante pide sin nombrar una tecnología. Cuentan si el perfil
# tiene alguna de las tecnologías concretas de la derecha (comparadas por prefijo canónico).
CONCEPTS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("relational", "sqldatabase", "basesdedatosrelacional", "rdbms"),
     ("postgresql", "mysql", "sql")),
    (("nosql", "nonrelational", "norelacional"), ("mongodb", "mongoose")),
    (("cloud", "nube", "cloudplatform", "cloudbased", "cloudnative", "aws", "amazonwebservices"), ("aws",)),
    (("devops",), ("cicd", "docker", "githubaction")),
    (("cicd", "continuousintegration", "integracioncontinua"), ("cicd", "githubaction", "bitrise", "awscodepipeline")),
    (("automatedtest", "unittest", "pruebasunitaria", "testing", "tests", "pruebasautomatizada"),
     ("jest", "unittesting", "karma", "jasmine", "e2e", "tdd")),
    (("rest", "restapi", "apirest", "apisrest", "apiintegration", "integraciondeapi", "consumodeservicio", "webservice",
      "api", "apis", "serviciosrest", "serviciorest", "restservice", "webapi"),
     ("restapis",)),
    (("microservice", "microservicio"), ("microservicesarchitecture",)),
    (("statemanagement", "manejodeestado"), ("redux", "ngrx", "zustand", "mobx")),
]


# Claves cortas que solo valen como palabra completa («cloud» sí, «cloudflare» no).
_CONCEPT_EXACT = {"aws", "rest", "cloud", "nube", "tests", "testing", "api", "apis", "devops"}


def _concept_key_hits(c: str, key: str) -> bool:
    # Claves largas también dentro del nombre: «pipelinesdecicd», «nosqldatabase».
    return c == key or (key not in _CONCEPT_EXACT and (c.startswith(key) or (len(key) >= 4 and key in c)))


def _concept_credit(c: str, view: ProfileView) -> Optional[str]:
    for keys, mine in CONCEPTS:
        if any(_concept_key_hits(c, k) for k in keys):
            hit = sorted(y for y in view.yours if any(y.startswith(m) for m in mine))
            if hit:
                return ", ".join(hit[:3])
    return None


# Fundamentos que van incluidos en algo que dominas. Si tienes la tecnología de la izquierda
# (prefijo canónico), estos requisitos cuentan completos: nadie escribe «hooks» en su CV de React.
SUBTOPICS: dict[str, tuple[str, ...]] = {
    "angular": ("reactiveform", "templatedrivenform", "formarray", "formgroup", "formulariosreactivo", "httpclient",
                "interceptor", "standalone", "inject", "angularsignal", "angularcli", "coreshared", "guard", "pipe",
                "directive", "directiva", "angularrouter", "angularmodule", "lazyloading", "decorator", "component",
                "componente", "dependencyinjection", "inyecciondedependencia", "routing", "service", "servicio",
                "module", "modulo", "lifecycle", "ngmodule", "databinding"),
    "react": ("reacthook", "hook", "functionalcomponent", "componentesfuncional", "jsx", "tsx", "reactrouter",
              "virtualdom", "customhook", "contextapi", "lifecycle", "props", "state", "component", "componente"),
    "reactnative": ("reactnavigation", "reactnativetestinglibrary", "expo"),
    "javascript": ("ajax", "json", "fetchapi", "dom", "http", "es6", "promise", "asyncawait"),
    "responsivedesign": ("responsive", "disenoresponsivo", "disenoadaptable", "crossbrowser",
                         "compatibilidadentrenavegador", "compatibilidadnavegador", "mobilefirst"),
    "githubaction": ("git", "github", "gitlab", "bitbucket", "controldeversion", "versioncontrol"),
    "postgresql": ("basesdedatossql", "basededatossql", "persistenciarelacional", "sqldatabase", "database",
                   "basesdedato", "basededato"),
    "linux": ("ubuntu", "debian", "centos", "redhat", "unix", "bash", "shell", "shellscripting", "commandline",
              "terminal"),
    # fit-v11: «AI-assisted coding» y similares son lo que haces con Cursor/Claude Code/Copilot.
    "cursor": ("aiassistedcoding", "aiassisteddevelopment", "aiassistedprogramming", "aicodingassistant",
               "aicodingtool", "aipoweredcodingtool", "aipairprogramming", "aidevelopmenttool", "aicodegeneration",
               "codingassistant", "codeassistant"),
    "electron": ("electronjs", "desktopapp", "aplicacionesdeescritorio", "aplicaciondeescritorio"),
    "jest": ("testing", "pruebasunitaria", "pruebasautomatizada", "unittest", "familiaritywithtesting"),
}


def _subtopic_credit(c: str, view: ProfileView) -> Optional[str]:
    for parent, keys in SUBTOPICS.items():
        if any(c == k or c.startswith(k) for k in keys) and any(y.startswith(parent) for y in view.yours):
            return parent
    return None


def _contained_skill(alt: str, c: str, view: ProfileView) -> Optional[str]:
    """«Angular Signals» contiene tu «Signals». Palabras completas: «Reactive Forms» no contiene «React»."""
    words = [w for w in re.split(r"[\s/,()]+", alt) if w]
    spans = {canon_tech(" ".join(words[:i])) for i in range(1, len(words))}
    spans |= {canon_tech(" ".join(words[i:])) for i in range(1, len(words))}
    for y in sorted(view.yours, key=len, reverse=True):
        if len(y) >= 5 and y != c and y in spans:
            return y
    return None


def _credit_single(alt: str, view: ProfileView) -> tuple[float, str]:
    from .tech_equivalence import equivalents_of

    c = _resolve(alt, view)
    if not c:
        return 0.0, "falta"
    if c in view.yours:
        return 1.0, "directa"
    if "aws" + c in view.yours:  # «EC2», «Lambda», «S3» escritos sin el prefijo AWS
        return 1.0, f"directa (AWS {alt})"
    if c not in view.non_professional:
        concept = _concept_credit(c, view)
        if concept:
            return 1.0, f"concepto ({concept})"
        parent = _subtopic_credit(c, view)
        if parent:
            return 1.0, f"fundamento de {parent}"
        inner = _contained_skill(alt, c, view)
        if inner:
            return 0.9, f"incluye {inner}"
        # «Cloud Messaging» ⊂ «Firebase Cloud Messaging»: nombre parcial, crédito parcial.
        if len(c) >= 6:
            longer = sorted(y for y in view.yours if c in y)
            if longer:
                return 0.75, f"nombre parcial ({longer[0]})"
        # Un servicio AWS que no has usado, teniendo experiencia en otros servicios AWS.
        if c.startswith("aws") and len(c) > 3 and any(y.startswith("aws") for y in view.yours):
            return 0.5, "misma nube (AWS)"
    eq = equivalents_of(alt, view.master)
    if eq:
        return 0.5, f"equivalencia ({', '.join(eq[:3])})"
    return 0.0, "falta"


# «+» solo separa entre espacios: «ES6+» y «C++» no se parten.
_ALL_OF = re.compile(r"\s+(?:and|y|&|\+)\s+", re.IGNORECASE)


def _credit(alt: str, view: ProfileView) -> tuple[float, str]:
    """Crédito de una alternativa. «Node and React» exige ambas; «CSS/SCSS» acepta cualquiera."""
    alt = re.sub(r"\s*\((?:es\d+\+?|v?\d[\d.x+]*)\)", "", alt, flags=re.IGNORECASE)  # «JavaScript (ES6+)»
    # «React Navigation v6+», «Angular 16 o superior», «Drupal 10 or higher»: la versión no cuenta.
    alt = re.sub(r"\s+v?\d+(?:\.\d+)*\s*(?:\+|o superior|y superior|or (?:higher|above|later|newer))?\s*$", "",
                 alt, flags=re.IGNORECASE) or alt
    # «Sass (SCSS)», «Frameworks modernos (React, Vue)»: lo de dentro es sinónimo o ejemplo; cuenta cualquiera.
    paren = re.match(r"^\s*([^()]+?)\s*\(([^()]+)\)\s*$", alt)
    if paren:
        inner = [x for x in re.split(r"\s*(?:,|;|/|\bo\b|\bor\b)\s*", paren.group(2)) if x.strip()]
        return max((_credit(x, view) for x in [paren.group(1), *inner]), key=lambda c: c[0])
    parts = [p for p in _ALL_OF.split(alt) if p.strip()]
    if len(parts) > 1:
        scored = [_credit(p, view) for p in parts]
        avg = sum(s for s, _ in scored) / len(scored)
        return avg, "todas de: " + "; ".join(f"{p}={s:g}" for p, (s, _) in zip(parts, scored))
    alt = re.sub(r"\bCI\s*/\s*CD\b", "CI-CD", alt, flags=re.IGNORECASE)  # «pipelines de CI/CD» no son dos opciones
    options = [p for p in re.split(r"\s*/\s*", alt) if p.strip()]
    if len(options) > 1:
        return max((_credit_single(o, view) for o in options), key=lambda x: x[0])
    return _credit_single(alt, view)


def _req_credit(req: dict[str, Any], view: ProfileView) -> tuple[float, str, str]:
    best = (0.0, "falta", req["any_of"][0])
    for alt in req["any_of"]:
        cr, how = _credit(alt, view)
        if cr > best[0]:
            best = (cr, how, alt)
    return best


_ROLE_POINTS_IF_NOT_OWNED = {"frontend": 7, "fullstack": 7, "tech_lead": 7, "backend": 4, "mobile": 4, "other": 0}


def score_components(facts: dict[str, Any], view: ProfileView) -> dict[str, dict[str, Any]]:
    comp: dict[str, dict[str, Any]] = {}

    reqs = facts["tech_requirements"]
    # «unspecified» (el modelo no distinguió) cuenta como requisito para el puntaje, nunca para filtros.
    core = [r for r in reqs if r["requirement"] in {"mandatory", "unverified", "unspecified"}]
    nice = [r for r in reqs if r["requirement"] == "nice"]
    basis = core or nice
    if basis:
        details = []
        total = 0.0
        for r in basis:
            cr, how, alt = _req_credit(r, view)
            total += cr
            details.append({"any_of": r["any_of"], "credit": cr, "via": how, "best": alt, "requirement": r["requirement"]})
        pts = WEIGHTS["T"] * total / len(basis)
        verified = any(r["status"] == "verified" for r in basis)
        comp["T"] = {"points": pts, "conf": 1.0 if verified else 0.0, "detail": details,
                     "note": "" if core else "Sin requisitos obligatorios: se usaron los deseables"}
    else:
        comp["T"] = {"points": WEIGHTS["T"] / 2, "conf": 0.5, "detail": [], "note": "Sin tecnologías extraídas"}

    if nice and core:
        cr_sum = sum(_req_credit(r, view)[0] for r in nice)
        comp["N"] = {"points": WEIGHTS["N"] * cr_sum / len(nice), "conf": 1.0,
                     "detail": [{"any_of": r["any_of"], "credit": _req_credit(r, view)[0]} for r in nice]}
    else:
        comp["N"] = {"points": WEIGHTS["N"], "conf": 1.0, "detail": [], "note": "Sin deseables aparte"}

    rf = facts["role_family"]
    title = facts.get("title") or {}
    if rf["status"] != "verified" and title.get("status") == "verified":
        # El modelo no clasificó el rol: se deduce del título verificado («Ingeniero Líder … JavaScript»).
        fams = _role_families_from_titles([title["value"]])
        if fams:
            best = max(fams, key=lambda f: 10 if f in view.families else _ROLE_POINTS_IF_NOT_OWNED.get(f, 0))
            rf = {"value": best, "quote": title.get("quote", ""), "status": "verified", "from": "title"}
    if rf["status"] != "verified":
        comp["R1"] = {"points": 5.0, "conf": 0.5 if rf["status"] == "unspecified" else 0.0, "detail": rf["value"]}
    elif rf["value"] in view.families:
        comp["R1"] = {"points": 10.0, "conf": 1.0, "detail": rf["value"]}
    else:
        comp["R1"] = {"points": float(_ROLE_POINTS_IF_NOT_OWNED.get(rf["value"], 0)), "conf": 1.0, "detail": rf["value"]}
    if rf.get("from") == "title":
        comp["R1"]["detail"] = f"{rf['value']} (deducido del título)"

    yr = facts["years_required"]
    if yr["status"] != "verified":
        comp["R2"] = {"points": 7.0, "conf": 0.5 if yr["status"] == "unspecified" else 0.0, "detail": "no especificado"}
    else:
        req_y = float(yr["value"])
        pts = 10.0 if req_y <= view.years else 6.0 if req_y <= view.years + 1 else 0.0
        comp["R2"] = {"points": pts, "conf": 1.0, "detail": f"pide {req_y:g}, tienes {view.years:g}"}

    eng = facts["english"]
    if eng["status"] != "verified" or eng["value"] not in _ENGLISH_REJECT:
        comp["L"] = {"points": 10.0, "conf": 1.0 if eng["status"] == "verified" else 0.5 if eng["status"] == "unspecified" else 0.0,
                     "detail": eng["value"]}
    else:
        comp["L"] = {"points": 6.0, "conf": 1.0, "detail": f"{eng['value']} ({eng['requirement']})"}

    mod, scope, loc = facts["modality"], facts["remote_scope"], facts["location"]
    if mod["value"] == "remote":
        if scope["value"] in {"mexico", "latam", "americas"}:
            m, conf = 10.0, 1.0
        elif scope["value"] == "global":
            m, conf = 8.0, 1.0
        else:
            m, conf = 5.0, 0.5
    elif mod["value"] == "hybrid":
        place = _place_status(loc["value"] if loc["status"] == "verified" else "", mod["quote"], view)
        m, conf = (8.0, 1.0) if place == "allowed" else (5.0, 0.5)
    else:
        m, conf = 5.0, 0.5 if mod["status"] == "unspecified" else 0.0
    comp["M"] = {"points": m, "conf": conf, "detail": f"{mod['value']} / {scope['value']} / {loc['value']}"}

    resps = facts["responsibilities"]
    if resps:
        covered = sum(1 for r in resps if r["evidence_ids"])
        comp["D"] = {"points": WEIGHTS["D"] * covered / len(resps), "conf": 1.0,
                     "detail": f"{covered}/{len(resps)} con evidencia en el perfil"}
    else:
        comp["D"] = {"points": 5.0, "conf": 0.5, "detail": "sin responsabilidades verificadas"}

    for k, v in comp.items():
        v["max"] = WEIGHTS[k]
        v["points"] = round(float(v["points"]), 2)
    return comp


def is_borderline(fit_score: float) -> bool:
    return BORDERLINE_LOW <= round(fit_score, 1) < BORDERLINE_HIGH


def decide(fit_score: float, confidence: float, gates: list[dict[str, str]], quote_failure_ratio: float = 0.0,
           *, talent_pool: bool = False) -> str:
    """Decisión de admisión. La compuerta es estricta: 85.0 no pasa, 85.1 sí."""
    if any(g["result"] == "REJECT" for g in gates):
        return DECISION_REJECTED_GATE
    if talent_pool:
        return DECISION_REVIEW  # no es una vacante abierta: sus «requisitos» son ejemplos, no se puntúan
    if is_borderline(fit_score):
        return DECISION_REVIEW
    if not round(fit_score, 1) > THRESHOLD:
        return DECISION_REJECTED_SCORE
    if confidence < MIN_CONFIDENCE or quote_failure_ratio > MAX_QUOTE_FAILURE_RATIO:
        return DECISION_REVIEW
    if any(g["result"] == "UNKNOWN" for g in gates):
        return DECISION_REVIEW  # un filtro no se pudo resolver: no se rechaza, pero tampoco se admite solo
    return DECISION_ADMITTED


# --------------------------------------------------------------------------- orquestación


_NONPROF_TITLE = re.compile(
    r"^\s*(?:sr\.?|senior|ssr\.?|semi[- ]?senior|jr\.?|junior|mid|lead|principal|staff)?\s*"
    r"(java|c#|\.net|dotnet)\s+(?:developer|engineer|programmer|desarrollador|ingeniero|dev)\b",
    re.IGNORECASE,
)
_YOUR_CORE = ("javascript", "typescript", "node", "react", "angular", "nest")


def prefilter(vacancy_text: str) -> Optional[dict[str, Any]]:
    """Decisión sin LLM solo cuando no hay ambigüedad. None = hay que extraer."""
    text = (vacancy_text or "").strip()
    if len(text) < MIN_TEXT_CHARS:
        return {"decision": DECISION_INSUFFICIENT, "gates": [], "note": f"Texto de {len(text)} caracteres"}
    first = text.split("\n", 1)[0].strip()
    m = _NONPROF_TITLE.match(first)
    if m:
        tokens = {canon_tech(t) for t in re.split(r"[\s,;/()|]+", _fold(text)) if t}
        if not any(any(tok.startswith(c) for tok in tokens) for c in _YOUR_CORE):
            gate = _gate("G5_tecnologia", "REJECT", f"Título {m.group(1)} sin ninguna tecnología del perfil", first)
            return {"decision": DECISION_REJECTED_GATE, "gates": [gate], "note": "prefiltro por título"}
    return None


def evaluate_text(
    vacancy_text: str,
    master: dict,
    extract: Optional[ExtractFn],
    *,
    llm_meta: Optional[dict] = None,
) -> dict[str, Any]:
    """Evalúa una vacante. Nunca lanza: los errores quedan en ``decision=ERROR``."""
    from .llm.parse_json import parse_json_object

    base = _base(vacancy_text, llm_meta)
    pre = prefilter(vacancy_text)
    if pre:
        return {**base, "prefilter": True, "decision": pre["decision"], "fit_score": None, "confidence": None,
                "gates": pre["gates"], "components": {}, "facts": {}, "note": pre["note"]}
    if extract is None:
        return {**base, "decision": DECISION_ERROR, "fit_score": None, "confidence": None, "gates": [],
                "components": {}, "facts": {}, "error": "No hay backend LLM configurado para extraer"}
    raw: Any = None
    try:
        raw = parse_json_object(extract(build_extraction_prompt(vacancy_text, master)), context="evaluador")
        return score_extraction(raw, vacancy_text, master, llm_meta=llm_meta)
    except Exception as exc:  # noqa: BLE001 — el modo sombra nunca debe romper el flujo
        return {**base, "decision": DECISION_ERROR, "fit_score": None, "confidence": None, "gates": [],
                "components": {}, "facts": {}, "raw_extraction": raw,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def _base(vacancy_text: str, llm_meta: Optional[dict]) -> dict[str, Any]:
    return {
        "scoring_version": SCORING_VERSION,
        "extractor_version": EXTRACTOR_VERSION,
        "threshold": THRESHOLD,
        "content_hash": content_hash(vacancy_text),
        "llm": llm_meta or {},
        "prefilter": False,
    }


_EN_WORDS = re.compile(r"\b(?:the|and|with|you|our|will|experience|team|we|for|to|of|is|are)\b")
_ES_WORDS = re.compile(r"\b(?:el|la|los|las|con|para|del|que|experiencia|equipo|de|en|y|es|un|una)\b")


def written_in_english(text: str) -> bool:
    t = _fold(text)
    return len(_EN_WORDS.findall(t)) > 1.5 * len(_ES_WORDS.findall(t))


def score_extraction(raw: dict, vacancy_text: str, master: dict, *, llm_meta: Optional[dict] = None,
                     extractor_version: Optional[str] = None) -> dict[str, Any]:
    """Verifica y puntúa una extracción ya hecha. Sirve para re-puntuar sin volver a llamar al LLM."""
    view = build_profile_view(master)
    facts = verify_facts(raw, vacancy_text, view)
    gates = apply_gates(facts, view)
    pool = talent_pool_quote(vacancy_text)
    if pool:
        # En un talent pool la lista de tecnologías son ejemplos («may include»), no requisitos:
        # G5 no rechaza. Inglés, modalidad y ubicación sí siguen aplicando.
        gates = [_gate(g["gate"], "UNKNOWN", g["rule"] + " (listado de talento: ejemplo, no requisito)", g["quote"])
                 if g["gate"] == "G5_tecnologia" and g["result"] == "REJECT" else g for g in gates]
        gates.append(_gate("G0_vacante_activa", "UNKNOWN", "Listado de talento, no una vacante abierta", pool))
    comps = score_components(facts, view)
    if facts["english"]["status"] == "unspecified" and not written_in_english(vacancy_text):
        # Vacante en español que no menciona inglés: no lo pide. No es un dato dudoso.
        comps["L"]["conf"] = 1.0
        comps["L"]["detail"] = "no lo menciona (vacante en español)"
    fit = round(sum(c["points"] for c in comps.values()), 1)
    conf = round(sum(c["conf"] for k, c in comps.items() if k != "N") / (len(comps) - 1), 2)
    ratio = len(facts["quote_failures"]) / max(1, facts["claims_total"])
    base = _base(vacancy_text, llm_meta)
    if extractor_version:
        base["extractor_version"] = extractor_version
    return {**base, "decision": decide(fit, conf, gates, ratio, talent_pool=bool(pool)), "fit_score": fit, "confidence": conf,
            "gates": gates, "components": comps, "facts": facts, "quote_failure_ratio": round(ratio, 2),
            "title": facts["title"]["value"], "company": facts["company"]["value"], "raw_extraction": raw}


def default_extractor() -> tuple[Optional[ExtractFn], dict]:
    """Extractor con el backend LLM configurado (o None si no hay credenciales)."""
    from .llm import get_cv_llm_backend

    try:
        backend = get_cv_llm_backend()
    except Exception:  # noqa: BLE001
        return None, {}
    if not backend.is_configured() or not hasattr(backend, "complete_json"):
        return None, {}

    def run(prompt: str) -> str:
        return backend.complete_json(prompt, VacancyFactsOut, kind="evaluate", max_tokens=4096)

    return run, {"provider": backend.provider_id, "model": backend.model_id}


def summarize(result: dict[str, Any]) -> str:
    """Una línea legible con la decisión y sus motivos."""
    rejects = [f"{g['gate']}: {g['rule']}" for g in result.get("gates") or [] if g["result"] == "REJECT"]
    head = f"{result['decision']} fit={result.get('fit_score')} conf={result.get('confidence')}"
    return head + (" · " + " | ".join(rejects) if rejects else "")


_GATE_PLAIN = {
    "G0_vacante_activa": "no es una vacante abierta (listado de talento)",
    "G1_modalidad": "la modalidad", "G2_alcance_remoto": "el país del remoto",
    "G3_hibrido": "la ubicación del híbrido", "G4_ingles": "el inglés", "G5_tecnologia": "la tecnología",
    "G6_carril": "el tipo de puesto (carril)",
}


def _alts(d: dict[str, Any]) -> str:
    return " / ".join(d.get("any_of") or [])


def _losses(result: dict[str, Any]) -> list[tuple[float, str]]:
    """Dónde pierde puntos la vacante, en palabras. (puntos perdidos, frase)."""
    comps = result.get("components") or {}
    out: list[tuple[float, str]] = []
    t = comps.get("T")
    if t:
        lost = t["max"] - t["points"]
        detail = t.get("detail") or []
        missing = [_alts(d) for d in detail if d["credit"] == 0]
        partial = [_alts(d) for d in detail if 0 < d["credit"] < 1]
        have = sum(1 for d in detail if d["credit"] >= 1)
        if detail and lost >= 1:
            bits = [f"cubres {have} de {len(detail)} tecnologías que pide"]
            if missing:
                bits.append("te faltan " + ", ".join(missing[:5]) + ("…" if len(missing) > 5 else ""))
            if partial:
                bits.append("solo parcial: " + ", ".join(partial[:4]) + ("…" if len(partial) > 4 else ""))
            out.append((lost, "; ".join(bits)))
        elif not detail:
            out.append((lost, "no se identificaron tecnologías concretas"))
    n = comps.get("N")
    if n and n["max"] - n["points"] >= 1:
        miss = [_alts(d) for d in n.get("detail") or [] if d.get("credit", 1) < 1]
        out.append((n["max"] - n["points"], "deseables que no tienes: " + ", ".join(miss[:4])))
    r1 = comps.get("R1")
    if r1 and r1["max"] - r1["points"] >= 1:
        txt = ("no se pudo identificar el tipo de puesto" if r1["conf"] < 1
               else f"el tipo de puesto ({r1['detail']}) no es tu perfil principal")
        out.append((r1["max"] - r1["points"], txt))
    r2 = comps.get("R2")
    if r2 and r2["max"] - r2["points"] >= 1:
        txt = "no dice cuántos años de experiencia pide" if r2["detail"] == "no especificado" else f"años: {r2['detail']}"
        out.append((r2["max"] - r2["points"], txt))
    lang = comps.get("L")
    if lang and lang["max"] - lang["points"] >= 1:
        out.append((lang["max"] - lang["points"], f"pide inglés {lang['detail']}"))
    m = comps.get("M")
    if m and m["max"] - m["points"] >= 1:
        mod, scope, _loc = (str(m["detail"]).split(" / ") + ["", "", ""])[:3]
        if mod == "remote" and scope == "global":
            txt = "remoto global (más competencia que uno para México/LATAM)"
        elif mod == "remote":
            txt = "remoto sin decir desde qué países"
        elif mod == "hybrid":
            txt = "híbrido sin una ciudad clara"
        else:
            txt = "no dice si es remoto, híbrido o presencial"
        out.append((m["max"] - m["points"], txt))
    d = comps.get("D")
    if d and d["max"] - d["points"] >= 1:
        txt = ("no se verificaron responsabilidades" if "sin responsabilidades" in str(d["detail"])
               else f"responsabilidades: {d['detail']}")
        out.append((d["max"] - d["points"], txt))
    return sorted(out, key=lambda x: -x[0])


def _error_cause(error: str) -> str:
    """El motivo en palabras, sin copiar el mensaje del proveedor (puede traer datos de la cuenta)."""
    e = error.lower()
    if "expired" in e or "401" in e or "invalid_api_key" in e or "incorrect api key" in e:
        return ": la API key venció o no es válida"
    if "insufficient_quota" in e or "billing" in e or "credit" in e:
        return ": sin créditos en la cuenta del LLM"
    if "429" in e or "rate" in e:
        return ": límite de peticiones; reintenta en unos minutos"
    if "timeout" in e or "timed out" in e:
        return ": no respondió a tiempo"
    if any(c in e for c in (" 500", " 502", " 503", " 529", "overloaded")):
        return ": el proveedor estaba caído"
    return ""


def explain(result: dict[str, Any]) -> str:
    """Por qué se aprueba o se rechaza, en lenguaje claro. Solo lee el resultado guardado."""
    decision = result.get("decision")
    fit = result.get("fit_score")
    gates = result.get("gates") or []
    rejects = [g for g in gates if g["result"] == "REJECT"]
    unknown = [g for g in gates if g["result"] == "UNKNOWN"]
    losses = _losses(result)
    loss_txt = "; ".join(f"{txt} (−{pts:.0f})" for pts, txt in losses[:4])

    def cite(g: dict[str, str]) -> str:
        return g["rule"] + (f": «{g['quote']}»" if g.get("quote") else "")

    if decision == DECISION_INSUFFICIENT:
        return "No se evaluó: el texto de la vacante es demasiado corto."
    if decision == DECISION_ERROR:
        return "No se pudo evaluar (error del LLM" + _error_cause(str(result.get("error") or "")) + ")."
    if decision == DECISION_REJECTED_GATE:
        return "Se rechaza por un requisito que no cumples, sin importar el puntaje. " + " · ".join(cite(g) for g in rejects)
    if decision == DECISION_REJECTED_SCORE:
        return f"Saca {fit} y necesita más de {THRESHOLD:g}. Pierde puntos por: {loss_txt or 'varios detalles menores'}."
    if decision == DECISION_REVIEW:
        if not unknown and not result.get("talent_pool") and fit is not None and is_borderline(fit):
            return (f"Queda para que la revises tú: saca {fit}, muy cerca del umbral de {THRESHOLD:g}, y en otra "
                    f"lectura podría quedar arriba o abajo. Pierde puntos por: {loss_txt or 'varios detalles menores'}.")
        if unknown:
            why = " · ".join(f"duda sobre {_GATE_PLAIN.get(g['gate'], g['gate'])} ({cite(g)})" for g in unknown)
        else:
            names = {"T": "tecnologías", "R1": "tipo de puesto", "R2": "años de experiencia", "L": "nivel de inglés",
                     "M": "modalidad o país del remoto", "D": "responsabilidades"}
            comps = result.get("components") or {}
            vague = [names[k] for k, c in comps.items() if k in names and c.get("conf", 1) < 1]
            failed = (result.get("facts") or {}).get("quote_failures") or []
            parts = []
            if vague:
                parts.append("la vacante no deja claro: " + ", ".join(vague))
            if failed:
                parts.append(f"{len(failed)} dato(s) del LLM no aparecen tal cual en el texto")
            why = "; ".join(parts) or "la confianza del evaluador es baja"
            why = "no hay datos suficientes para aprobarla sola (" + why + ")"
        return f"Queda para que la revises tú: {why}. Puntaje {fit}."
    if decision == DECISION_ADMITTED:
        t = (result.get("components") or {}).get("T") or {}
        detail = t.get("detail") or []
        have = [_alts(d) for d in detail if d["credit"] >= 1]
        head = f"Se aprueba con {fit} de 100 y pasa todos los filtros (modalidad, ubicación, inglés, tecnología)."
        if have:
            missing = [_alts(d) for d in detail if d["credit"] < 1]
            head += f" Cubres {len(have)} de {len(detail)} tecnologías: " + ", ".join(have[:6]) + ("…" if len(have) > 6 else ".")
            if missing:
                head += " Te falta: " + ", ".join(missing[:4]) + "."
        minor = "; ".join(f"{txt} (−{pts:.0f})" for pts, txt in losses[:4] if not txt.startswith("cubres "))
        return head + (f" Pierde algo por: {minor}." if minor else "")
    return ""


