"""Vacantes de los correos de alertas de LinkedIn, Indeed y OCC.

Esos sitios no permiten leerlos con programas, pero sus correos de alertas son tuyos. Aquí se leen
por IMAP en SOLO LECTURA (``EXAMINE`` + ``BODY.PEEK``: no se marcan como leídos, no se borran ni se
mueven) y únicamente los mensajes de esos remitentes.

El correo no trae la descripción completa, así que estas vacantes NO pasan por el evaluador: quedan
como «pendientes» para que las abras tú; la extensión hace lo de siempre («Generar CV» o «No me
interesa») y al hacerlo la pendiente se marca como vista.

Configuración en ``backend/.env``::

    EMAIL_ALERTS_IMAP_HOST=imap.gmail.com
    EMAIL_ALERTS_USER=tu_correo@gmail.com
    EMAIL_ALERTS_APP_PASSWORD=contraseña_de_aplicación   # no la contraseña normal
"""
from __future__ import annotations

import email
import imaplib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable, Optional
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

CACHE = Path(__file__).resolve().parent.parent / ".cache"
LEADS_PATH = CACHE / "email_leads.jsonl"
_LOCK = RLock()

SENDERS = {
    "linkedin": ("linkedin.com",),
    "indeed": ("indeed.com", "indeedemail.com"),
    "occ": ("occ.com.mx",),
}
SOURCE_NAMES = {"linkedin": "LinkedIn", "indeed": "Indeed", "occ": "OCC"}


def configured() -> bool:
    return bool(os.environ.get("EMAIL_ALERTS_USER") and os.environ.get("EMAIL_ALERTS_APP_PASSWORD"))


# --------------------------------------------------------------------------- enlaces de vacantes

_LINKEDIN_ID = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*-)?(\d{6,})")
_OCC_ID = re.compile(r"occ\.com\.mx/empleo/oferta/(\d{5,})")


def _unwrap(url: str) -> str:
    """Quita redirecciones de rastreo (``?url=…``, ``?u=…``) que envuelven el enlace real."""
    for _ in range(3):
        q = parse_qs(urlparse(url).query)
        inner = next((q[k][0] for k in ("url", "u", "dest", "redirect", "target") if k in q and q[k][0].startswith("http")),
                     None)
        if not inner:
            break
        url = unquote(inner)
    return url


def job_link(href: str) -> Optional[tuple[str, str, str]]:
    """(fuente, id, URL canónica) si el enlace es de una vacante; None si es otra cosa."""
    url = _unwrap(href or "")
    m = _LINKEDIN_ID.search(url)
    if not m and "linkedin.com/jobs" in url:  # la extensión ve «…/jobs/search/?currentJobId=123»
        m = re.search(r"[?&]currentJobId=(\d{6,})", url)
    if m:
        return "linkedin", m.group(1), f"https://www.linkedin.com/jobs/view/{m.group(1)}/"
    if "indeed." in url:
        q = parse_qs(urlparse(url).query)
        jk = (q.get("jk") or q.get("vjk") or [None])[0]
        if jk and re.fullmatch(r"[0-9a-f]{12,20}", jk):
            return "indeed", jk, f"https://mx.indeed.com/viewjob?jk={jk}"
    m = _OCC_ID.search(url)
    if m:
        return "occ", m.group(1), f"https://www.occ.com.mx/empleo/oferta/{m.group(1)}/"
    return None


_NOISE = re.compile(r"^(?:ver (?:empleo|vacante|todos|más)|view (?:job|all)|apply|postular(?:me|se)?|solicitar|"
                    r"see (?:all|more)|ver ofertas?|easy apply|solicitud sencilla|nuevo|new|promocionado|promoted)\b",
                    re.IGNORECASE)


def _lines(el) -> list[str]:
    out = []
    for t in el.stripped_strings:
        t = re.sub(r"\s+", " ", t).strip(" ·-|")
        if t and not _NOISE.match(t) and len(t) < 160:
            out.append(t)
    return out


def parse_alert_html(html: str) -> list[dict[str, str]]:
    """Vacantes de un correo de alertas: título, empresa y ubicación cuando se pueden leer."""
    soup = BeautifulSoup(html or "", "html.parser")
    found: dict[str, dict[str, str]] = {}
    for a in soup.find_all("a", href=True):
        link = job_link(a["href"])
        if not link:
            continue
        source, jid, url = link
        lead = found.setdefault(url, {"source": source, "job_id": jid, "url": url, "title": "", "company": "",
                                      "location": ""})
        # El bloque más chico que contiene el enlace y algo más de texto: título, empresa, ubicación.
        block = a
        for _ in range(6):
            if block.parent is None:
                break
            block = block.parent
            if len(_lines(block)) >= 2:
                break
        lines = _lines(block)
        title = " ".join(_lines(a)) or (lines[0] if lines else "")
        if title and (not lead["title"] or len(lead["title"]) < 4):
            lead["title"] = title[:200]
        rest = [ln for ln in lines if ln != lead["title"]]
        if rest and not lead["company"]:
            lead["company"] = rest[0][:120]
        if len(rest) > 1 and not lead["location"]:
            lead["location"] = rest[1][:120]
    return [v for v in found.values() if v["title"]]


# --------------------------------------------------------------------------- correo

def _decode(value: str) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:  # noqa: BLE001
        return value or ""


def _html_of(msg: email.message.Message) -> str:
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.get_content_type() == "text/html":
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def fetch_messages(days: int = 3) -> list[tuple[str, str, str, str]]:
    """(fuente, asunto, fecha ISO, html) de los correos de alertas recientes. Solo lectura."""
    host = os.environ.get("EMAIL_ALERTS_IMAP_HOST", "imap.gmail.com")
    user = os.environ["EMAIL_ALERTS_USER"]
    password = os.environ["EMAIL_ALERTS_APP_PASSWORD"]
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL(host) as imap:
        imap.login(user, password)
        imap.select("INBOX", readonly=True)  # EXAMINE: nada se marca como leído
        for source, domains in SENDERS.items():
            for domain in domains:
                ok, data = imap.search(None, "SINCE", since, "FROM", domain)
                if ok != "OK":
                    continue
                for num in (data[0] or b"").split()[-60:]:
                    ok, msg_data = imap.fetch(num, "(BODY.PEEK[])")
                    if ok != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                        continue
                    msg = email.message_from_bytes(msg_data[0][1])
                    try:
                        when = parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc).isoformat()
                    except Exception:  # noqa: BLE001
                        when = datetime.now(timezone.utc).isoformat()
                    out.append((source, _decode(msg.get("Subject", "")), when, _html_of(msg)))
    return out


# --------------------------------------------------------------------------- pendientes

def _events() -> list[dict[str, Any]]:
    if not LEADS_PATH.exists():
        return []
    out = []
    for ln in LEADS_PATH.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _append(events: Iterable[dict[str, Any]]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    with _LOCK, LEADS_PATH.open("a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def leads() -> list[dict[str, Any]]:
    """Estado actual de cada vacante de correo (la más reciente primero)."""
    state: dict[str, dict[str, Any]] = {}
    for e in _events():
        if e.get("type") == "lead":
            state.setdefault(e["url"], {**e, "status": "new"})
        elif e.get("type") == "status" and e.get("url") in state:
            state[e["url"]]["status"] = e["status"]
            state[e["url"]]["status_at"] = e.get("at")
    return sorted(state.values(), key=lambda x: x.get("received_at", ""), reverse=True)


def set_status(url: str, status: str) -> bool:
    known = {x["url"] for x in leads()}
    if url not in known:
        return False
    _append([{"type": "status", "url": url, "status": status, "at": datetime.now(timezone.utc).isoformat()}])
    return True


def mark_done_by_url(page_url: Optional[str], status: str = "done") -> bool:
    """La extensión generó o descartó esa vacante: si venía de un correo, deja de estar pendiente."""
    link = job_link(page_url or "")
    if not link:
        return False
    pending = {x["url"] for x in leads() if x["status"] == "new"}
    return link[2] in pending and set_status(link[2], status)


def collect(days: int = 3, fetch: Optional[Callable[[int], list[tuple[str, str, str, str]]]] = None) -> dict[str, Any]:
    """Lee los correos y guarda las vacantes nuevas. Devuelve conteos por fuente."""
    fetch = fetch or fetch_messages
    messages = fetch(days)
    known = {x["url"] for x in leads()}
    new: list[dict[str, Any]] = []
    per_source = {s: {"emails": 0, "jobs": 0, "new": 0} for s in SENDERS}
    for source, subject, when, html in messages:
        jobs = parse_alert_html(html)
        per_source[source]["emails"] += 1
        per_source[source]["jobs"] += len(jobs)
        for j in jobs:
            if j["url"] in known:
                continue
            known.add(j["url"])
            per_source[j["source"]]["new"] += 1
            new.append({"type": "lead", **j, "alert_subject": subject[:200], "received_at": when})
    _append(new)
    return {"per_source": per_source, "new": len(new), "pending": sum(1 for x in leads() if x["status"] == "new")}
