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


def search_keys(site: str, search_url: str) -> list[str]:
    """Lo que buscaste en esa página: palabras clave y lugar."""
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
        if e.get("type") != "evaluation":
            continue
        if e.get("content_hash") == h or (canon and canonical_url(e.get("vacancy_url")) == canon):
            last = e.get("decision") or "?"
    return last


class Sweep:
    def __init__(self, sweep_id: str, site: str, search_url: str):
        self.id = sweep_id
        self.site = site
        self.search_url = search_url
        self.started = datetime.now(timezone.utc).isoformat()
        self.seen_on_page = 0
        self.already = 0
        self.items: list[dict[str, Any]] = []
        self.pending = 0
        self.finished_requested = False

    def progress(self) -> dict[str, Any]:
        decisions: dict[str, int] = {}
        for it in self.items:
            decisions[it["decision"]] = decisions.get(it["decision"], 0) + 1
        return {"sweep_id": self.id, "seen_on_page": self.seen_on_page, "already_seen": self.already,
                "evaluating": self.pending, "evaluated": len(self.items), "decisions": decisions,
                "queued": sum(1 for it in self.items if it.get("queue") == "queued")}

    def record(self) -> dict[str, Any]:
        """Se guarda igual que una búsqueda automática para verlo en la página Búsquedas."""
        p = self.progress()
        return {
            "started": self.started, "finished": datetime.now(timezone.utc).isoformat(), "trigger": "extension",
            "fetched": {self.site: self.seen_on_page},
            "searched": [{"source": self.site, "name": SITE_NAMES.get(self.site, self.site),
                          "site": self.search_url or None, "kind": "Recorrido en tu navegador (tú resuelves captchas)",
                          "keys": search_keys(self.site, self.search_url), "result": self.seen_on_page,
                          "to_evaluate": len(self.items)}],
            "filter": {"ya_vista": self.already, "nuevas": len(self.items)},
            "evaluated": len(self.items), "decisions": p["decisions"], "items": self.items, "dry_run": False,
        }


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


def save_search(url: str, label: str = "", pages: int = 2) -> dict[str, Any]:
    site = site_of(url)
    if site not in SITE_NAMES:
        raise ValueError("Solo búsquedas de LinkedIn, Indeed u OCC")
    norm = normalize_search_url(url)
    items = saved_searches()
    keys = search_keys(site, norm)
    for it in items:
        if it["url"] == norm:
            it.update(pages=max(1, min(int(pages), 3)), enabled=True)
            _write_saved(items)
            return it
    import uuid

    item = {"id": uuid.uuid4().hex[:10], "site": site, "url": norm, "keys": keys,
            "label": f"{SITE_NAMES[site]} · {' '.join(keys)}" if keys else (label or SITE_NAMES[site]),
            "pages": max(1, min(int(pages), 3)), "enabled": True, "created": datetime.now(timezone.utc).isoformat()}
    items.append(item)
    _write_saved(items)
    return item


def delete_search(search_id: str) -> bool:
    items = saved_searches()
    keep = [it for it in items if it["id"] != search_id]
    _write_saved(keep)
    return len(keep) != len(items)
