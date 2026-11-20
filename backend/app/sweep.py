"""Recorrido semiasistido: la extensión recorre una página de resultados de LinkedIn/Indeed/OCC en TU
navegador, con tu sesión, y manda cada vacante aquí. Si aparece un captcha o un muro de login, la
extensión se pausa y tú lo resuelves; aquí no se evade nada.

Cada vacante nueva se evalúa en segundo plano (fuente ``sweep``); las ADMITTED pasan a la cola de CVs.
Al terminar, el recorrido se guarda como una búsqueda más (aparece en la página Búsquedas).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import discovery, email_alerts, evaluation_store
from .vacancy_evaluator import content_hash

SOURCE = "sweep"
SITE_NAMES = {"linkedin": "LinkedIn", "indeed": "Indeed", "occ": "OCC"}


def canonical_url(url: Optional[str]) -> str:
    link = email_alerts.job_link(url or "")
    return link[2] if link else (url or "")


def is_indeed_home(url: str) -> bool:
    """El inicio de Indeed («Empleos para ti»): recomendaciones personalizadas, sin términos de búsqueda."""
    u = urlparse(url or "")
    return u.netloc.lower().endswith("indeed.com") and u.path in ("", "/")


def search_keys(site: str, search_url: str) -> list[str]:
    """Lo que buscaste en esa página: palabras clave y lugar."""
    if site == "indeed" and is_indeed_home(search_url):
        return ["recomendados para ti"]
    u = urlparse(search_url or "")
    q = parse_qs(u.query)
    keys: list[str] = []
    if site == "linkedin":
        keys += [f"«{v}»" for v in q.get("keywords", [])]
        keys += [f"en {v}" for v in q.get("location", [])]
        if q.get("f_WT"):
            keys.append({"1": "presencial", "2": "remoto", "3": "híbrido"}.get(q["f_WT"][0], "modalidad"))
    elif site == "indeed":
        keys += [f"«{v}»" for v in q.get("q", [])]
        keys += [f"en {v}" for v in q.get("l", [])]
    elif site == "occ":
        parts = [p for p in u.path.split("/") if p and p not in ("empleos", "empleo")]
        keys += [f"«{unquote(p).replace('-', ' ')}»" for p in parts[:2]]
    return keys or ["(página actual)"]


def already_seen(text: str, url: str) -> Optional[str]:
    """La decisión anterior si esta vacante ya se evaluó (por contenido o por enlace)."""
    h = content_hash(text)
    canon = canonical_url(url)
    last = None
    for e in evaluation_store._events():  # noqa: SLF001
        if e.get("type") != "evaluation" or e.get("decision") == "ERROR":
            continue  # una evaluación que falló (p. ej. sin créditos) no cuenta: se reintenta
        if e.get("content_hash") == h or (canon and canonical_url(e.get("vacancy_url")) == canon):
            last = e.get("decision") or "?"
    return last


class Sweep:
    """Un recorrido de la extensión. Puede abarcar varias búsquedas (una por término): una fila por búsqueda."""

    def __init__(self, sweep_id: str, site: str = "", search_url: str = ""):
        self.id = sweep_id
        self.site = site
        self.started = datetime.now(timezone.utc).isoformat()
        self.rows: dict[str, dict[str, Any]] = {}
        self.already = 0
        self.skipped_known = 0
        self.off_profile = 0
        self.duplicates = 0
        self.blocked = 0
        self.title_keys: Optional[set[str]] = None  # título+empresa ya evaluados o abiertos aquí
        self.items: list[dict[str, Any]] = []
        self.pending = 0
        self.finished_requested = False
        if search_url:
            self.row(site, search_url)

    def row(self, site: str, search_url: str) -> dict[str, Any]:
        r = self.rows.get(search_url)
        if r is None:
            r = self.rows[search_url] = {"site": site or site_of(search_url), "listed": 0, "known": 0, "read": 0,
                                         "sent": 0}
        return r

    @property
    def seen_on_page(self) -> int:
        return sum(r["listed"] or r["read"] for r in self.rows.values())

    def progress(self) -> dict[str, Any]:
        decisions: dict[str, int] = {}
        for it in self.items:
            decisions[it["decision"]] = decisions.get(it["decision"], 0) + 1
        return {"sweep_id": self.id, "seen_on_page": self.seen_on_page, "already_seen": self.already + self.skipped_known,
                "evaluating": self.pending, "evaluated": len(self.items), "decisions": decisions,
                "queued": sum(1 for it in self.items if it.get("queue") == "queued")}

    def record(self) -> dict[str, Any]:
        """Se guarda igual que una búsqueda automática para verlo en la página Búsquedas."""
        p = self.progress()
        fetched: dict[str, int] = {}
        searched = []
        for url, r in self.rows.items():
            fetched[r["site"]] = fetched.get(r["site"], 0) + (r["listed"] or r["read"])
            searched.append({"source": r["site"], "name": SITE_NAMES.get(r["site"], r["site"]), "site": url or None,
                             "kind": "En segundo plano en tu navegador", "keys": search_keys(r["site"], url),
                             "result": r["listed"] or r["read"], "to_evaluate": r["sent"]})
        return {
            "started": self.started, "finished": datetime.now(timezone.utc).isoformat(), "trigger": "extension",
            "fetched": fetched, "searched": searched,
            "filter": {"empresa_bloqueada": self.blocked, "titulo_fuera_de_perfil": self.off_profile, "repetida": self.duplicates,
                       "ya_vista": self.already + self.skipped_known, "nuevas": len(self.items)},
            "evaluated": len(self.items), "decisions": p["decisions"], "items": self.items, "dry_run": False,
        }


def _norm(text: Optional[str]) -> str:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(?(?:empleo )?(?:verificad[oa]|verified|promocionad[oa]|promoted)\)?", " ", t)
    # Copias de la misma vacante con otra referencia (BairesDev: «… - Remote Work | REF#305658»).
    t = re.sub(r"\|?\s*ref\s*#?\s*\d+|\s-\s*remote work\b", " ", t)
    return " ".join(re.sub(r"[^a-z0-9#+.]+", " ", t).split())


def title_company_key(title: Optional[str], company: Optional[str]) -> str:
    t, c = _norm(title), _norm(company)
    return f"{t}|{c}" if t and c else ""


def evaluated_title_keys() -> set[str]:
    """Título+empresa de lo ya evaluado: una misma vacante publicada con otro enlace (p. ej. BairesDev)."""
    keys = set()
    for e in evaluation_store._events():  # noqa: SLF001
        if e.get("type") == "evaluation" and e.get("decision") != "ERROR":
            k = title_company_key(e.get("title"), e.get("company_name") or e.get("company"))
            if k:
                keys.add(k)
    return keys


def triage_cards(cards: list[dict[str, Any]], seen_keys: set[str]) -> dict[str, list[str]]:
    """Lo que se puede descartar sin abrir la vacante, con lo que muestra la tarjeta de la lista.

    - ``off_profile``: el título no es de tu perfil (misma regla que las búsquedas automáticas).
    - ``blocked``: empresa bloqueada (p. ej. BairesDev).
    - ``duplicate``: mismo título y empresa que algo ya evaluado o ya abierto en este recorrido.
    ``seen_keys`` se actualiza con lo que sí se abrirá.
    """
    out: dict[str, list[str]] = {"open": [], "blocked": [], "off_profile": [], "duplicate": []}
    for c in cards:
        url, title = c.get("url") or "", (c.get("title") or "").strip()
        if not url:
            continue
        if discovery.company_blocked(c.get("company")):
            out["blocked"].append(url)
            continue
        if title and not discovery.title_matches(title):
            out["off_profile"].append(url)
            continue
        k = title_company_key(title, c.get("company"))
        if k and k in seen_keys:
            out["duplicate"].append(url)
            continue
        if k:
            seen_keys.add(k)
        out["open"].append(url)
    return out


def known_urls(urls: list[str]) -> set[str]:
    """De estos enlaces, cuáles ya se evaluaron (para no abrirlos otra vez)."""
    wanted = {canonical_url(u): u for u in urls}
    seen = set()
    for e in evaluation_store._events():  # noqa: SLF001
        if e.get("type") == "evaluation" and e.get("decision") != "ERROR":
            c = canonical_url(e.get("vacancy_url"))
            if c in wanted:
                seen.add(wanted[c])
    return seen


def save_record(sweep: Sweep) -> dict[str, Any]:
    rec = sweep.record()
    discovery.CACHE.mkdir(parents=True, exist_ok=True)
    with discovery.RUNS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


# --------------------------------------------------------------------------- búsquedas guardadas

SAVED_NAME = "saved_searches.json"
_DROP_PARAMS = {"currentJobId", "vjk", "jk", "start", "page", "refresh", "origin", "trk", "trackingId", "geoId_ref"}


def _saved_path():
    return discovery.CACHE / SAVED_NAME


def normalize_search_url(url: str) -> str:
    from urllib.parse import urlencode, urlunparse

    u = urlparse(url)
    q = [(k, v) for k, vs in parse_qs(u.query).items() if k not in _DROP_PARAMS for v in vs]
    return urlunparse((u.scheme, u.netloc, u.path, "", urlencode(sorted(q)), ""))


def site_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    for key in SITE_NAMES:
        if key in host or (key == "occ" and "occ.com.mx" in host):
            return key
    return ""


def saved_searches() -> list[dict[str, Any]]:
    try:
        return json.loads(_saved_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _write_saved(items: list[dict[str, Any]]) -> None:
    discovery.CACHE.mkdir(parents=True, exist_ok=True)
    _saved_path().write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def save_search(url: str, label: str = "", pages: int = 1, expand: bool = True) -> dict[str, Any]:
    site = site_of(url)
    if site not in SITE_NAMES:
        raise ValueError("Solo búsquedas de LinkedIn, Indeed u OCC")
    norm = normalize_search_url(url)
    if is_indeed_home(url):
        # Las recomendaciones no llevan términos: se corre tal cual, sin parámetros.
        u = urlparse(url)
        norm, expand = f"{u.scheme}://{u.netloc}/", False
    items = saved_searches()
    keys = search_keys(site, norm)
    for it in items:
        if it["url"] == norm:
            it.update(pages=max(1, min(int(pages), 3)), enabled=True, expand=expand)
            _write_saved(items)
            return it
    import uuid

    item = {"id": uuid.uuid4().hex[:10], "site": site, "url": norm, "keys": keys,
            "label": f"{SITE_NAMES[site]} · {' '.join(keys)}" if keys else (label or SITE_NAMES[site]),
            "pages": max(1, min(int(pages), 3)), "enabled": True, "expand": expand,
            "created": datetime.now(timezone.utc).isoformat()}
    items.append(item)
    _write_saved(items)
    return item


def delete_search(search_id: str) -> bool:
    items = saved_searches()
    keep = [it for it in items if it["id"] != search_id]
    _write_saved(keep)
    return len(keep) != len(items)


# --------------------------------------------------------------------------- términos de búsqueda

KEYWORDS_NAME = "sweep_keywords.json"
DEFAULT_KEYWORDS = [
    "Frontend Developer", "Front-end Developer", "Frontend Engineer", "Front End Engineer",
    "Angular Developer", "Desarrollador Angular", "React Developer", "React JS Developer", "React.js Developer",
    "Desarrollador React", "TypeScript Developer", "JavaScript Developer", "Next.js Developer",
    "React Native Developer", "Full Stack JavaScript", "Fullstack Developer", "Node.js Developer",
    "Desarrollador Frontend", "Desarrollador Full Stack", "Ingeniero de Software Frontend",
]


def keywords() -> list[str]:
    try:
        data = json.loads((discovery.CACHE / KEYWORDS_NAME).read_text(encoding="utf-8"))
        if isinstance(data, list) and data:
            return [str(k) for k in data]
    except (OSError, ValueError):
        pass
    return list(DEFAULT_KEYWORDS)


def set_keywords(items: list[str]) -> list[str]:
    clean: list[str] = []
    for k in items:
        k = " ".join(str(k).split())[:60]
        if k and k.lower() not in {c.lower() for c in clean}:
            clean.append(k)
    if not clean:
        return []  # nunca se guarda una lista vacía
    discovery.CACHE.mkdir(parents=True, exist_ok=True)
    (discovery.CACHE / KEYWORDS_NAME).write_text(json.dumps(clean[:40], ensure_ascii=False, indent=1), encoding="utf-8")
    return clean[:40]


def _slug(text: str) -> str:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def with_keyword(url: str, keyword: str) -> str:
    """La misma búsqueda (lugar, remoto, fecha…) con otras palabras."""
    from urllib.parse import urlencode, urlunparse

    site = site_of(url)
    u = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    path = u.path
    if site == "linkedin":
        q["keywords"] = keyword
    elif site == "indeed":
        q["q"] = keyword
    elif site == "occ":
        path = f"/empleos/de-{_slug(keyword)}/"
    return urlunparse((u.scheme, u.netloc, path, "", urlencode(sorted(q.items())), ""))


def expand(url: str, pages: int = 1, terms: Optional[list[str]] = None) -> list[dict[str, Any]]:
    site = site_of(url)
    if is_indeed_home(url):
        return [{"url": url, "label": "Indeed · recomendados para ti", "pages": pages}]
    return [{"url": with_keyword(url, kw), "label": f"{SITE_NAMES.get(site, site)} · {kw}", "keyword": kw,
             "pages": pages} for kw in (terms or keywords())]


def runnable() -> list[dict[str, Any]]:
    """Lo que la extensión debe recorrer ahora: cada búsqueda guardada × cada término (sin repetir)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in saved_searches():
        if it.get("enabled") is False:
            continue
        parts = expand(it["url"], it.get("pages", 1)) if it.get("expand", True) else \
            [{"url": it["url"], "label": it["label"], "pages": it.get("pages", 1)}]
        for p in parts:
            if p["url"] not in seen:
                seen.add(p["url"])
                # A qué búsqueda guardada pertenece: la extensión muestra el avance de cada una.
                out.append({**p, "group": it["id"], "group_label": it.get("label") or ""})
    return out
