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


def test_mark_and_unmark_by_cv_and_by_url():
    A.mark("cv1", vacancy_url="https://x/1", via="link")
    assert A.applied_for("cv1", "https://x/1")["via"] == "link"
    assert A.applied_for("cv2-regenerado", "https://x/1")  # otra versión del CV de la misma vacante
    assert A.applied_for("cv3", "https://x/3") is None
    A.mark("cv1", vacancy_url="https://x/1", via="manual", applied=False)
    assert A.applied_for("cv1", "https://x/1") is None and A.applied_for("cv2-regenerado", "https://x/1") is None


def test_history_endpoint_marks_applied(monkeypatch):
    from app import main

    class Rec:
        id, vacancy_url = "cv1", "https://x/1"

    monkeypatch.setattr(main, "get_generated_cv", lambda i: Rec if i == "cv1" else None)
    with TestClient(main.app) as client:
        assert client.post("/v1/history/cv1/applied", json={"via": "link"}).json()["ok"]
        assert client.post("/v1/history/cv1/applied", json={"via": "link"}).json().get("already")  # no duplica
        assert client.post("/v1/history/nope/applied", json={}).status_code == 404
        assert client.post("/v1/history/cv1/applied", json={"applied": False, "via": "manual"}).json()["applied_at"] is None
    assert A.applied_for("cv1", "https://x/1") is None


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
