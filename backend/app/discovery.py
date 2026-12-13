"""Búsqueda de vacantes en modo sombra.

Solo fuentes que publican sus vacantes para consumo automático (API o RSS públicos):
Get on Board, Remotive, RemoteOK, Jobicy y los tableros públicos de Greenhouse,
Lever y Ashby de las empresas listadas en ``discovery_sources.json``. Nada de scraping de
páginas, evasión de CAPTCHAs ni sitios que lo prohíben (LinkedIn, OCC, Indeed).

Cada vacante nueva se evalúa con el evaluador (fuente ``discovery``) y se guarda en el mismo
JSONL. No se aplica a nada, no se genera CV y no se esconde ninguna: todas aparecen en la
página de etiquetado a ciegas.

Uso::

    python -m app.discovery              # busca y evalúa hasta 40 vacantes nuevas
    python -m app.discovery --dry-run    # solo muestra qué encontraría, sin LLM
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup

from .vacancy_evaluator import content_hash

logger = logging.getLogger(__name__)

BACKEND = Path(__file__).resolve().parent.parent
CACHE = BACKEND / ".cache"
SEEN_PATH = CACHE / "discovery_seen.jsonl"
RUNS_PATH = CACHE / "discovery_runs.jsonl"
STATE_PATH = CACHE / "discovery_source_state.json"
CONFIG_PATH = BACKEND / "discovery_sources.json"

USER_AGENT = "cv-generator-personal-job-search/0.1 (personal use, one run per day)"
SOURCE = "discovery"

DEFAULT_CONFIG: dict[str, Any] = {
    "max_age_days": 14,
    "getonbrd_queries": ["react", "angular", "frontend", "fullstack", "node", "typescript", "react native",
                         "javascript", "next.js", "vue", "nestjs"],
    # Horas mínimas entre consultas a una fuente. Remotive pide no consultar su API más de ~4 veces al día.
    "min_hours": {"remotive": 6},
    "wwr_feeds": ["remote-front-end-programming-jobs", "remote-full-stack-programming-jobs"],
    "remotive_categories": ["software-dev"],
    "remoteok": True,
    "greenhouse": ["gitlab"],
    "lever": [],
    "ashby": ["ramp", "belvo"],
    # Jobicy y Himalayas filtran por país/región en su API: traen remotos que aceptan México/LATAM.
    "jobicy_geos": ["mexico", "latam"],
    # Himalayas desactivada: para postular desde su sitio pide suscripción de pago y su API no da el
    # enlace directo de la empresa (decisión del usuario, 2026-11-16). El código se conserva.
    # We Work Remotely desactivada: cobra por postularse (decisión del usuario, 2026-11-25).
    "disabled_sources": ["himalayas", "wwr"],
    "himalayas_queries": ["react", "angular", "frontend", "full stack", "node", "typescript", "react native", "next.js",
                          "javascript", "vue", "nestjs", "software engineer"],
    # Himalayas ordena por fecha (sort=recent): se pagina hasta llegar a vacantes más viejas que max_age_days.
    "himalayas_max_pages": 6,
    "himalayas_pause_seconds": 2.0,
    # Fuentes que dicen cuándo expira la vacante: se aceptan más viejas porque las expiradas ya se descartan.
    "max_age_days_by_source": {"himalayas": 30, "talenteca": 30},
    "jobicy_tags": ["react", "typescript", "node", "javascript", "frontend"],
    "himalayas_country": "Mexico",
    # Talenteca (bolsa mexicana): la página de resultados trae cada vacante completa en un JSON embebido.
    # Tecnología / Internet + Remoto es lo que te queda; las búsquedas por palabra traen casi nada.
    "talenteca_pages": ["https://www.talenteca.com/empleos-de-tecnologia-internet?wt=Remoto"],
    "talenteca_max_pages": 5,
    # Red de seguridad: un LLM revisa los TÍTULOS que las reglas descartan (1 llamada por búsqueda).
    "llm_title_triage": True,
    # Las ADMITTED pasan solas a la cola de CVs del backend (como «Generar CV»). Nunca se aplica a nada.
    "auto_queue_admitted": True,
    "api_base": "http://127.0.0.1:8000",
    "label_since": "2026-11-14",
}

# Títulos de tu perfil. Lo que no coincide ni se manda al LLM (ahorra costo); el evaluador
# decide sobre todo lo demás.
_TITLE_IN = re.compile(
    r"front|full.?stack|react|angular|node|typescript|javascript|\bweb\b|mobile|m[oó]vil|"
    r"software (?:engineer|developer)|desarrollador|ingenier[oa] de software|programador|developer|engineer",
    re.IGNORECASE,
)
_TITLE_OUT = re.compile(
    r"\bjava\b(?!script)|\.net|\bc#|dotnet|\bphp\b|ruby|golang|\bgo\b|rust|scala|kotlin|swift(?!ui)|"
    r"data (?:scien|engineer|analyst)|machine learning|\bml\b|devops|\bsre\b|security|seguridad|qa\b|test(?:ing)? |"
    r"sales|ventas|marketing|recruit|designer|diseñador|product manager|manager|director|head of|vp |"
    r"intern|becari|trainee|salesforce|sap\b|embedded|firmware|hardware|support|soporte|customer|success|"
    r"professional services|solutions engineer|vlsi|unity|game|robotic|blockchain|research|gis\b|unreal|"
    r"android|\bios\b",
    re.IGNORECASE,
)


# Ubicación: solo se descarta antes del LLM lo inequívoco (un país o región que no incluye a México).
# Lo ambiguo («North America», «Remote», «Americas») pasa y lo decide el evaluador.
_LOC_OK = re.compile(r"mexico|méxico|cdmx|latam|latin america|latinoam|americas|worldwide|anywhere|global|"
                     r"\bwork from anywhere\b", re.IGNORECASE)
_LOC_ONLY = re.compile(
    r"\b(?:usa|us|u\.s\.|united states|canada|uk|united kingdom|europe|eu|emea|apac|asia|india|singapore|chile|"
    r"colombia|argentina|per[uú]|brazil|brasil|spain|españa|germany|poland|israel|ireland|france|netherlands|"
    r"australia|philippines|pakistan|nigeria|south africa|portugal|uruguay|ecuador|bolivia|venezuela|"
    r"costa rica|guatemala|new york|san francisco|california|seattle|boston|chicago|austin|denver|"
    r"toronto|vancouver|london|berlin|warsaw|madrid|barcelona|amsterdam|paris|dublin|bangalore|any state)\b"
    r"|\b(?:ny|ca|tx|wa|ma|il|co|nc|dc)\b(?:,|\s*$)|only\b",
    re.IGNORECASE,
)


def location_excluded(job: "Job") -> bool:
    """True solo si la ubicación nombra países/regiones y ninguno abarca México."""
    loc = job.location or ""
    if not loc.strip() or _LOC_OK.search(loc):
        return False
    if job.source == "getonbrd" and "Modalidad: 100% remoto" in job.text and "Remote" in loc:
        return False
    return bool(_LOC_ONLY.search(loc))


@dataclass
class Job:
    source: str
    external_id: str
    url: str
    title: str
    company: str
    location: str
    published: str  # ISO
    text: str
    rescued: bool = False  # descartada por las reglas de título pero rescatada por el LLM


# --------------------------------------------------------------------------- utilidades


def html_to_text(html: str) -> str:
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(["p", "li", "h1", "h2", "h3", "h4", "div"]):
        tag.insert_before("\n")
        if tag.name == "li":
            tag.insert_before("- ")
    text = soup.get_text()
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def _iso(ts: Any) -> str:
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
        if isinstance(ts, str) and ts:
            if re.match(r"^\d{4}-\d{2}-\d{2}", ts):
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            else:
                dt = parsedate_to_datetime(ts)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        pass
    return ""


def compose(title: str, company: str, location: str, body: str, extra: Iterable[str] = ()) -> str:
    head = [title.strip(), company.strip()]
    if location.strip():
        head.append(f"Ubicación: {location.strip()}")
    head.extend(x for x in extra if x)
    return "\n".join(h for h in head if h) + "\n\n" + body.strip()


# Empresas que no vale la pena evaluar (publican copias de vacantes que no existen). Se descartan sin abrir.
_COMPANY_OUT = re.compile(r"baires\s*dev", re.IGNORECASE)


def company_blocked(company: Optional[str]) -> bool:
    return bool(_COMPANY_OUT.search(company or ""))


def title_matches(title: str) -> bool:
    return bool(_TITLE_IN.search(title or "")) and not _TITLE_OUT.search(title or "")


# --------------------------------------------------------------------------- fuentes

Getter = Callable[[str], Any]

_GOB_MODALITY = {"fully_remote": "100% remoto",
                 "temporarily_remote": "Remoto temporal", "hybrid": "Híbrido", "no_remote": "Presencial"}


def fetch_getonbrd(get: Getter, cfg: dict) -> list[Job]:
    jobs: dict[str, Job] = {}
    for q in cfg.get("getonbrd_queries", []):
        data = get(f"https://www.getonbrd.com/api/v0/search/jobs?query={q}&per_page=50&expand=[\"company\"]")
        for d in data.get("data", []):
            a = d["attributes"]
            company = (((a.get("company") or {}).get("data") or {}).get("attributes") or {}).get("name", "")
            cities = ", ".join(c.get("attributes", {}).get("name", "") for c in (a.get("location_cities") or {}).get("data", [])
                               if isinstance(c, dict))
            countries = ", ".join(a.get("countries") or [])
            location = ", ".join(x for x in (cities, countries) if x)
            modality = a.get("remote_modality") or ""
            if modality == "remote_local":
                # Get on Board no siempre dice cuál país; inventar la restricción hacía rechazar sin evidencia.
                real = [c for c in (a.get("countries") or []) if c and c.lower() != "remote"]
                line = f"Remoto solo desde: {', '.join(real)}" if real else "Remoto (no especifica desde qué país)"
            else:
                line = _GOB_MODALITY.get(modality, modality)
            extra = [f"Modalidad: {line}"]
            if a.get("remote_zone"):
                extra.append(f"Zona remota: {a['remote_zone']}")
            body = "\n\n".join(html_to_text(a.get(k) or "") for k in ("description", "projects", "functions", "desirable", "benefits"))
            url = (d.get("links") or {}).get("public_url") or f"https://www.getonbrd.com/jobs/{d['id']}"
            jobs[d["id"]] = Job("getonbrd", d["id"], url, a.get("title", ""), company, location,
                                _iso(a.get("published_at")), compose(a.get("title", ""), company, location, body, extra))
        time.sleep(1)
    return list(jobs.values())


def fetch_remotive(get: Getter, cfg: dict) -> list[Job]:
    out = []
    for cat in cfg.get("remotive_categories", []):
        for j in get(f"https://remotive.com/api/remote-jobs?category={cat}&limit=100").get("jobs", []):
            loc = j.get("candidate_required_location") or ""
            out.append(Job("remotive", str(j["id"]), j["url"], j["title"], j.get("company_name", ""), loc,
                           _iso(j.get("publication_date")),
                           compose(j["title"], j.get("company_name", ""), loc, html_to_text(j.get("description", "")),
                                   ["Modalidad: 100% remoto"])))
    return out


def fetch_remoteok(get: Getter, cfg: dict) -> list[Job]:
    if not cfg.get("remoteok"):
        return []
    out = []
    for j in get("https://remoteok.com/api"):
        if not isinstance(j, dict) or "position" not in j:
            continue  # el primer elemento es el aviso legal
        loc = j.get("location") or ""
        out.append(Job("remoteok", str(j["id"]), j.get("url") or f"https://remoteok.com/remote-jobs/{j['id']}",
                       j["position"], j.get("company", ""), loc, _iso(j.get("date") or j.get("epoch")),
                       compose(j["position"], j.get("company", ""), loc, html_to_text(j.get("description", "")),
                               ["Modalidad: 100% remoto"])))
    return out


def fetch_wwr(get: Getter, cfg: dict) -> list[Job]:
    out = []
    for feed in cfg.get("wwr_feeds", []):
        root = ElementTree.fromstring(get(f"https://weworkremotely.com/categories/{feed}.rss"))
        for it in root.iter("item"):
            raw_title = (it.findtext("title") or "").strip()
            company, _, title = raw_title.partition(": ")
            if not title:
                company, title = "", raw_title
            link = (it.findtext("link") or "").strip()
            loc = (it.findtext("region") or "").strip()
            out.append(Job("wwr", link, link, title, company, loc, _iso(it.findtext("pubDate")),
                           compose(title, company, loc, html_to_text(it.findtext("description") or ""),
                                   ["Modalidad: 100% remoto"])))
    return out


def fetch_greenhouse(get: Getter, cfg: dict) -> list[Job]:
    out = []
    for board in cfg.get("greenhouse", []):
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        for j in data.get("jobs", []):
            loc = (j.get("location") or {}).get("name", "")
            body = html_to_text(BeautifulSoup(j.get("content") or "", "html.parser").get_text())  # viene escapado
            out.append(Job(f"greenhouse:{board}", str(j["id"]), j.get("absolute_url", ""), j["title"], board, loc,
                           _iso(j.get("updated_at")), compose(j["title"], board, loc, body)))
    return out


def fetch_lever(get: Getter, cfg: dict) -> list[Job]:
    out = []
    for company in cfg.get("lever", []):
        for j in get(f"https://api.lever.co/v0/postings/{company}?mode=json"):
            cat = j.get("categories") or {}
            loc = ", ".join(x for x in (cat.get("location", ""), j.get("workplaceType", "")) if x)
            parts = [j.get("descriptionPlain") or html_to_text(j.get("description", ""))]
            for lst in j.get("lists") or []:
                parts.append(lst.get("text", "") + "\n" + html_to_text(lst.get("content", "")))
            parts.append(j.get("additionalPlain") or "")
            out.append(Job(f"lever:{company}", j["id"], j.get("hostedUrl", ""), j["text"], company, loc,
                           _iso((j.get("createdAt") or 0) / 1000), compose(j["text"], company, loc, "\n\n".join(parts))))
    return out


def fetch_ashby(get: Getter, cfg: dict) -> list[Job]:
    out = []
    for board in cfg.get("ashby", []):
        for j in get(f"https://api.ashbyhq.com/posting-api/job-board/{board}").get("jobs", []):
            loc = ", ".join(x for x in (j.get("location", ""), j.get("workplaceType") or "",
                                        "Remote" if j.get("isRemote") else "") if x)
            body = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))
            out.append(Job(f"ashby:{board}", j["id"], j.get("jobUrl", ""), j["title"], board, loc,
                           _iso(j.get("publishedAt")), compose(j["title"], board, loc, body)))
    return out


def fetch_jobicy(get: Getter, cfg: dict) -> list[Job]:
    jobs: dict[str, Job] = {}
    urls = [f"https://jobicy.com/api/v2/remote-jobs?count=50&geo={geo}&industry=dev" for geo in cfg.get("jobicy_geos", [])]
    urls += [f"https://jobicy.com/api/v2/remote-jobs?count=50&geo={geo}&tag={tag}"
             for geo in cfg.get("jobicy_geos", []) for tag in cfg.get("jobicy_tags", [])]
    for url in urls:
        for j in get(url).get("jobs", []):
            loc = j.get("jobGeo") or ""
            jobs[str(j["id"])] = Job("jobicy", str(j["id"]), j["url"], j.get("jobTitle", ""), j.get("companyName", ""),
                                     loc, _iso(j.get("pubDate")),
                                     compose(j.get("jobTitle", ""), j.get("companyName", ""), loc,
                                             html_to_text(j.get("jobDescription", "")), ["Modalidad: 100% remoto"]))
        time.sleep(1)
    return list(jobs.values())


def _max_age_days(cfg: dict, source: str) -> float:
    return float((cfg.get("max_age_days_by_source") or {}).get(source.split(":")[0], cfg.get("max_age_days", 14)))


def fetch_himalayas(get: Getter, cfg: dict) -> list[Job]:
    country = cfg.get("himalayas_country", "Mexico")
    max_age = _max_age_days(cfg, "himalayas") * 86400
    now = time.time()
    jobs: dict[str, Job] = {}
    pause = float(cfg.get("himalayas_pause_seconds", 2.0))
    for q in cfg.get("himalayas_queries", []):
        for page in range(1, int(cfg.get("himalayas_max_pages", 6)) + 1):
            try:
                data = get(f"https://himalayas.app/jobs/api/search?q={q}&country={country}&sort=recent&page={page}")
            except Exception as exc:  # noqa: BLE001 — p. ej. 429: se conserva lo ya traído y se para
                logger.warning("[discovery] himalayas se detuvo en «%s» pág. %s: %s", q, page, exc)
                if jobs:
                    return list(jobs.values())
                raise
            batch = data.get("jobs", [])
            old_count = 0
            for j in batch:
                pub = int(j["pubDate"]) if str(j.get("pubDate", "")).isdigit() else None
                exp = int(j["expiryDate"]) if str(j.get("expiryDate", "")).isdigit() else None
                if pub and now - pub > max_age:
                    old_count += 1
                if exp and exp < now:
                    continue  # ya expiró
                allowed = [c for c in (j.get("locationRestrictions") or []) if isinstance(c, str)]
                if not allowed:
                    loc, extra = "Worldwide", "Países permitidos: cualquiera"
                elif country in allowed:
                    loc = country if len(allowed) == 1 else f"{country} (y {len(allowed) - 1} países más)"
                    extra = f"Países permitidos: incluye {country}"
                else:
                    loc, extra = ", ".join(allowed[:6]), "Países permitidos: " + ", ".join(allowed[:12])
                url = j.get("guid") or j.get("applicationLink") or ""
                jobs[url] = Job("himalayas", url, url, j.get("title", ""), j.get("companyName", ""), loc,
                                _iso(pub if pub else j.get("pubDate")),
                                compose(j.get("title", ""), j.get("companyName", ""), loc,
                                        html_to_text(j.get("description", "")), ["Modalidad: 100% remoto", extra]))
            time.sleep(pause)
            # sort=recent no es estricto: se corta cuando la MAYORÍA de la página ya es vieja.
            if len(batch) < 20 or old_count > len(batch) / 2:
                break
    return list(jobs.values())


_TALENTECA_PAYLOAD = re.compile(r"window\._tk_tamarin_job_ad_search_initial_payload\s*=\s*")


def talenteca_results(html: str) -> tuple[list[dict[str, Any]], int]:
    """Las vacantes y el total de páginas del JSON que Talenteca embebe en su página de resultados."""
    m = _TALENTECA_PAYLOAD.search(html or "")
    if not m:
        return [], 0
    data, _ = json.JSONDecoder().raw_decode(html[m.end():])
    res = (((data.get("payload") or {}).get("search_response") or {}).get("job_ads_results") or {})
    return [r for r in res.get("results") or [] if isinstance(r, dict)], int(res.get("total_pages") or 0)


def _talenteca_job(r: dict[str, Any]) -> Optional[Job]:
    if r.get("is_active") is False or not r.get("job_ad_url"):
        return None
    title = (r.get("title") or r.get("position") or "").strip()
    company = (r.get("official_company_name_or_default") or r.get("company_name") or "").strip()
    raw_loc = (r.get("location") or "").strip()
    remote = bool(re.search(r"remoto|home office", raw_loc, re.IGNORECASE))
    country = r.get("country") or "México"
    loc = f"{raw_loc}, {country}" if raw_loc and country.lower() not in raw_loc.lower() else (raw_loc or country)
    extra = ["Modalidad: 100% remoto" if remote else
             ("Modalidad: Híbrido" if re.search(r"h[ií]brido", raw_loc, re.IGNORECASE) else "Modalidad: Presencial")]
    if r.get("salary_as_text"):
        extra.append(f"Sueldo publicado: {r['salary_as_text']}")
    if r.get("desired_experience_level"):
        extra.append(f"Experiencia: {r['desired_experience_level']}")
    skills = [x for x in r.get("skills") or [] if isinstance(x, str)]
    if skills:
        extra.append("Habilidades: " + ", ".join(skills))
    body = html_to_text(r.get("description_html_safe") or "") or (r.get("description_plain_text") or "")
    pub = r.get("published_at")
    published = _iso(int(pub) / 1000) if str(pub or "").isdigit() else _iso(pub)
    url = r["job_ad_url"].split("&")[0]
    return Job("talenteca", str(r.get("id") or url), url, title, company, loc, published,
               compose(title, company, loc, body, extra))


def fetch_talenteca(get: Getter, cfg: dict) -> list[Job]:
    jobs: dict[str, Job] = {}
    for base in cfg.get("talenteca_pages", []):
        page, pages = 1, 1
        while page <= min(pages, int(cfg.get("talenteca_max_pages", 5))):
            url = base if page == 1 else f"{base}{'&' if '?' in base else '?'}page={page}"
            results, total_pages = talenteca_results(get(url))
            for r in results:
                j = _talenteca_job(r)
                if j:
                    jobs[j.url] = j
            pages = max(total_pages, 1)
            page += 1
            time.sleep(1)
    return list(jobs.values())


FETCHERS: dict[str, Callable[[Getter, dict], list[Job]]] = {
    "getonbrd": fetch_getonbrd, "remotive": fetch_remotive, "remoteok": fetch_remoteok, "wwr": fetch_wwr,
    "greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby,
    "jobicy": fetch_jobicy, "himalayas": fetch_himalayas, "talenteca": fetch_talenteca,
}


# --------------------------------------------------------------------------- qué se buscó

SOURCE_INFO: dict[str, dict[str, str]] = {
    "getonbrd": {"name": "Get on Board", "site": "https://www.getonbrd.com", "kind": "API pública (búsqueda)"},
    "remotive": {"name": "Remotive", "site": "https://remotive.com", "kind": "API pública (categoría)"},
    "remoteok": {"name": "RemoteOK", "site": "https://remoteok.com", "kind": "API pública (todas las recientes)"},
    "wwr": {"name": "We Work Remotely", "site": "https://weworkremotely.com", "kind": "RSS por categoría"},
    "greenhouse": {"name": "Greenhouse", "site": "https://boards.greenhouse.io", "kind": "Tablero público por empresa"},
    "lever": {"name": "Lever", "site": "https://jobs.lever.co", "kind": "Tablero público por empresa"},
    "ashby": {"name": "Ashby", "site": "https://jobs.ashbyhq.com", "kind": "Tablero público por empresa"},
    "jobicy": {"name": "Jobicy", "site": "https://jobicy.com", "kind": "API pública (región, desarrollo)"},
    "himalayas": {"name": "Himalayas", "site": "https://himalayas.app", "kind": "API pública (búsqueda + país)"},
    "talenteca": {"name": "Talenteca", "site": "https://www.talenteca.com", "kind": "Página de resultados (categoría + remoto)"},
}


def search_keys(cfg: dict) -> dict[str, list[str]]:
    """Las «llaves» de cada fuente: términos de búsqueda, categorías, feeds o empresas."""
    return {
        "getonbrd": list(cfg.get("getonbrd_queries", [])),
        "remotive": list(cfg.get("remotive_categories", [])),
        "remoteok": ["todas las recientes"] if cfg.get("remoteok") else [],
        "wwr": list(cfg.get("wwr_feeds", [])),
        "greenhouse": list(cfg.get("greenhouse", [])),
        "lever": list(cfg.get("lever", [])),
        "ashby": list(cfg.get("ashby", [])),
        "jobicy": [f"región: {g}" for g in cfg.get("jobicy_geos", [])]
                  + [f"tag: {t}" for t in cfg.get("jobicy_tags", [])],
        "himalayas": [f"{q} · {cfg.get('himalayas_country', 'Mexico')}" for q in cfg.get("himalayas_queries", [])],
        "talenteca": list(cfg.get("talenteca_pages", [])),
    }


def run_trigger() -> str:
    return "programada" if os.environ.get("XPC_SERVICE_NAME", "").startswith("com.cvgenerator") else "terminal"


# --------------------------------------------------------------------------- vistas y corrida


def load_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        return {**DEFAULT_CONFIG, **json.loads(CONFIG_PATH.read_text(encoding="utf-8"))}
    return dict(DEFAULT_CONFIG)


def seen() -> tuple[set[str], set[str]]:
    urls, hashes = set(), set()
    if SEEN_PATH.exists():
        for line in SEEN_PATH.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            urls.add(e.get("url", ""))
            hashes.add(e.get("content_hash", ""))
    return urls, hashes


def mark_seen(job: Job, h: str, outcome: str) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    with SEEN_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"url": job.url, "content_hash": h, "source": job.source, "title": job.title,
                            "outcome": outcome, "at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False) + "\n")


def http_getter(client: httpx.Client) -> Getter:
    def get(url: str) -> Any:
        r = client.get(url)
        r.raise_for_status()
        if url.endswith(".rss") or "talenteca.com" in url:
            return r.text  # RSS y la página HTML de Talenteca
        return r.json()
    return get


def collect(get: Getter, cfg: dict, sources: Optional[Iterable[str]] = None) -> tuple[list[Job], dict[str, Any]]:
    """Trae de todas las fuentes. Una fuente que falla no tumba las demás."""
    jobs: list[Job] = []
    stats: dict[str, Any] = {}
    state = _load_state()
    now = datetime.now(timezone.utc)
    disabled = set(cfg.get("disabled_sources") or [])
    for name, fn in FETCHERS.items():
        if sources and name not in sources:
            continue
        if name in disabled and not sources:
            continue
        wait = float((cfg.get("min_hours") or {}).get(name, 0))
        last = state.get(name)
        if wait and last and (now - datetime.fromisoformat(last)).total_seconds() < wait * 3600:
            stats[name] = f"omitida (consultada hace menos de {wait:g} h)"
            continue
        try:
            got = fn(get, cfg)
            jobs.extend(got)
            stats[name] = len(got)
            state[name] = now.isoformat()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[discovery] %s falló: %s", name, exc)
            stats[name] = f"error: {exc}"[:200]
    _save_state(state)
    return jobs, stats


def _load_state() -> dict[str, str]:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: dict[str, str]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=1), encoding="utf-8")


TriageFn = Callable[[list[Job]], set[int]]


def select_new(jobs: list[Job], cfg: dict, *, now: Optional[datetime] = None,
               seen_urls: Optional[set[str]] = None, seen_hashes: Optional[set[str]] = None,
               evaluated_hashes: Optional[set[str]] = None,
               triage: Optional[TriageFn] = None) -> tuple[list[tuple[Job, str]], dict[str, int]]:
    """Filtra con reglas fijas. Con ``triage``, el LLM revisa los títulos descartados que pasan todo lo demás."""
    now = now or datetime.now(timezone.utc)
    seen_urls, seen_hashes = seen_urls or set(), seen_hashes or set()
    evaluated_hashes = evaluated_hashes or set()
    counts = {"empresa_bloqueada": 0, "titulo_fuera_de_perfil": 0, "ubicacion_sin_mexico": 0, "vieja": 0, "ya_vista": 0, "texto_corto": 0,
              "rescatadas_por_llm": 0, "nuevas": 0}
    picked: dict[str, tuple[Job, str]] = {}
    title_rejects: list[tuple[Job, str]] = []
    for j in jobs:
        if company_blocked(j.company):
            counts["empresa_bloqueada"] += 1
            continue
        title_ok = title_matches(j.title)
        if location_excluded(j):
            reason = "ubicacion_sin_mexico"
        elif j.published and (now - datetime.fromisoformat(j.published)).total_seconds() > _max_age_days(cfg, j.source) * 86400:
            reason = "vieja"
        elif len(j.text) < 300:
            reason = "texto_corto"
        else:
            reason = ""
        if not title_ok:
            counts["titulo_fuera_de_perfil"] += 1
            if not reason:
                h = content_hash(j.text)
                if not (j.url in seen_urls or h in seen_hashes or h in evaluated_hashes):
                    title_rejects.append((j, h))
            continue
        if reason:
            counts[reason] += 1
            continue
        h = content_hash(j.text)
        if j.url in seen_urls or h in seen_hashes or h in evaluated_hashes or h in picked:
            counts["ya_vista"] += 1
            continue
        picked[h] = (j, h)
    if triage and title_rejects:
        unique = list({h: (j, h) for j, h in title_rejects if h not in picked}.values())
        try:
            keep = triage([j for j, _ in unique])
        except Exception as exc:  # noqa: BLE001 — la red de seguridad nunca tumba la búsqueda
            logger.warning("[discovery] la revisión de títulos con LLM falló: %s", exc)
            keep = set()
        for i in sorted(keep):
            if 0 <= i < len(unique):
                j, h = unique[i]
                j.rescued = True
                picked[h] = (j, h)
                counts["rescatadas_por_llm"] += 1
    out = sorted(picked.values(), key=lambda p: p[0].published, reverse=True)
    counts["nuevas"] = len(out)
    return out, counts


# --------------------------------------------------------------------------- cola de CVs automática

AUTOQUEUE_PATH = CACHE / "discovery_autoqueue.jsonl"
PostFn = Callable[[str, dict], dict]


def _autoqueue_state() -> dict[str, dict[str, Any]]:
    """Último estado por URL: queued (ya está en la cola) o pending (falta encolar)."""
    out: dict[str, dict[str, Any]] = {}
    if AUTOQUEUE_PATH.exists():
        for ln in AUTOQUEUE_PATH.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(ln)
                out[e["url"]] = e
            except (ValueError, KeyError):
                continue
    return out


def _http_post(api_base: str) -> PostFn:
    def post(path: str, body: dict) -> dict:
        r = httpx.post(api_base.rstrip("/") + path, json=body, timeout=30)
        r.raise_for_status()
        return r.json() if r.content else {}
    return post


def auto_queue(admitted: list[dict[str, Any]], post: PostFn) -> list[dict[str, Any]]:
    """Encola las aprobadas (y las que quedaron pendientes antes). Devuelve el resultado por vacante."""
    state = _autoqueue_state()
    todo = {it["url"]: it for it in admitted if it.get("url")}
    for url, e in state.items():
        if e.get("status") == "pending" and url not in todo:
            todo[url] = e
    results = []
    queued_any = False
    for url, it in todo.items():
        if state.get(url, {}).get("status") == "queued":
            continue
        rec = {"url": url, "title": it.get("title", ""), "company": it.get("company", ""), "text": it.get("text", ""),
               "at": datetime.now(timezone.utc).isoformat()}
        try:
            out = post("/v1/queue", {"vacancy_text": it.get("text", ""), "vacancy_url": url,
                                     "company_name": it.get("company") or None})
            rec.update(status="queued", job_id=out.get("job_id") or out.get("id"))
            queued_any = True
        except Exception as exc:  # noqa: BLE001 — backend apagado o cola llena: se reintenta luego
            rec.update(status="pending", error=str(exc)[:200])
        results.append(rec)
    if queued_any:
        try:
            post("/v1/queue/flush", {})  # que no esperen a juntar 5
        except Exception as exc:  # noqa: BLE001
            logger.info("[discovery] flush de la cola no se pudo: %s", exc)
    CACHE.mkdir(parents=True, exist_ok=True)
    with AUTOQUEUE_PATH.open("a", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return [{k: v for k, v in r.items() if k != "text"} for r in results]


# --------------------------------------------------------------------------- red de seguridad con LLM

TRIAGE_PATH = CACHE / "discovery_triage.jsonl"

_TRIAGE_PROMPT = """Eres un filtro de vacantes para un desarrollador Senior Frontend/Fullstack con 7+ años en
React, Angular, Next.js, TypeScript/JavaScript, Node.js/NestJS, React Native y Python. NO trabaja
profesionalmente con Java, C#/.NET, Go, Ruby, PHP, Kotlin ni Swift nativo. Vive en México.

Estos títulos fueron DESCARTADOS por reglas de palabras clave. Rescata SOLO los que valga la pena
leer completos porque el trabajo podría ser frontend, fullstack o mobile con JavaScript/TypeScript
(aunque el título mencione otra tecnología, p. ej. «Go + Next.js + React Native» o «React / .NET»).
No rescates: ventas, soporte, QA manual, datos/ML, DevOps/SRE puros, diseño, gerencia, ni puestos
cuyo stack principal sea solo Java/.NET/Go/Ruby/PHP sin JavaScript. Ante la duda, NO rescates.

Responde solo JSON: {{"keep": [números de los títulos a rescatar]}}

Títulos:
{items}
"""


def _triage_cache() -> dict[str, bool]:
    out: dict[str, bool] = {}
    if TRIAGE_PATH.exists():
        for ln in TRIAGE_PATH.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(ln)
                out[e["url"]] = bool(e["keep"])
            except (ValueError, KeyError):
                continue
    return out


def llm_title_triage(jobs: list[Job], complete: Optional[Callable[[str], str]] = None) -> set[int]:
    """Una sola llamada con todos los títulos nuevos. Cada veredicto se guarda: no se repregunta."""
    cache = _triage_cache()
    ask = [(i, j) for i, j in enumerate(jobs) if j.url not in cache]
    keep = {i for i, j in enumerate(jobs) if cache.get(j.url)}
    if not ask:
        return keep
    if complete is None:
        from .llm import get_cv_llm_backend

        backend = get_cv_llm_backend()
        if not backend.is_configured() or not hasattr(backend, "complete_json"):
            return keep
        from pydantic import BaseModel

        class _TriageOut(BaseModel):
            keep: list[int] = []

        def complete(prompt: str) -> str:
            return backend.complete_json(prompt, _TriageOut, kind="discovery_triage", max_tokens=2048)
    ask = ask[:150]
    lines = "\n".join(f"{n}. {j.title} | {j.company} | {j.location}" for n, (_, j) in enumerate(ask, 1))
    raw = complete(_TRIAGE_PROMPT.format(items=lines))
    m = re.search(r"\{.*\}", raw or "", re.S)
    picked_n = set()
    if m:
        try:
            picked_n = {int(x) for x in json.loads(m.group(0)).get("keep", [])}
        except (ValueError, TypeError):
            picked_n = set()
    CACHE.mkdir(parents=True, exist_ok=True)
    with TRIAGE_PATH.open("a", encoding="utf-8") as f:
        for n, (i, j) in enumerate(ask, 1):
            f.write(json.dumps({"url": j.url, "title": j.title, "keep": n in picked_n,
                                "at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False) + "\n")
            if n in picked_n:
                keep.add(i)
    return keep


class DiscoveryBusy(RuntimeError):
    """Ya hay una búsqueda corriendo (launchd o el botón)."""


DEFAULT_MAX_NEW = 80


def run(**kwargs: Any) -> dict[str, Any]:
    """Una sola búsqueda a la vez entre procesos (launchd, CLI y el botón de la web)."""
    import fcntl

    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / "discovery.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise DiscoveryBusy("Ya hay una búsqueda en curso") from exc
        try:
            return _run(**kwargs)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def refresh_label_page() -> Path:
    from . import label_page

    out = CACHE / "etiquetado-busqueda.html"
    label_page.main(["--since", load_config().get("label_since", "2026-11-14"), "--out", str(out)])
    return out


def last_run() -> Optional[dict[str, Any]]:
    if not RUNS_PATH.exists():
        return None
    lines = [ln for ln in RUNS_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return json.loads(lines[-1]) if lines else None


def _email_row(dry_run: bool) -> dict[str, Any]:
    """Alertas de LinkedIn/Indeed/OCC por correo: no se evalúan (no traen la descripción), quedan pendientes."""
    from . import email_alerts

    row: dict[str, Any] = {"source": "correo", "name": "Alertas por correo", "site": None,
                           "kind": "LinkedIn, Indeed y OCC · IMAP solo lectura",
                           "keys": list(email_alerts.SOURCE_NAMES.values()), "result": 0, "to_evaluate": 0}
    if not email_alerts.configured():
        row["result"] = "sin configurar"
        return row
    if dry_run:
        row["result"] = "omitida (prueba en seco)"
        return row
    try:
        res = email_alerts.collect()
        row.update(result=sum(v["jobs"] for v in res["per_source"].values()), new_leads=res["new"],
                   pending_leads=res["pending"], per_source=res["per_source"])
    except Exception as exc:  # noqa: BLE001 — el correo nunca tumba la búsqueda
        logger.warning("[discovery] correo de alertas falló: %s", exc)
        row["result"] = f"error: {exc}"[:200]
    return row


def all_runs() -> list[dict[str, Any]]:
    """Todas las búsquedas, la más reciente primero (por hora de inicio, no por cuándo se guardaron)."""
    if not RUNS_PATH.exists():
        return []
    out = []
    for ln in RUNS_PATH.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return sorted(out, key=lambda r: r.get("started") or "", reverse=True)


def _with_details(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrega a cada vacante el porqué de su decisión, y reconstruye las vacantes de búsquedas viejas."""
    from . import evaluation_store
    from .profile_gaps import gaps
    from .vacancy_evaluator import explain

    evals = {e["id"]: e for e in evaluation_store._events()  # noqa: SLF001
             if e.get("type") == "evaluation" and e.get("id")}
    newer = {e["rescored_from"]: e["id"] for e in evals.values() if e.get("rescored_from")}
    for r in runs:
        if "items" not in r and r.get("evaluated") and r.get("started") and r.get("finished"):
            r["items"] = [
                {"title": e.get("title") or "", "company": e.get("company_name") or e.get("company") or "",
                 "location": "", "source": "", "url": e.get("vacancy_url") or "", "published": "",
                 "decision": e.get("decision"), "fit_score": e.get("fit_score"), "evaluation_id": e.get("id")}
                for e in evals.values()
                if e.get("source") == SOURCE and r["started"] <= (e.get("created_at") or "") <= r["finished"]
            ]
        for it in r.get("items") or []:
            eid = it.get("evaluation_id") or ""
            hops = 0
            while eid in newer and hops < 20:  # re-puntuada después (p. ej. agregaste tecnologías al perfil)
                eid, hops = newer[eid], hops + 1
            ev = evals.get(eid)
            if not ev:
                continue
            if eid != it.get("evaluation_id"):
                it.update(original_decision=it.get("decision"), original_fit_score=it.get("fit_score"),
                          decision=ev.get("decision"), fit_score=ev.get("fit_score"), evaluation_id=eid,
                          rescored=True)
                if it["original_decision"] == "ERROR":
                    it["retried"] = True
                if not it.get("title"):
                    it["title"] = ev.get("title") or ""
                it.pop("why", None)
            try:
                it.setdefault("why", explain(ev))
                it["gaps"] = gaps(ev)
            except Exception:  # noqa: BLE001
                it.setdefault("why", "")
        if any(it.get("rescored") for it in r.get("items") or []):
            counts: dict[str, int] = {}
            for it in r["items"]:
                counts[it.get("decision") or "ERROR"] = counts.get(it.get("decision") or "ERROR", 0) + 1
            r["decisions"] = counts
    return runs


def retry_errors(started: str, *, evaluate: Optional[Callable[..., dict]] = None, workers: int = 4) -> dict[str, Any]:
    """Vuelve a evaluar las vacantes de una búsqueda que fallaron (p. ej. el LLM no respondió).

    Las vacantes ya vistas no se vuelven a traer en búsquedas futuras, así que sin esto se quedaban en «Error»
    para siempre. La nueva evaluación queda ligada a la fallida (``rescored_from``) y la reemplaza en la lista.
    """
    from . import evaluation_store

    if evaluate is None:
        from .evaluation_routes import evaluate_and_store_sync as evaluate
    run = next((r for r in all_runs() if r.get("started") == started), None)
    if run is None:
        raise KeyError(started)
    run = _with_details([run])[0]
    evals = {e["id"]: e for e in evaluation_store._events()  # noqa: SLF001
             if e.get("type") == "evaluation" and e.get("id")}
    todo = [(it, evals[it["evaluation_id"]]) for it in run.get("items") or []
            if it.get("decision") == "ERROR" and it.get("evaluation_id") in evals
            and (evals[it["evaluation_id"]].get("vacancy_text") or "").strip()]

    def one(pair: tuple[dict, dict]) -> str:
        it, ev = pair
        try:
            r = evaluate(ev["vacancy_text"], source=ev.get("source") or SOURCE, vacancy_url=ev.get("vacancy_url"),
                         company_name=ev.get("company_name"), retry_of=ev["id"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("[discovery] reintento falló para %s: %s", it.get("url"), exc)
            return "ERROR"
        return r.get("decision") or "ERROR"

    with ThreadPoolExecutor(max(1, workers)) as pool:
        decisions = list(pool.map(one, todo))
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d] = counts.get(d, 0) + 1
    # Las aprobadas se encolan en quien llama (el encolado avisa al worker y debe ir en el event loop).
    admitted = [{"text": ev["vacancy_text"], "url": ev.get("vacancy_url"), "company": ev.get("company_name")}
                for (_, ev), d in zip(todo, decisions) if d == "ADMITTED"]
    return {"retried": len(todo), "decisions": counts, "still_failing": counts.get("ERROR", 0), "admitted": admitted}


def recent_runs(limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
    runs = all_runs()[max(0, offset): max(0, offset) + max(1, limit)]
    return _with_details(runs)


def _run(*, max_new: int = DEFAULT_MAX_NEW, dry_run: bool = False, sources: Optional[list[str]] = None,
         get: Optional[Getter] = None, evaluate: Optional[Callable[..., dict]] = None, workers: int = 4,
         trigger: Optional[str] = None, triage: Optional[TriageFn] = None,
         post: Optional[PostFn] = None) -> dict[str, Any]:
    from . import evaluation_store

    cfg = load_config()
    started = datetime.now(timezone.utc).isoformat()
    if get is None:
        client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True)
        get = http_getter(client)
    jobs, fetched = collect(get, cfg, sources)
    s_urls, s_hashes = seen()
    evaluated = {e.get("content_hash") for e in evaluation_store._events()  # noqa: SLF001
                 if e.get("type") == "evaluation" and e.get("decision") != "ERROR"}
    if triage is None and cfg.get("llm_title_triage") and not dry_run and evaluate is None:
        triage = llm_title_triage
    new, counts = select_new(jobs, cfg, seen_urls=s_urls, seen_hashes=s_hashes, evaluated_hashes=evaluated,
                             triage=triage)
    todo = new[:max_new]
    keys = search_keys(cfg)
    passed: dict[str, int] = {}
    for j, _ in todo:
        base = j.source.split(":")[0]
        passed[base] = passed.get(base, 0) + 1
    searched = [
        {"source": name, **SOURCE_INFO.get(name, {"name": name}), "keys": keys.get(name, []),
         "result": fetched[name], "to_evaluate": passed.get(name, 0)}
        for name in FETCHERS if name in fetched
    ]
    searched.append(_email_row(dry_run))
    summary: dict[str, Any] = {"started": started, "trigger": trigger or run_trigger(), "fetched": fetched,
                               "searched": searched, "filter": counts, "max_age_days": cfg.get("max_age_days", 14),
                               "max_age_days_by_source": cfg.get("max_age_days_by_source") or {},
                               "evaluated": 0, "decisions": {}, "items": [], "dry_run": dry_run,
                               "pending_for_next_run": len(new) - len(todo)}
    if dry_run:
        summary["preview"] = [f"{j.source} · {j.title} · {j.company} · {j.location}" for j, _ in todo]
        return summary

    evaluate_is_real = evaluate is None
    if evaluate is None:
        from .evaluation_routes import evaluate_and_store_sync as evaluate

    def one(item: tuple[Job, str]) -> dict[str, Any]:
        job, h = item
        r: dict[str, Any] = {}
        try:
            r = evaluate(job.text, source=SOURCE, vacancy_url=job.url, company_name=job.company) or {}
            decision = r.get("decision", "ERROR")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[discovery] evaluación falló %s: %s", job.url, exc)
            decision = "ERROR"
        if decision != "ERROR":
            mark_seen(job, h, decision)  # los errores se reintentan en la siguiente corrida
        return {"title": job.title, "company": job.company, "location": job.location, "source": job.source,
                "url": job.url, "published": job.published, "decision": decision, "fit_score": r.get("fit_score"),
                "evaluation_id": r.get("id"), "rescued": job.rescued, "_text": job.text}

    with ThreadPoolExecutor(max(1, workers)) as pool:
        items = list(pool.map(one, todo))
    texts = {it["url"]: it.pop("_text") for it in items}
    summary["items"] = items
    if cfg.get("auto_queue_admitted"):
        if post is None and evaluate_is_real:
            post = _http_post(cfg.get("api_base", "http://127.0.0.1:8000"))
        if post is not None:
            admitted = [{**it, "text": texts[it["url"]]} for it in items if it["decision"] == "ADMITTED"]
            queued = auto_queue(admitted, post)
            by_url = {q["url"]: q["status"] for q in queued}
            for it in items:
                if it["url"] in by_url:
                    it["queue"] = by_url[it["url"]]
            summary["queue"] = queued
    decisions = [it["decision"] for it in items]
    for d in decisions:
        summary["decisions"][d] = summary["decisions"].get(d, 0) + 1
    summary["evaluated"] = len(decisions)
    summary["finished"] = datetime.now(timezone.utc).isoformat()
    CACHE.mkdir(parents=True, exist_ok=True)
    with RUNS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return summary


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--max", type=int, default=DEFAULT_MAX_NEW, help="máximo de vacantes nuevas a evaluar con el LLM")
    p.add_argument("--dry-run", action="store_true", help="no llama al LLM ni guarda nada")
    p.add_argument("--sources", nargs="*", choices=sorted(FETCHERS), help="solo estas fuentes")
    p.add_argument("--no-page", action="store_true", help="no regenerar la página de etiquetado")
    args = p.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(BACKEND / ".env")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        summary = run(max_new=args.max, dry_run=args.dry_run, sources=args.sources)
    except DiscoveryBusy as exc:
        print(exc)
        return 0
    print(json.dumps({k: v for k, v in summary.items() if k != "preview"}, ensure_ascii=False, indent=1))
    for line in summary.get("preview", []):
        print("  ", line)
    if not args.dry_run and not args.no_page:
        refresh_label_page()  # solo lo encontrado desde el inicio de la prueba honesta
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
