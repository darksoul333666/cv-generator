"""Bloque de skills del CV: sale del perfil maestro, ordenado por la vacante."""

from __future__ import annotations

import re
from typing import Iterable, List, Optional

from .models import StackBlock, TechSkills

_PER_ROW = 10
_OVERLAY_PER_ROW = 6

# Fila «IA»: lo que construyes con IA. Las etiquetas genéricas («AI», «LLM») y los chats no dicen nada.
_AI_NOISE = {"ai", "ia", "inteligencia artificial", "llm", "chatgpt", "claude"}
# Bases vectoriales (se usan para RAG) y SageMaker: van con la IA, no con PostgreSQL ni con la nube.
_AI_DATABASES = {"pinecone", "vector databases", "bases de datos vectoriales", "pgvector", "chroma", "weaviate",
                 "qdrant", "faiss", "milvus", "amazon sagemaker", "sagemaker"}
_DB_NOISE = {"experiencia sql", "mongo driver"}
_AI_ORDER = ["openai", "langchain", "rag", "embeddings", "pinecone", "vector databases", "function calling",
             "ai agents", "llms", "amazon sagemaker", "gemini"]
_AI_OVERLAY_RE = re.compile(
    r"\b(?:openai|gpt|llms?|langchain|llamaindex|rag|embeddings?|vector|pinecone|agent(?:e)?s?|function calling|"
    r"prompt|gemini|anthropic|claude|hugging ?face|sagemaker|machine learning|ml|nlp|inteligencia artificial)\b"
)
_DB_OVERLAY_RE = re.compile(r"postgres|\bsql\b|mysql|mongo|redis|dynamo|sqlite|oracle|mariadb|cassandra|firestore")

_STYLING = {
    "css3",
    "css",
    "scss",
    "sass",
    "less",
    "tailwindcss",
    "tailwind",
    "nativewind",
    "bootstrap",
    "material ui",
    "angular material",
    "styled-components",
    "emotion",
}

_STATE = {
    "redux",
    "redux toolkit",
    "context api",
    "context",
    "ngrx",
    "zustand",
    "mobx",
    "rxjs",
    "react query",
    "tanstack query",
    "signals",
}

_QUALITY = {
    "sonarqube",
    "eslint",
    "prettier",
    "code reviews",
}

_FRONTEND_LANGS = {
    "typescript",
    "javascript",
    "javascript (es6+)",
    "html5",
    "html",
}

_BACKEND_LANGS = {"sql", "php", "java", "python"}

_FRONTEND_FRAMEWORKS = {"react native", "ionic"}

_PAYMENTS = {
    "stripe",
    "cybersource",
    "neonet",
    "mercado pago",
    "paypal",
}

_REACT_FAMILY = {
    "react",
    "react native",
    "next.js",
    "redux",
    "mobx",
    "zustand",
    "nativewind",
    "react navigation",
}

_ANGULAR_FAMILY = {
    "angular",
    "angular material",
    "ngrx",
    "rxjs",
    "signals",
    "ngx-translate",
    "karma",
    "jasmine",
}

_VUE_FAMILY = {"vue"}

# Herramientas de observabilidad y automatización: van con Cloud & DevOps, no con Backend.
_OPS_TOOLS = {
    "sentry",
    "cloudwatch",
    "aws cloudwatch",
    "datadog",
    "new relic",
    "grafana",
    "prometheus",
    "n8n",
    "zapier",
}

_OVERLAY_SKIP = {
    # Conceptos vagos que un ATS no busca y un reclutador lee como relleno.
    "apis",
    "backend apis",
    "backend",
    "frontend",
    "monitoring",
    "monitoreo",
    "workflow automation",
    "automation",
    "automatización",
    "integrations",
    "integraciones",
    "mobile",
    "payments",
    "payment",
    "performance",
    "performance optimization",
    "ux",
    "ui",
    "optimization",
}

_SKIP_UNLESS_HIT = {
    "ngx-translate",
    "ssr",
    "lazy loading",
    "virtualización de tablas",
    "responsive design",
    "signals",
    "sql optimization",
    "query performance tuning",
    "database design",
    "indexing",
    "transactions",
    "monitoring & logging",
    "unit testing",
    "microservices architecture",
    "event-driven architecture",
    "php",
    "java",
    "sql",
    "ionic",
}

_COMPOUNDS = {
    "angular material",
    "react native",
    "clean architecture",
    "rest apis",
    "github actions",
    "material ui",
    "express.js",
    "next.js",
    "node.js",
    "design patterns",
}

_DEFAULT_ALIASES: dict[str, list[str]] = {
    "Next.js": ["Next", "NEXT", "Next Js", "NextJS", "Nextjs"],
    "Node.js": ["Node", "NodeJS", "Node Js"],
    "PostgreSQL": ["Postgres", "PostgresSQL"],
    "MongoDB": ["Mongo", "Mongo DB"],
    "React Native": ["RN", "ReactNative"],
    "JavaScript": ["JS", "Javascript"],
    "JavaScript (ES6+)": ["JS", "Javascript", "JavaScript", "ES6"],
    "TypeScript": ["TS"],
    "Express.js": ["Express", "ExpressJS"],
    "NestJS": ["Nest", "Nest.js"],
    "Angular": ["AngularJS"],
    "GitHub Actions": ["Github Actions", "GH Actions"],
    "REST APIs": ["REST", "REST API", "APIs REST", "API REST"],
}


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _norm(text))


def _appears(needle: str, haystack: str) -> bool:
    n = _norm(needle)
    if not n or not haystack:
        return False
    # JS/TS/RN no deben matchear el sufijo de next.js / react.js
    if len(n) <= 3:
        return bool(re.search(rf"(?<![a-z0-9.]){re.escape(n)}(?![a-z0-9])", haystack))
    if len(n) <= 4 or (" " not in n and "." not in n):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", haystack))
    if n in haystack:
        return True
    c = _compact(n)
    return len(c) >= 5 and c in _compact(haystack)


def _alias_index(master: dict) -> dict[str, list[str]]:
    from .locale_util import localize_skill_label

    out: dict[str, list[str]] = {k: list(v) for k, v in _DEFAULT_ALIASES.items()}
    # Una skill escrita en español («Mentoría») también cuenta cuando la vacante la pide en inglés
    # («mentoring»); sin esto la nota decía que no estaba en el perfil (23 dic 2026).
    for skill in master.get("skill_inventory") or []:
        label = localize_skill_label(str(skill), "en")
        if label != skill:
            out.setdefault(str(skill), []).append(label)
    raw = master.get("skill_aliases") or master.get("skillAliases") or {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if isinstance(val, dict):
                canon = str(val.get("canonical") or key).strip()
                aliases = [str(a).strip() for a in (val.get("aliases") or []) if str(a).strip()]
            elif isinstance(val, list):
                canon, aliases = str(key).strip(), [str(a).strip() for a in val if str(a).strip()]
            else:
                continue
            if not canon:
                continue
            bucket = out.setdefault(canon, [])
            for alias in aliases:
                if alias not in bucket:
                    bucket.append(alias)
    return out


def _needles(name: str, aliases: dict[str, list[str]]) -> list[str]:
    found = [name, *aliases.get(name, [])]
    # JavaScript (ES6+) should also match JavaScript aliases
    if name.lower().startswith("javascript"):
        found.extend(aliases.get("JavaScript") or [])
    out: list[str] = []
    seen: set[str] = set()
    for item in found:
        key = _norm(item)
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _acronym_missing(name: str, original: str) -> bool:
    """«SOLID» es una sigla; «solid backend logic» no la menciona. Una sigla en mayúsculas solo
    cuenta si la vacante también la escribe en mayúsculas."""
    word = name.strip()
    if not original or len(word) < 3 or not word.isalpha() or not word.isupper():
        return False
    return not re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", original)


def _in_vacancy(name: str, vacancy: str, aliases: dict[str, list[str]], original: str = "") -> bool:
    if _acronym_missing(name, original):
        return False
    return any(_appears(n, vacancy) for n in _needles(name, aliases))


_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#]*")


def _vacancy_words(original: str) -> list[str]:
    """Palabras de la vacante tal como están escritas, y pares de palabras («Node JS»)."""
    words = [w.rstrip(".") for w in _WORD_RE.findall(original or "")]
    # Un par solo cuenta si así aparece en el texto: «CI/CD» no es «CI CD».
    pairs = [f"{a} {b}" for a, b in zip(words, words[1:]) if f"{a} {b}" in (original or "")]
    return pairs + words


def _is_variant(alias: str, name: str) -> bool:
    """«NodeJS» y «Node.js», «Postgres» y «PostgreSQL»: la misma palabra escrita distinto.
    «TS» o «RN» son abreviaturas, no variantes. Una variante más corta que la skill necesita
    6+ letras: «Next», «Node» o «Nest» también son palabras comunes de una vacante."""
    a, b = _compact(alias), _compact(name)
    if len(a) < len(b) and len(a) < 6:
        return False
    return len(b) >= 3 and (a.startswith(b) or b.startswith(a))


def _cased_like(word: str, model: str) -> str:
    """Pone a ``word`` (en minúsculas) las mayúsculas de ``model`` letra por letra."""
    cases = [c.isupper() for c in model if c.isalnum()]
    out, i = [], 0
    for ch in word:
        if ch.isalnum() and i < len(cases):
            out.append(ch.upper() if cases[i] else ch)
            i += 1
        else:
            out.append(ch)
    return "".join(out)


def vacancy_spelling(name: str, aliases: dict[str, list[str]], original: str) -> str:
    """La forma en que la vacante escribe una skill, si es una variante de la nuestra.

    Un ATS compara texto: «NodeJS» en la vacante y «Node.js» en el CV cuentan como distintos.
    Devuelve «» si la vacante no la menciona con otra ortografía."""
    if not original:
        return ""
    forms = [name] + [a for a in aliases.get(name, []) if _is_variant(a, name)]
    by_compact = {_compact(f): f for f in reversed(forms)}  # la primera forma gana
    for word in _vacancy_words(original):
        key = _compact(word)
        if key not in by_compact:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(word.lower())}(?![a-z0-9])", name.lower()):
            return ""  # ya está dentro del nombre: «JavaScript» en «JavaScript (ES6+)»
        known = by_compact[key]
        if word.lower() == known.lower():
            return known
        if word == word.lower():
            # «nodejs» → «NodeJS»: la forma conocida con más mayúsculas da el modelo.
            same = [f for f in forms if _compact(f) == key]
            model = max(same, key=lambda f: sum(c.isupper() for c in f))
            return _cased_like(word, model)
        return word
    return ""


def _display_name(
    name: str, vacancy: str, aliases: dict[str, list[str]], original: str = ""
) -> str:
    if not vacancy:
        return name
    spelled = vacancy_spelling(name, aliases, original)
    if spelled:
        return spelled
    if _appears(name, vacancy):
        return name
    canon = _norm(name)
    hits = [
        alias
        for alias in aliases.get(name, [])
        if _appears(alias, vacancy)
        and _norm(alias) not in canon
        and canon not in _norm(alias)
        and len(_compact(alias)) > 3
    ]
    if not hits:
        return name
    # Se muestra solo como lo escribe la vacante: es lo que compara el ATS y lo que lee la persona.
    # Hasta el 28 dic salía «REST APIs (APIs REST)», «function calling (tool calling)».
    for alias in hits:
        if original and alias in original:
            return alias
    hits.sort(key=lambda a: -len(a))
    return hits[0]


def _is_duplicate_version(name: str, kept_norms: set[str]) -> bool:
    """Evita 'Angular' y 'Angular (14–20)' a la vez."""
    base = re.sub(r"\s*\([^)]*\)\s*", " ", name).strip()
    if _norm(base) != _norm(name) and _norm(base) in kept_norms:
        return True
    return False


def _is_technique(name: str) -> bool:
    words = _norm(name).split()
    if _norm(name) in _COMPOUNDS:
        return False
    if len(words) >= 3:
        return True
    return _norm(name) in {
        "lazy loading",
        "ssr",
        "responsive design",
        "virtualización de tablas",
        "unit testing",
        "monitoring & logging",
    }


def _category_for(name: str, source_cat: str) -> str:
    key = _norm(name)
    if key in _OPS_TOOLS:
        return "cloud"
    if key in _QUALITY:
        return "quality"
    if key in _STYLING or source_cat in {"styling"}:
        return "styling"
    if key in _STATE:
        return "state"
    if key in _FRONTEND_FRAMEWORKS:
        return "frontend"
    if source_cat == "languages":
        if key in _FRONTEND_LANGS:
            return "frontend"
        if key in _BACKEND_LANGS:
            return "backend"
        return "frontend"
    if source_cat in {"frontend"}:
        return "frontend"
    if key in _AI_DATABASES:
        return "ai"
    if source_cat == "databases":
        return "" if key in _DB_NOISE else "databases"
    if source_cat == "ai":
        return "" if key in _AI_NOISE else "ai"
    if source_cat in {"backend", "payments"}:
        return "backend"
    if source_cat == "mobile":
        return "mobile"
    if source_cat in {"cloud", "devops"}:
        if key in _QUALITY:
            return "quality"
        return "cloud"
    if source_cat == "architecture":
        return "architecture"
    if source_cat == "testing":
        return "testing"
    if source_cat in {"softSkills", "security"}:
        return ""
    return "frontend"


def _collect_by_row(master: dict) -> dict[str, list[str]]:
    cats = master.get("skills") or {}
    rows: dict[str, list[str]] = {
        "frontend": [],
        "styling": [],
        "backend": [],
        "ai": [],
        "databases": [],
        "state": [],
        "cloud": [],
        "mobile": [],
        "architecture": [],
        "testing": [],
        "quality": [],
    }
    seen: set[str] = set()
    if not isinstance(cats, dict):
        return rows
    for source_cat, values in cats.items():
        if not isinstance(values, list):
            continue
        for raw in values:
            name = str(raw).strip()
            key = _norm(name)
            if not name or key in seen:
                continue
            if _is_duplicate_version(name, seen):
                continue
            row = _category_for(name, str(source_cat))
            if row not in rows:
                continue
            seen.add(key)
            rows[row].append(name)
    return rows


def _sort_row(
    names: list[str],
    vacancy: str,
    aliases: dict[str, list[str]],
    cap: bool = True,
    original: str = "",
    trim_rest: bool = True,
) -> list[str]:
    matched: list[str] = []
    rest: list[str] = []
    for name in names:
        skip = _is_technique(name) or _norm(name) in _SKIP_UNLESS_HIT
        hit = _in_vacancy(name, vacancy, aliases, original)
        if skip and not hit:
            continue
        if hit:
            matched.append(name)
        else:
            rest.append(name)
    # Con varias coincidencias, el resto del stack no relacionado no debe llenar la fila.
    if trim_rest and len(matched) >= 3:
        rest = rest[:2]
    picked = matched + rest
    if cap and len(picked) > _PER_ROW:
        picked = picked[: max(_PER_ROW, len(matched))]
    return picked


def _fold_aws(names: list[str], vacancy: str, shown: Optional[str] = None) -> list[str]:
    """Junta los servicios de AWS en «AWS (S3, SQS…)».

    Con ``shown`` (lo que sale en el CV): los servicios que pide la vacante o que aparecen ahí.
    Sin ``shown``: los que pide la vacante más un núcleo fijo (S3, EC2, Cognito, IAM, CodePipeline).
    """
    services: list[str] = []
    rest: list[str] = []
    saw_aws = False
    for name in names:
        if re.match(r"^aws\b", name, flags=re.I):
            saw_aws = True
            svc = re.sub(r"^aws\s+", "", name, flags=re.I).strip()
            if svc and _norm(svc) not in {"aws"}:
                services.append(svc)
            continue
        if _norm(name) == "aws":
            saw_aws = True
            continue
        rest.append(name)
    if not saw_aws:
        return names
    uniq: list[str] = []
    seen: set[str] = set()
    for svc in services:
        key = _norm(svc)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(svc)
    uniq.sort(key=lambda s: (0 if _appears(s, vacancy) else 1))
    core = ["S3", "EC2", "Cognito", "IAM", "CodePipeline"]
    picked: list[str] = []
    seen_svc: set[str] = set()
    for svc in uniq:
        wanted = _appears(svc, vacancy) or (
            _appears(svc, shown) if shown is not None else _norm(svc) in {_norm(c) for c in core}
        )
        if wanted:
            key = _norm(svc)
            if key in seen_svc:
                continue
            seen_svc.add(key)
            picked.append(svc)
    if not picked:
        picked = uniq[:5]
    label = f"AWS ({', '.join(picked)})" if picked else "AWS"
    return [label, *rest]


def _join(
    names: Iterable[str], vacancy: str, aliases: dict[str, list[str]], original: str = ""
) -> str:
    labeled = [_display_name(n, vacancy, aliases, original) for n in names]
    return ", ".join(labeled)


def _mentioned_families(vacancy: str) -> set[str]:
    compact = _compact(vacancy)
    found: set[str] = set()
    for family, token in (("react", "react"), ("angular", "angular"), ("vue", "vue")):
        if token in compact:
            found.add(family)
    return found


def _drop_unrelated_families(rows: dict[str, list[str]], vacancy: str) -> None:
    """Si la vacante nombra un solo framework, quita los otros del bloque de skills."""
    families = _mentioned_families(vacancy)
    if len(families) != 1:
        return
    drop: set[str] = set()
    if "react" not in families:
        drop |= _REACT_FAMILY
    if "angular" not in families:
        drop |= _ANGULAR_FAMILY
    if "vue" not in families:
        drop |= _VUE_FAMILY
    for row, names in rows.items():
        kept: list[str] = []
        for name in names:
            base = _norm(re.sub(r"\s*\([^)]*\)\s*", " ", name))
            if base in drop or _norm(name) in drop:
                continue
            kept.append(name)
        rows[row] = kept


def _vacancy_wants_payments(vacancy: str) -> bool:
    return bool(
        re.search(
            r"payment|stripe|cybersource|paypal|checkout|billing|fin-?tech",
            vacancy or "",
            flags=re.I,
        )
    )


def _guess_overlay_row(name: str) -> str:
    key = _norm(name)
    if key in _OPS_TOOLS:
        return "cloud"
    if key in {"jest", "karma", "jasmine", "e2e", "detox", "tdd", "cypress", "mocha"} or "testing" in key:
        return "testing"
    if key in {"bitrise", "ci/cd", "github actions", "fastlane"}:
        return "cloud"
    if "firebase" in key or key in {"app store", "play console", "codepush", "react navigation"}:
        return "mobile"
    if "c#" in key or key in {"csharp", "f#"}:
        return "backend"
    if ".net" in key or "asp.net" in key or "entity framework" in key or key == "ef core":
        return "backend"
    if any(w in key for w in ("azure", "terraform", "kubernetes", "gcp", "google cloud")):
        return "cloud"
    if any(w in key for w in ("hipaa", "healthcare", "encryption", "oauth")):
        return "architecture"
    if "debug" in key:
        return "testing"
    if key in _STYLING:
        return "styling"
    if key in _STATE:
        return "state"
    if key in _QUALITY:
        return "quality"
    if key in _AI_DATABASES or _AI_OVERLAY_RE.search(key):
        return "ai"
    if _DB_OVERLAY_RE.search(key):
        return "databases"
    if any(w in key for w in ("react", "angular", "vue", "next", "typescript", "javascript", "html")):
        return "frontend"
    if any(w in key for w in ("node", "nest", "express", "adonis", "prisma", "api")):
        return "backend"
    return "backend"


_ROLE_OR_NOTE_RE = re.compile(
    r"\b(?:senior|junior|semi[- ]?senior|sr\.?|jr\.?|lead|engineer|developer|desarrollador|ingeniero|"
    r"programador|equivalen\w*|similar|experience|experiencia|years?|años)\b"
    r"|^full[- ]?stack$|^frontend$|^backend$",
    re.IGNORECASE,
)


def _clean_overlay_name(raw: str) -> str:
    name = str(raw or "").strip()
    if not name or len(name) > 48:
        return ""
    if len(name.split()) > 5:
        return ""
    if _norm(name) in _OVERLAY_SKIP:
        return ""
    # «Senior Full Stack», «NestJS equivalence»: títulos o notas del modelo, no habilidades.
    if _ROLE_OR_NOTE_RE.search(name):
        return ""
    return name


def _overlay_rows(extras: Optional[Iterable[str]]) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {
        "frontend": [],
        "styling": [],
        "backend": [],
        "ai": [],
        "databases": [],
        "state": [],
        "cloud": [],
        "mobile": [],
        "architecture": [],
        "testing": [],
        "quality": [],
    }
    seen: set[str] = set()
    for raw in extras or []:
        name = _clean_overlay_name(str(raw))
        if not name:
            continue
        key = _norm(name)
        if key in seen:
            continue
        seen.add(key)
        row = _guess_overlay_row(name)
        if row == "ai" and key in _AI_NOISE:  # «Inteligencia Artificial» no es una skill, es el tema
            continue
        if row in buckets:
            buckets[row].append(name)
    return buckets


def _merge_row(
    base: list[str],
    overlay: list[str],
    vacancy: str = "",
    aliases: Optional[dict[str, list[str]]] = None,
    original: str = "",
) -> list[str]:
    """Primero lo del perfil que pide la vacante, luego lo que agregó el modelo, luego el resto."""
    if not overlay:
        return base
    seen = {_norm(n) for n in overlay}
    rest = [n for n in base if _norm(n) not in seen]
    hits = [n for n in rest if vacancy and _in_vacancy(n, vacancy, aliases or {}, original)]
    others = [n for n in rest if n not in hits]
    # Lo que pide la vacante entra, pero una fila no pasa de _PER_ROW + 2: más parece relleno.
    merged = hits + overlay[:_OVERLAY_PER_ROW] + others
    return merged[: _PER_ROW + 2]


# --- Duplicados entre filas -------------------------------------------------------------------
# El modelo agrega skills de la vacante con otra grafía («APIs REST» vs «REST APIs»), con
# paréntesis («Testing (Jest, Karma)» vs «Jest») o como variantes de un mismo concepto
# («Pagos», «Pago electrónico», «Integraciones de pago»). Se quedan una sola vez.

_CONCEPT_STOP = {
    "de", "del", "la", "las", "el", "los", "y", "e", "en", "con", "para", "and", "of", "the", "for", "with",
    "api", "apis", "rest", "web", "app", "apps", "datos", "data", "sistemas", "systems",
}


def _base_label(name: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*", " ", name).strip()


def _inner_items(name: str) -> list[str]:
    m = re.search(r"\(([^)]*)\)", name)
    if not m:
        return []
    return [p.strip() for p in m.group(1).split(",") if p.strip()]


def _alias_lookup(aliases: dict[str, list[str]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canon, values in aliases.items():
        lookup[_norm(canon)] = _norm(canon)
        for alias in values:
            lookup.setdefault(_norm(alias), _norm(canon))
    return lookup


def _canon(name: str, lookup: dict[str, str]) -> str:
    key = _norm(_base_label(name))
    return lookup.get(key, key)


def _stems(name: str) -> set[str]:
    words = re.findall(r"[a-záéíóúñü0-9]+", _norm(_base_label(name)))
    return {w[:4] for w in words if len(w) >= 3 and w not in _CONCEPT_STOP}


def _dedupe_overlay(
    base_rows: dict[str, list[str]],
    extra: dict[str, list[str]],
    aliases: dict[str, list[str]],
    inventory: set[str],
) -> dict[str, list[str]]:
    """Quita del overlay lo que ya está en el perfil o en otra fila, con cualquier grafía."""
    lookup = _alias_lookup(aliases)
    seen: set[str] = set()
    for names in base_rows.values():
        for name in names:
            seen.add(_canon(name, lookup))
            seen.update(_canon(i, lookup) for i in _inner_items(name))
    concepts: list[tuple[str, str, int]] = []  # (row, nombre, índice) de conceptos del overlay
    out: dict[str, list[str]] = {row: [] for row in extra}
    for row, names in extra.items():
        for name in names:
            key = _canon(name, lookup)
            inner = [_canon(i, lookup) for i in _inner_items(name)]
            if key in seen and not (inner and not set(inner) <= seen):
                continue
            if inner and key not in inventory:
                # «Testing (Jest, Karma)»: se agregan solo los nombres que faltan, sin la etiqueta.
                for item in _inner_items(name):
                    ikey = _canon(item, lookup)
                    if ikey not in seen:
                        seen.add(ikey)
                        out[row].append(item)
                seen.add(key)
                continue
            is_concept = key not in inventory and key not in lookup
            if is_concept:
                mine = _stems(name)
                clash = None
                for idx, (crow, cname, cpos) in enumerate(concepts):
                    other = _stems(cname)
                    if mine and other and mine & other:
                        clash = idx
                        break
                if clash is not None:
                    crow, cname, cpos = concepts[clash]
                    keep_new = bool(_inner_items(name)) and not _inner_items(cname) or (
                        not _inner_items(cname) and len(name) > len(cname)
                    )
                    if keep_new:
                        out[crow][cpos] = name
                        concepts[clash] = (crow, name, cpos)
                    seen.add(key)
                    continue
                concepts.append((row, name, len(out[row])))
            seen.add(key)
            seen.update(inner)
            out[row].append(name)
    return out


def _spelling_key(name: str) -> str:
    """«React», «React.js» y «ReactJS» son la misma skill; «Node.js» y «Node» también."""
    base = _norm(re.sub(r"\s*\([^)]*\)\s*", " ", name))
    compact = re.sub(r"[\s.\-]", "", base)
    compact = re.sub(r"(?<=javascript)es\d+\+?$", "", compact)  # «JavaScript ES6+» = «JavaScript (ES6+)»
    return compact[:-2] if compact.endswith("js") and len(compact) > 4 else compact


def _dedupe_spellings(rows: list[list[str]]) -> list[list[str]]:
    """Una skill aparece una sola vez en todo el bloque, con la primera grafía que salió."""
    seen: set[str] = set()
    out: list[list[str]] = []
    for names in rows:
        kept: list[str] = []
        for name in names:
            key = _spelling_key(name)
            if key in seen:
                continue
            seen.add(key)
            kept.append(name)
        out.append(kept)
    return out


def _unversioned(text: str) -> str:
    """«OAuth 2.0» / «OAuth2» → «oauth»: la versión no cambia la skill."""
    return re.sub(r"\d+$", "", _compact(re.sub(r"\.0\b", "", _norm(text))))


def _in_inventory(name: str, inventory: set[str], aliases: dict[str, list[str]]) -> bool:
    lookup = _alias_lookup(aliases)
    compact_inventory = {_compact(n) for n in inventory}
    unversioned = {_unversioned(n) for n in inventory}
    no_js = {re.sub(r"js$", "", c) for c in compact_inventory}
    first_words = {n.split()[0] for n in inventory if len(n.split()) > 1}

    def known(item: str) -> bool:
        key = _norm(item)
        compact = _compact(item)
        return (
            key in inventory
            or lookup.get(key) in inventory
            or compact in compact_inventory
            or _unversioned(item) in unversioned
            # «React.js» / «ReactJS» cuando el perfil dice «React».
            or (len(compact) > 4 and re.sub(r"js$", "", compact) in no_js)
            # «CloudWatch», «S3» cuando el perfil dice «AWS CloudWatch», «AWS S3».
            or f"aws {key}" in inventory
            # «AWS» cuando el perfil tiene «AWS Lambda», «AWS S3»…: la marca paraguas sí está.
            or (" " not in key and key in first_words and len(key) >= 3)
        )

    if known(name):
        return True
    items = _inner_items(name)
    if not items:
        return False
    # «AWS (S3, EC2)»: cuenta si están la marca de fuera y cada pieza de dentro.
    outer = name.split("(", 1)[0].strip()
    return (not outer or known(outer)) and all(known(item) for item in items)


def missing_vacancy_skills(master: dict, overlay: Optional[Iterable[str]]) -> list[str]:
    """Skills que el modelo sacó de la vacante y que no están en el perfil."""
    aliases = _alias_index(master)
    inventory = {_norm(n) for n in (master.get("skill_inventory") or [])}
    for names in (master.get("skills") or {}).values() if isinstance(master.get("skills"), dict) else []:
        if isinstance(names, list):
            inventory.update(_norm(n) for n in names)
    out: list[str] = []
    for raw in overlay or []:
        name = _clean_overlay_name(str(raw))
        if name and not _in_inventory(name, inventory, aliases) and name not in out:
            out.append(name)
    return out


# «Mobile first» es diseño responsive, no apps móviles.
_MOBILE_RE = re.compile(r"\b(mobile(?![\s-]*first)|m[oó]vil(es)?(?![\s-]*first)|ios|android|react[\s-]*native|flutter|swift|kotlin|app store|"
                        r"play store|apps? nativas?|native apps?)\b", re.IGNORECASE)


def _vacancy_wants_mobile(vacancy_text: str, mobile_skills: list[str], aliases: dict[str, list[str]]) -> bool:
    """¿La vacante pide algo de móvil? Por palabras de móvil o por alguna habilidad móvil del perfil."""
    if _MOBILE_RE.search(vacancy_text):
        return True
    vacancy = _norm(vacancy_text)
    return any(_in_vacancy(name, vacancy, aliases, vacancy_text) for name in mobile_skills)


def _keep_shown_or_asked(
    rows: dict[str, list[str]], vacancy: str, shown: str, aliases: dict[str, list[str]], original: str
) -> None:
    """Deja solo lo que pide la vacante o lo que aparece en los empleos y proyectos del CV.

    Decisión del usuario (2026-12-10): el resto del perfil es relleno (SAP, Kotlin, SageMaker en
    una vacante de React). Una fila que se queda vacía no sale en el CV.
    """
    for row, names in rows.items():
        rows[row] = [
            name for name in names
            if _in_vacancy(name, vacancy, aliases, original)
            or any(_appears(n, shown) for n in _needles(name, aliases))
            or any(_appears(n, shown) for n in _needles(_base_label(name), aliases))
        ]


def build_stack_from_master(
    master: dict,
    vacancy_text: str = "",
    overlay: Optional[Iterable[str]] = None,
    shown_text: Optional[str] = None,
) -> StackBlock:
    """Bloque de skills del CV.

    ``shown_text``: tecnologías, viñetas y stacks de los empleos y proyectos que salen en el CV.
    Si se da, solo entra lo que pide la vacante o lo que aparece ahí.
    """
    vacancy = _norm(vacancy_text)
    original = vacancy_text or ""
    aliases = _alias_index(master)
    rows = _collect_by_row(master)
    _drop_unrelated_families(rows, vacancy_text or "")
    if not _vacancy_wants_payments(vacancy_text or ""):
        rows["backend"] = [name for name in rows["backend"] if _norm(name) not in _PAYMENTS]
    extra = _overlay_rows(overlay)
    if not _vacancy_wants_payments(vacancy_text or ""):
        for row, names in extra.items():
            extra[row] = [name for name in names if _norm(name) not in _PAYMENTS]
    if shown_text is not None:
        shown = _norm(shown_text)
        _keep_shown_or_asked(rows, vacancy, shown, aliases, original)
        _keep_shown_or_asked(extra, vacancy, shown, aliases, original)
    inventory = {_norm(n) for n in (master.get("skill_inventory") or [])}
    for names in (master.get("skills") or {}).values() if isinstance(master.get("skills"), dict) else []:
        if isinstance(names, list):
            inventory.update(_norm(n) for n in names)
    extra = _dedupe_overlay(rows, extra, aliases, inventory)

    def row(name: str) -> list[str]:
        ranked = _sort_row(rows[name], vacancy, aliases, original=original)
        return _merge_row(ranked, extra[name], vacancy, aliases, original)

    frontend, styling, backend, state = row("frontend"), row("styling"), row("backend"), row("state")
    cloud_ranked = _sort_row(rows["cloud"], vacancy, aliases, cap=False, original=original)
    shown_norm = _norm(shown_text) if shown_text is not None else None
    cloud = _merge_row(_fold_aws(cloud_ranked, vacancy, shown_norm)[:_PER_ROW], extra["cloud"], vacancy, aliases,
                       original)
    mobile, architecture = row("mobile"), row("architecture")
    # Decisión del usuario (2026-12-10): la fila de Móvil solo sale si la vacante pide móvil.
    if shown_text is not None and not _vacancy_wants_mobile(vacancy_text or "", rows["mobile"], aliases):
        mobile = []
    testing, quality = row("testing"), row("quality")
    # La fila de IA junta skills de tres categorías del perfil; se ordena por lo que más pesa al construir con IA.
    rows["ai"].sort(key=lambda n: _AI_ORDER.index(_norm(n)) if _norm(n) in _AI_ORDER else len(_AI_ORDER))
    # En la fila de IA todo es del mismo tema: que la vacante nombre Copilot no debe tirar RAG ni Pinecone.
    ai = _merge_row(_sort_row(rows["ai"], vacancy, aliases, original=original, trim_rest=False), extra["ai"],
                    vacancy, aliases, original)
    databases = row("databases")
    (frontend, mobile, styling, backend, ai, databases, state, cloud, architecture, testing, quality) = (
        _dedupe_spellings([frontend, mobile, styling, backend, ai, databases, state, cloud, architecture, testing,
                           quality])
    )
    return StackBlock(
        frontend=_join(frontend, vacancy, aliases, original),
        styling=_join(styling, vacancy, aliases, original),
        backend=_join(backend, vacancy, aliases, original),
        ai=_join(ai, vacancy, aliases, original),
        databases=_join(databases, vacancy, aliases, original),
        state=_join(state, vacancy, aliases, original),
        cloud=_join(cloud, vacancy, aliases, original),
        mobile=_join(mobile, vacancy, aliases, original),
        architecture=_join(architecture, vacancy, aliases, original),
        testing=_join(testing, vacancy, aliases, original),
        quality=_join(quality, vacancy, aliases, original),
    )


def stack_to_tech_skills(stack: StackBlock) -> TechSkills:
    def parts(s: str) -> List[str]:
        return [p.strip() for p in re.split(r",(?![^()]*\))", s or "") if p.strip()]

    return TechSkills(
        front=parts(stack.frontend) + parts(stack.styling) + parts(stack.state),
        back=parts(stack.backend) + parts(stack.databases) + parts(stack.ai),
        ux=[],
        test=parts(stack.testing) + parts(stack.quality),
    )


def vacancy_skill_keywords(
    master: dict, vacancy_text: str, extra: Optional[List[str]] = None
) -> List[str]:
    vacancy = _norm(vacancy_text)
    aliases = _alias_index(master)
    out: list[str] = []
    seen: set[str] = set()
    inventory = master.get("skill_inventory") or []
    if not inventory:
        cats = master.get("skills") or {}
        inventory = []
        for values in cats.values() if isinstance(cats, dict) else []:
            if isinstance(values, list):
                inventory.extend(str(x).strip() for x in values if str(x).strip())
    for name in inventory:
        if _in_vacancy(name, vacancy, aliases, vacancy_text):
            key = _norm(name)
            if key not in seen:
                seen.add(key)
                out.append(name)
    for raw in extra or []:
        name = _clean_overlay_name(str(raw))
        key = _norm(name)
        if not name or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out[:15]
