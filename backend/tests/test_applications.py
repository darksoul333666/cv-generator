"""Postulaciones (abrir el enlace desde Historial) y búsquedas paginadas con el porqué."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import applications as A
from app import discovery as D


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_APPLICATIONS_FILE", str(tmp_path / "apps.jsonl"))
    monkeypatch.setenv("CV_EVALUATIONS_FILE", str(tmp_path / "evals.jsonl"))
    monkeypatch.setattr(D, "RUNS_PATH", tmp_path / "runs.jsonl")


def test_opening_link_is_not_applied_until_confirmed():
    A.set_status("cv1", vacancy_url="https://x/1", status="opened", via="link")
    assert A.status_for("cv1", "https://x/1")["status"] == "opened"
    A.set_status("cv1", vacancy_url="https://x/1", status="applied")
    # otra versión del CV de la misma vacante
    assert A.status_for("cv2-regenerado", "https://x/1")["status"] == "applied"
    assert A.status_for("cv3", "https://x/3") is None
    A.set_status("cv1", vacancy_url="https://x/1", status="pending")
    assert A.status_for("cv1", "https://x/1") is None and A.status_for("cv2-regenerado", "https://x/1") is None


def test_blocked_and_declined_with_reason():
    A.set_status("cv1", vacancy_url="https://x/1", status="blocked", reason="link_down", note="404")
    st = A.status_for("cv1", "https://x/1")
    assert (st["status"], st["reason"], st["note"]) == ("blocked", "link_down", "404")
    A.set_status("cv1", vacancy_url="https://x/1", status="declined", reason="not_interested")
    assert A.status_for("cv1", "https://x/1")["status"] == "declined"
    with pytest.raises(ValueError):
        A.set_status("cv1", vacancy_url="", status="nope")
    with pytest.raises(ValueError):
        A.set_status("cv1", vacancy_url="", status="blocked", reason="nope")


def test_legacy_events_are_read_honestly():
    A._append({"type": "applied", "cv_id": "a", "vacancy_url": "https://x/a", "via": "link", "at": "2026-11-17T01:00:00"})
    A._append({"type": "applied", "cv_id": "b", "vacancy_url": "https://x/b", "via": "manual", "at": "2026-11-17T01:00:00"})
    assert A.status_for("a", "https://x/a")["status"] == "opened"  # abrir el enlace nunca se confirmó
    assert A.status_for("b", "https://x/b")["status"] == "applied"


def test_history_endpoints(monkeypatch):
    from app import main

    class Rec:
        id, vacancy_url = "cv1", "https://x/1"

    monkeypatch.setattr(main, "get_generated_cv", lambda i: Rec if i == "cv1" else None)
    with TestClient(main.app) as client:
        assert client.post("/v1/history/cv1/application", json={"status": "opened", "via": "link"}).json()["status"] == "opened"
        assert client.post("/v1/history/nope/application", json={"status": "applied"}).status_code == 404
        assert client.post("/v1/history/cv1/application", json={"status": "bad"}).status_code == 400
        r = client.post("/v1/history/cv1/application", json={"status": "blocked", "reason": "needs_signup"}).json()
        assert r["status"] == "blocked" and r["reason"] == "needs_signup"
        assert client.post("/v1/history/cv1/application", json={"status": "applied"}).json()["status"] == "applied"
        # abrir otra vez el enlace de una ya postulada no la regresa a «por confirmar»
        assert client.post("/v1/history/cv1/application", json={"status": "opened", "via": "link"}).json()["already"]
    assert A.status_for("cv1", "https://x/1")["status"] == "applied"


def test_runs_newest_first_paginated_with_why(monkeypatch):
    from app import evaluation_store

    monkeypatch.setattr("app.vacancy_evaluator.explain", lambda ev: f"porque {ev['decision']}")
    evaluation_store._append({"type": "evaluation", "id": "e1", "decision": "REJECTED_GATE", "content_hash": "h"})
    rows = [{"started": f"2026-11-17T0{i}:00:00+00:00", "evaluated": 1,
             "items": [{"title": f"v{i}", "evaluation_id": "e1", "decision": "REJECTED_GATE"}]} for i in range(5)]
    # se guardan desordenados (un recorrido de la extensión se guarda al terminar)
    D.RUNS_PATH.write_text("\n".join(json.dumps(r) for r in [rows[1], rows[4], rows[0], rows[3], rows[2]]) + "\n")
    page1 = D.recent_runs(limit=2, offset=0)
    page2 = D.recent_runs(limit=2, offset=2)
    assert [r["items"][0]["title"] for r in page1] == ["v4", "v3"]
    assert [r["items"][0]["title"] for r in page2] == ["v2", "v1"]
    assert page1[0]["items"][0]["why"] == "porque REJECTED_GATE"
