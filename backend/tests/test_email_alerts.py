"""Alertas por correo: sin red ni IMAP (correos de ejemplo)."""
from __future__ import annotations

import pytest

from app import discovery as D
from app import email_alerts as E

LINKEDIN = """
<table><tr><td>
  <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc&refId=x">Senior Frontend Engineer</a>
  <p>Acme Corp</p><p>México · Remoto</p>
  <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trk=apply">Ver empleo</a>
</td></tr><tr><td>
  <a href="https://www.linkedin.com/comm/jobs/view/4099999999/">React Developer</a>
  <p>Globex</p><p>Ciudad de México (Híbrido)</p>
</td></tr></table>
<a href="https://www.linkedin.com/comm/jobs/search?keywords=react">Ver todos los empleos</a>
"""

INDEED = """
<div><a href="https://cts.indeed.com/v3/abc?url=https%3A%2F%2Fmx.indeed.com%2Frc%2Fclk%3Fjk%3D0123456789abcdef%26from%3Dja">
  Desarrollador Angular</a><div>Banco X</div><div>Remoto</div></div>
"""

OCC = '<div><a href="https://www.occ.com.mx/empleo/oferta/20123456-dev-react/">Dev React Sr</a><span>Empresa Y</span><span>CDMX</span></div>'


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "CACHE", tmp_path)
    monkeypatch.setattr(E, "LEADS_PATH", tmp_path / "leads.jsonl")


def test_linkedin_alert_parsing_dedupes_and_ignores_non_jobs():
    jobs = E.parse_alert_html(LINKEDIN)
    assert [(j["job_id"], j["title"], j["company"], j["location"]) for j in jobs] == [
        ("4012345678", "Senior Frontend Engineer", "Acme Corp", "México · Remoto"),
        ("4099999999", "React Developer", "Globex", "Ciudad de México (Híbrido)"),
    ]
    assert jobs[0]["url"] == "https://www.linkedin.com/jobs/view/4012345678/"


def test_indeed_tracking_redirect_and_occ():
    (i,) = E.parse_alert_html(INDEED)
    assert i["source"] == "indeed" and i["url"] == "https://mx.indeed.com/viewjob?jk=0123456789abcdef"
    assert i["title"] == "Desarrollador Angular" and i["company"] == "Banco X"
    (o,) = E.parse_alert_html(OCC)
    assert o["source"] == "occ" and o["job_id"] == "20123456" and o["company"] == "Empresa Y"


def _fake(messages):
    return lambda days: messages


def test_collect_saves_new_once_and_extension_marks_done():
    msgs = [("linkedin", "Nuevos empleos: react", "2026-11-17T12:00:00+00:00", LINKEDIN),
            ("indeed", "Empleos de Angular", "2026-11-17T12:00:00+00:00", INDEED)]
    r = E.collect(fetch=_fake(msgs))
    assert r["new"] == 3 and r["pending"] == 3 and r["per_source"]["linkedin"] == {"emails": 1, "jobs": 2, "new": 2}
    assert E.collect(fetch=_fake(msgs))["new"] == 0  # el mismo correo otra vez no duplica
    # «Generar CV» desde la extensión en la vista de búsqueda de LinkedIn
    assert E.mark_done_by_url("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=react")
    # «No me interesa» en Indeed
    assert E.mark_done_by_url("https://mx.indeed.com/viewjob?jk=0123456789abcdef&from=serp", "discarded")
    status = {x["job_id"]: x["status"] for x in E.leads()}
    assert status == {"4012345678": "done", "4099999999": "new", "0123456789abcdef": "discarded"}
    assert not E.mark_done_by_url("https://www.google.com/")


def test_search_shows_email_row(monkeypatch):
    monkeypatch.delenv("EMAIL_ALERTS_USER", raising=False)
    assert D._email_row(False)["result"] == "sin configurar"
    monkeypatch.setenv("EMAIL_ALERTS_USER", "yo@example.com")
    monkeypatch.setenv("EMAIL_ALERTS_APP_PASSWORD", "x")
    monkeypatch.setattr(E, "fetch_messages", lambda days: [("occ", "Alerta", "2026-11-17T12:00:00+00:00", OCC)])
    row = D._email_row(False)
    assert row["result"] == 1 and row["new_leads"] == 1 and row["pending_leads"] == 1

    def boom(days):
        raise OSError("login falló")

    monkeypatch.setattr(E, "fetch_messages", boom)
    assert D._email_row(False)["result"].startswith("error")
