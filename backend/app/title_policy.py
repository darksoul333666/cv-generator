"""El titular del CV: el título de la vacante, solo con lo que tu experiencia respalda.

Copiar el título de la vacante es lo que más pesa en un ATS, pero si dice algo que tus puestos no
respaldan («Head de Ingeniería», «Staff», «Treasury») el reclutador lo nota y desconfía. La regla:

1. Ruido fuera siempre: «- Remote LATAM», «(Contract)», «#4821», «Desarrollador(a)».
2. Nivel: se queda Senior, Sr, Lead/Líder, Mid, Semi Senior. Staff, Principal y Architect se bajan a
   Senior. Head, Director, Manager, Gerente, VP, CTO, Jr, Trainee y Practicante: no se genera CV.
3. Función: frontend, full stack, móvil, software, web, UI, IA o backend (Node/Python). Otra
   función (datos, QA, DevOps, iOS nativo…) no se copia: se usa el título del carril.
4. Tecnologías del título: solo las del perfil. «(Java/Angular)» queda «(Angular)». Si el título
   gira alrededor de un stack ajeno («Desarrollador Java») no se copia.
5. Industria: solo la que respalda un empleo (Fintech, Payments, Banking…). «Treasury» se quita.

Decisiones del usuario (2026-12-02): copiar el nivel menor (Mid, SSr); copiar Lead con su stack;
copiar «Especialista/Experto en X» si X es suyo; backend sí con NestJS, Express, AdonisJS o FastAPI.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from .skill_stack import missing_vacancy_skills


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


# --------------------------------------------------------------------------- ruido

_NOISE_WORDS = (
    r"remote|remoto|remota|home ?office|hybrid|h[ií]brido|presencial|on-?site|latam|latin america|"
    r"m[eé]xico|mexico city|cdmx|ciudad de m[eé]xico|guadalajara|monterrey|quer[eé]taro|le[oó]n|m[eé]rida|"
    r"tijuana|puebla|canc[uú]n|toluca|usa|us|eu|emea|americas|contract|contractor|freelance|temporal|"
    r"temporary|full[- ]?time|part[- ]?time|tiempo completo|medio tiempo|indefinido|urgente|urgent|"
    r"m/f|m/f/d|h/m|f/m|vacante|hiring|immediate|inmediata|on-?prem"
)
_NOISE_PAREN_RE = re.compile(rf"\s*[\(\[][^)\]]*\b(?:{_NOISE_WORDS})\b[^)\]]*[\)\]]", re.I)
_NOISE_TAIL_RE = re.compile(rf"\s+[-–—|·:,/]\s+(?:[^-–—|·]*\b(?:{_NOISE_WORDS})\b[^-–—|·]*)$", re.I)
_ID_RE = re.compile(r"\s*(?:#\s*\d+|\breq(?:uisition)?\.?\s*\d+|\bid\s*\d+|\(\w*\d{3,}\w*\)|\b\d{3,}\b)", re.I)
_GENDER_RE = re.compile(r"\b(\w+?)(?:\(a\)|\(as\)|/a\b|/as\b|\(o\)|/o\b|@)", re.I)


_HOOK_RE = re.compile(r"^[¡!]*\s*(?:estamos\s+)?(?:buscando|buscamos|contratando|hiring|we'?re hiring|se busca|"
                      r"[uú]nete(?: como)?|join us(?: as)?)\s*:?\s*|[!¡]+", re.I)


def clean_title(title: str) -> str:
    out = _HOOK_RE.sub("", (title or "").strip())
    out = _ID_RE.sub("", out)
    out = _GENDER_RE.sub(r"\1", out)
    for _ in range(3):
        out = _NOISE_PAREN_RE.sub("", out)
        out = _NOISE_TAIL_RE.sub("", out)
    out = re.sub(r"\s*\(\s*\)", "", out)
    out = re.sub(r"\s+", " ", out).strip(" -–—|·:,")
    return out


# --------------------------------------------------------------------------- nivel

_REJECT_LEVEL_RE = re.compile(
    r"\b(head|director|directora|manager|gerente|vp|vice ?president|cto|cio|jefe|jefa|"
    r"junior|jr\.?|trainee|intern|internship|practicante|becario|becaria|servicio social|pasante|aprendiz|"
    r"entry[- ]level|recien egresad\w*|sin experiencia)\b",
    re.I,
)
_DOWNGRADE_RE = re.compile(r"\b(staff|principal|distinguished|architect|arquitecto|arquitecta)\b", re.I)
_SENIOR_RE = re.compile(r"\b(senior|sr\.?|semi[- ]?senior|ssr|lead|l[ií]der)\b", re.I)


def _downgrade(title: str) -> str:
    """«Staff Frontend Engineer» → «Senior Frontend Engineer»; «Arquitecto de Software» → «Ingeniero de Software Senior»."""
    has_senior = bool(_SENIOR_RE.search(title))
    spanish = bool(re.search(r"\b(arquitect[oa])\b", title, re.I))

    def repl(m: re.Match[str]) -> str:
        word = m.group(1).lower()
        if word.startswith("arquitect"):
            return "Ingeniero"
        if word == "architect":
            return "Engineer"
        return "" if has_senior else "Senior"

    out = _DOWNGRADE_RE.sub(repl, title)
    out = re.sub(r"\s+", " ", out).strip()
    if spanish and not _SENIOR_RE.search(out):
        paren = out.find(" (")
        out = out[:paren] + " Senior" + out[paren:] if paren > 0 else out + " Senior"
    if not spanish and not _SENIOR_RE.search(out) and re.search(r"\bEngineer\b", out):
        out = "Senior " + out
    return out


# --------------------------------------------------------------------------- función

_FOREIGN_FUNCTION_RE = re.compile(
    r"\b(data|datos|devops|devsecops|sre|site reliability|qa|quality assurance|tester|testing|sdet|"
    r"security|seguridad|ciberseguridad|cloud engineer|platform|plataforma|infra\w*|network|redes|"
    r"soporte|support|helpdesk|designer|diseñador|disenador|ux|product manager|product owner|"
    r"scrum master|project manager|analyst|analista|ios|swift|android|kotlin|embedded|firmware|"
    r"game|unity|unreal|salesforce|sap|abap|dynamics|servicenow|mainframe|cobol|blockchain|"
    r"solidity|machine learning engineer|ml engineer|mlops|research|investigador|consultant|"
    r"consultor|ventas|sales|recruiter|reclutador|teacher|instructor|forward deployed|"
    r"solutions engineer|ingenier[ií]a de soluciones|context engine)\b",
    re.I,
)

# Tecnologías que pueden aparecer en un título. Se comparan con el perfil.
_TITLE_TECH_RE = re.compile(
    r"(?<![\w.#])(react ?native|react(?:\.?js)?|angular(?:js)?|vue(?:\.?js)?|svelte|next\.?js|nuxt|"
    r"node(?:\.?js)?|nest\.?js|express(?:\.?js)?|adonis(?:\.?js)?|typescript|javascript|python|fastapi|"
    r"django|flask|java|spring(?: boot)?|kotlin|swift|flutter|dart|ionic|\.net|c#|asp\.net|php|laravel|"
    r"ruby|rails|go|golang|rust|scala|elixir|c\+\+|aws|azure|gcp|graphql|mongodb|postgresql|mysql|"
    r"openai|langchain|llms?|redux|ngrx|tailwind(?:css)?)(?![\w#+])",
    re.I,
)

_DOMAIN_WORDS = {
    "fintech": {"fintech"},
    "payments": {"payments", "pagos"},
    "pagos": {"payments", "pagos"},
    "banking": {"banking", "banca"},
    "banca": {"banking", "banca"},
    "lending": {"lending", "crédito agrícola"},
    "e-commerce": {"e-commerce"},
    "ecommerce": {"e-commerce"},
    "retail": {"retail"},
}
_DOMAIN_RE = re.compile(
    r"\b(fintech|payments?|pagos|banking|banca|lending|treasury|tesorer[ií]a|healthcare|health|salud|"
    r"insurance|seguros|insurtech|edtech|e-?commerce|retail|crypto|web3|gaming|logistics|log[ií]stica|"
    r"adtech|martech|growth|billing|ledger|trading|wealth|tax|legal)\b",
    re.I,
)


@dataclass
class TitleDecision:
    action: str  # copy | adjusted | lane | reject
    title: Optional[str]
    original: str
    changes: list[str] = field(default_factory=list)
    reason: str = ""


# Palabras que un titular puede llevar sin decir nada que haya que respaldar.
_KNOWN_WORDS = set("""
senior sr sr. semi ssr lead lider leader tech technical tecnico mid pleno
front end frontend front-end back backend back-end full stack fullstack full-stack mobile movil web ui
interfaces interface software developer developers desarrollador desarrolladora desarrollo engineer
engineering ingeniero ingenieria programador programmer apps app aplicaciones aplicacion applications
application sistemas systems product producto especialista specialist experto expert
ai ia llm llms genai agent agents agente agentes agentic inteligencia artificial machine applied aplicada
native integration integrations integracion integraciones microservices microservicios api apis rest
staff principal distinguished architect arquitecto arquitecta i ii iii iv
engineers desarrolladores programadores js ts first powered driven enabled augmented assisted
de del en con para y e o and or with for in the a la el las los of to & + / , -
""".split())
_STRONG_FUNCTION_RE = re.compile(
    r"\b(front[- ]?end|frontend|full[\s-]*stack|fullstack|mobile|movil|react ?native|software|web|ui|"
    r"interfaces?|aplicaciones|apps?|ai|ia|llms?|genai|inteligencia artificial|agent\w*|backend|"
    r"back[- ]?end|tech lead|lider tecnico|sistemas|programador|product engineer)\b"
)
_SPLIT_RE = re.compile(r"\s+[-–—:|]\s+|,\s+|:\s+|\s+at\s+|\s+@\s+|\s+for\s+(?:a|an|the)\s+|\s+para\s+")


def _split_top(title: str) -> list[str]:
    """Parte por guiones, comas y «at», pero nunca dentro de un paréntesis."""
    masked = re.sub(r"[(\[][^)\]]*[)\]]", lambda m: "\0" * len(m.group(0)), title)
    out, last = [], 0
    for m in _SPLIT_RE.finditer(masked):
        out.append(title[last:m.start()])
        last = m.end()
    out.append(title[last:])
    return out
_PAREN_RE = re.compile(r"\s*[(\[]([^)\]]*)[)\]]")


def _evidence_master(master: dict) -> dict:
    """Solo tecnologías usadas en un empleo o proyecto: estar en la lista de skills no basta para un titular."""
    used: list[str] = []
    for item in list(master.get("experience") or []) + list(master.get("projects") or []):
        used.extend(str(t) for t in item.get("technologies") or [])
    return {"skills": {"used": used}, "skill_inventory": used, "skill_aliases": master.get("skill_aliases") or {},
            "skillAliases": master.get("skillAliases") or {}}


def _profile_domains(master: dict) -> set[str]:
    out: set[str] = set()
    for job in master.get("experience") or []:
        out.update(_fold(str(d)) for d in job.get("domain") or [])
    return out


def _backed(tech: str, evidence: dict) -> bool:
    return not missing_vacancy_skills(evidence, [re.sub(r"\s+", " ", tech.strip())])


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[\s/,&+()\[\]–—|:-]+", _fold(text)) if w]


def _unknown_words(text: str, evidence: dict, domains: set[str]) -> list[str]:
    techs = {_fold(t.group(1)) for t in _TITLE_TECH_RE.finditer(text)}
    tech_words = {w for t in techs for w in _words(t)}
    out = []
    for w in _words(text):
        if w in _KNOWN_WORDS or w in tech_words or w.isdigit() or len(w) <= 1:
            continue
        if len(w) > 2 and _backed(w, evidence):  # «Lambda», «Stripe»: tecnologías que sí usaste
            continue
        if any(w in _fold(d) for d in domains if len(w) > 2):
            continue
        out.append(w)
    return out


def _drop_piece(title: str, piece: str) -> str:
    """Quita una tecnología o industria del título sin dejar «( / )» ni conectores sueltos."""
    pat = re.escape(piece)
    out = re.sub(rf"\s*[/,+&]\s*{pat}(?![\w#+])|(?<![\w.#]){pat}\s*[/,+&]\s*|\s*\b(?:y|and|o|or)\s+{pat}(?![\w#+])"
                 rf"|(?<![\w.#]){pat}\s+(?:y|and|o|or)\s+", " ", title, count=1, flags=re.I)
    if out == title:
        out = re.sub(rf"(?<![\w.#]){pat}(?![\w#+])", " ", title, count=1, flags=re.I)
    out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
    out = re.sub(r"\s+([,)\]])", r"\1", out)
    out = re.sub(r"([(\[])\s+", r"\1", out)
    out = re.sub(r"\s+(?:de|en|con|for|with|in|-|–|,)\s*$", "", out.strip(), flags=re.I)
    return re.sub(r"\s+", " ", out).strip(" -–—|·:,/")


def decide_title(vacancy_title: str, master: dict) -> TitleDecision:
    original = (vacancy_title or "").strip()
    changes: list[str] = []
    title = clean_title(original)
    if title != original:
        changes.append("ruido")
    if not title:
        return TitleDecision("lane", None, original, changes, "sin título")

    m = _REJECT_LEVEL_RE.search(_fold(title))
    if m and not re.search(r"\bsemi[- ]?senior\b", _fold(title)):
        return TitleDecision("reject", None, original, changes, f"nivel «{m.group(1)}»")
    # «Mid Fullstack Developer» en un perfil de 7 años: la función se copia, el nivel no.
    mid = _MID_ONLY_RE.search(title)
    if mid:
        title = re.sub(r"\s+", " ", _MID_ONLY_RE.sub(" ", title)).strip(" -–—|·:,/")
        changes.append(f"sin nivel «{mid.group(1)}»")

    evidence = _evidence_master(master)
    domains = _profile_domains(master)

    # Dos títulos en uno («Full Stack Developer | Ingeniero de Software»): el primero.
    masked = re.sub(r"[(\[][^)\]]*[)\]]", lambda mm: "\0" * len(mm.group(0)), title)
    bar = re.search(r"\s+\|\s+", masked)
    title = (title[:bar.start()] if bar else title).strip()
    # Núcleo y descriptores: «Senior Software Engineer - Query Planner», «…, Product», «… at BairesDev».
    parts = _split_top(title)
    core = parts[0].strip()
    for extra in parts[1:]:
        extra = extra.strip()
        useful = _STRONG_FUNCTION_RE.search(_fold(extra)) or _TITLE_TECH_RE.search(extra)
        if extra and useful and not _unknown_words(extra, evidence, domains) \
                and not _FOREIGN_FUNCTION_RE.search(_fold(extra)):
            core = f"{core} - {extra}"  # «- Frontend», «- React / TypeScript» aportan: se quedan
        elif extra:
            changes.append(f"sin «{extra}»")
    # Paréntesis: se quedan si solo traen tecnologías o palabras conocidas.
    for pm in list(_PAREN_RE.finditer(core)):
        inner = pm.group(1)
        if _unknown_words(inner, evidence, domains) or _FOREIGN_FUNCTION_RE.search(_fold(inner)) or \
                _DOWNGRADE_RE.search(inner) and not _TITLE_TECH_RE.search(inner):
            core = core.replace(pm.group(0), "")
            changes.append(f"sin «({inner})»")
    title = re.sub(r"\s+", " ", core).strip(" -–—|·:,/")
    folded = _fold(title)

    f = _FOREIGN_FUNCTION_RE.search(folded)
    if f:
        return TitleDecision("lane", None, original, changes, f"función «{f.group(1)}»")

    techs = [t.group(1) for t in _TITLE_TECH_RE.finditer(title)]
    foreign = [t for t in techs if not _backed(t, evidence)]
    backed = [t for t in techs if t not in foreign]
    def alternative(tech: str) -> bool:
        """«(Flutter / React Native)», «React o Vue»: la vacante acepta una u otra."""
        pat = re.escape(tech)
        return bool(re.search(rf"{pat}\s*(?:/|\bor\b|\bo\b)|(?:/|\bor\b|\bo\b)\s*{pat}", title, re.I))

    required = [t for t in foreign if not alternative(t)]
    if foreign and (not backed or (required and _fold(techs[0]) == _fold(required[0]))):
        return TitleDecision("lane", None, original, changes, f"stack ajeno «{foreign[0]}»")
    for tech in foreign:
        title = _drop_piece(title, tech)
        changes.append(f"sin {tech}")

    for d in list(_DOMAIN_RE.finditer(title)):
        word = d.group(1)
        allowed = _DOMAIN_WORDS.get(_fold(word)) or _DOMAIN_WORDS.get(_fold(word).rstrip("s"))
        if allowed and allowed & domains:
            continue
        title = _drop_piece(title, word)
        changes.append(f"sin {word}")

    unknown = _unknown_words(title, evidence, domains)
    if unknown:
        return TitleDecision("lane", None, original, changes, f"especialidad «{' '.join(unknown[:3])}»")

    if re.search(r"(?:^|/)\s*(architect|arquitect[oa])\b", title, re.I) and "/" in title:
        title = re.sub(r"\s*/\s*(architect|arquitect[oa])\b|\b(architect|arquitect[oa])\s*/\s*", "", title,
                       flags=re.I)
    if _DOWNGRADE_RE.search(title):
        title = _downgrade(title)
        changes.append("nivel → Senior")

    title = re.sub(r"\s+", " ", title).strip(" -–—|·:,/")
    if not title or not (_STRONG_FUNCTION_RE.search(_fold(title)) or backed):
        return TitleDecision("lane", None, original, changes, "no quedó una función clara")
    real = [c for c in changes if c != "ruido"]
    return TitleDecision("adjusted" if real else "copy", title, original, changes)


# --------------------------------------------------------------------------- título del carril

_ES_HINT_RE = re.compile(r"\b(desarrollador|ingeniero|programador|de|del|para|sistemas|aplicaciones|m[oó]vil|"
                         r"buscamos|vacante|experiencia|requisitos)\b", re.I)
_MID_RE = re.compile(r"\b(semi[- ]?senior|ssr|mid(?:[- ]level)?|pleno)\b", re.I)
_MID_ONLY_RE = re.compile(r"\b(mid(?:[- ]level)?|pleno)\b", re.I)
_LEAD_HINT_RE = re.compile(r"\b(tech lead|technical lead|l[ií]der t[eé]cnico|(?:frontend|front[- ]end|full[- ]?stack|"
                           r"react|angular|mobile|software|engineering|development) lead|lead (?:developer|engineer))\b",
                           re.I)

# (patrón en el título y la vacante, título en inglés, título en español)
_LANES = [
    ("react_native", re.compile(r"react[\s-]*native", re.I), "React Native Developer", "Desarrollador React Native"),
    ("ai", re.compile(r"\b(llms?|genai|ai engineer|ai developer|agentes? de ia|agents?|rag|inteligencia artificial|"
                      r"machine learning engineer|openai|langchain)\b", re.I), "AI Engineer", "Ingeniero de IA"),
    ("fullstack", re.compile(r"full[\s-]*stack", re.I), "Full Stack Engineer", "Ingeniero Full Stack"),
    ("angular", re.compile(r"\bangular\b", re.I), "Frontend Engineer (Angular)", "Ingeniero Frontend (Angular)"),
    ("react", re.compile(r"\breact(?:\.?js)?\b|\bnext\.?js\b", re.I), "Frontend Engineer (React)",
     "Ingeniero Frontend (React)"),
    ("frontend", re.compile(r"front[\s-]?end|frontend|\bui\b", re.I), "Frontend Engineer", "Ingeniero Frontend"),
    ("backend", re.compile(r"\b(nest\.?js|node\.?js|express|adonis|fastapi)\b", re.I), "Backend Engineer (Node.js)",
     "Ingeniero Backend (Node.js)"),
]


_BACKEND_TECH = re.compile(
    r"\b(python|fastapi|django|flask|node\.?js|nestjs|express(?:\.js)?|sql|postgres(?:ql)?|mysql|mongodb)\b", re.I)


def _asks_backend(text: str) -> bool:
    """La vacante pide backend de verdad: al menos dos tecnologías de servidor o datos distintas.

    «Software Engineer» que pide React y además Python/FastAPI/SQL es full stack; contar menciones
    de React lo mandaba a «Senior Frontend Engineer (React)».
    """
    return len({m.lower().replace(".js", "js") for m in _BACKEND_TECH.findall(text or "")}) >= 2


def lane_title(vacancy_title: str, vacancy_text: str = "") -> tuple[str, str]:
    """Título fijo del carril cuando el de la vacante no se puede copiar: (carril, título).

    El carril sale primero del título y, si no dice nada, del texto de la vacante. El nivel es Senior,
    salvo que la vacante pida Mid o Semi Senior; Lead solo si la vacante lo pide.
    """
    spanish = bool(_ES_HINT_RE.search(vacancy_title or "")) or (
        not re.search(r"\b(engineer|developer|software)\b", vacancy_title or "", re.I)
        and len(_ES_HINT_RE.findall(vacancy_text[:1500] or "")) > 5)
    lane = next((key for key, pat, _, _ in _LANES if pat.search(vacancy_title or "")), "")
    if not lane:
        # Del texto: el carril que más menciona la vacante. IA necesita varias menciones (muchas vacantes
        # dicen «usamos IA» de pasada).
        text = vacancy_text[:4000] or ""
        counts = {key: len(pat.findall(text)) for key, pat, _, _ in _LANES}
        counts["ai"] = counts["ai"] if counts["ai"] >= 3 else 0
        best = max(counts, key=lambda k: counts[k]) if any(counts.values()) else ""
        lane = best if best and counts[best] else ""
        if lane in {"react", "angular"} and _asks_backend(text):
            lane = "fullstack"
    en, es = next(((e, s) for key, _, e, s in _LANES if key == lane), ("Software Engineer", "Ingeniero de Software"))
    level_en, level_es = "Senior", "Senior"
    mid = _MID_RE.search(vacancy_title or "")
    if mid and re.search(r"semi|ssr", mid.group(1), re.I):
        level_en = level_es = "Semi Senior"  # «Mid» no baja el nivel: el perfil es senior
    if _LEAD_HINT_RE.search(vacancy_title or ""):
        return lane or "software", ("Líder técnico " + es.replace("Ingeniero ", "") if spanish
                                    else "Tech Lead " + en.replace(" Engineer", "").replace(" Developer", ""))
    if spanish:
        paren = es.find(" (")
        base = f"{es[:paren]} {level_es}{es[paren:]}" if paren > 0 else f"{es} {level_es}"
        return lane or "software", base
    return lane or "software", f"{level_en} {en}"


def cv_title(vacancy_title: str, vacancy_text: str, master: dict) -> TitleDecision:
    """El titular final: el de la vacante si está respaldado, si no el de su carril."""
    decision = decide_title(vacancy_title, master)
    if decision.action == "lane":
        lane, title = lane_title(vacancy_title, vacancy_text)
        decision.title = title
        decision.changes.append(f"carril {lane}")
    return decision


# --------------------------------------------------------------------------- «7 años como Head de…»

_ROLE_IN_SUMMARY_RE = re.compile(
    r"\b(como|as(?:\s+an?)?)\s+([^,.;:]{3,80}?)(?=\s+(?:con|with|y|and|enfocad\w*|centrad\w*|focused|"
    r"especializad\w*|orientad\w*|en|in|que|who)\b|[,.;:]|$)",
    re.I,
)
_ABOVE_LEVEL_RE = re.compile(r"\b(head|director|directora|manager|gerente|jefe|jefa|vp|cto|staff|principal|"
                             r"architect|arquitect[oa])\b", re.I)


def fix_summary_role(summary: str, real_role: str) -> tuple[str, bool]:
    """«7+ años como Head de Ingeniería…» → «7+ años como <tu puesto real>». Solo toca niveles que no tienes."""
    changed = False

    def repl(m: re.Match[str]) -> str:
        nonlocal changed
        if not _ABOVE_LEVEL_RE.search(m.group(2)) or not real_role:
            return m.group(0)
        changed = True
        return f"{m.group(1)} {real_role}"

    return _ROLE_IN_SUMMARY_RE.sub(repl, summary or ""), changed


def vacancy_lane(vacancy_title: str, vacancy_text: str = "") -> str:
    """Carril de la vacante para elegir la variante de cada empleo: angular, react, react_native, fullstack o ai.

    «Frontend Developer» a secas mira el texto: si pide Angular es angular; si no, react.
    """
    lane, _ = lane_title(vacancy_title, vacancy_text)
    if lane in {"frontend", "software", ""}:
        text = (vacancy_text or "")[:4000]
        counts = {key: len(pat.findall(text)) for key, pat, _, _ in _LANES if key in {"angular", "react", "react_native",
                                                                                      "fullstack", "ai"}}
        counts["ai"] = counts["ai"] if counts["ai"] >= 3 else 0
        best = max(counts, key=lambda k: counts[k])
        if lane != "frontend" and best in {"react", "angular"} and _asks_backend(text):
            return "fullstack"
        if counts[best]:
            return best
        return "react" if lane == "frontend" else "fullstack"
    return {"backend": "fullstack"}.get(lane, lane)
