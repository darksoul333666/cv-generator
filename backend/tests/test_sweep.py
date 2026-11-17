"""Recorrido semiasistido desde la extensión: sin LLM ni cola real."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app import cv_queue, discovery as D, evaluation_routes, sweep as S

TEXT = "Senior React Developer\nAcme\nRemoto México\n" + "Buscamos React, TypeScript y Node. " * 20


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_EVALUATIONS_FILE", str(tmp_path / "evals.jsonl"))
    monkeypatch.setattr(D, "CACHE", tmp_path)
    monkeypatch.setattr(D, "RUNS_PATH", tmp_path / "runs.jsonl")
    monkeypatch.setattr(D, "CONFIG_PATH", tmp_path / "no-existe.json")


def test_search_keys_from_urls():
    assert S.search_keys("linkedin", "https://www.linkedin.com/jobs/search/?keywords=react%20angular&location=M%C3%A9xico&f_WT=2") == [
        "«react angular»", "en México", "remoto"]
    assert S.search_keys("indeed", "https://mx.indeed.com/jobs?q=frontend&l=Remoto") == ["«frontend»", "en Remoto"]
    assert S.search_keys("occ", "https://www.occ.com.mx/empleos/de-react/") == ["«de react»"]


def test_sweep_evaluates_queues_admitted_and_saves_a_run(monkeypatch):
    from app.main import app

    calls, queued, flushed = [], [], []

    def fake_eval(text, *, source, vacancy_url, company_name):
        calls.append((source, vacancy_url))
        evaluation_routes.evaluation_store._append({"type": "evaluation", "id": f"e{len(calls)}", "content_hash": S.content_hash(text),
                                                    "vacancy_url": vacancy_url, "decision": "ADMITTED", "source": source})
        return {"decision": "ADMITTED", "fit_score": 92.0, "title": "Senior React Developer", "id": f"e{len(calls)}"}

    monkeypatch.setattr(evaluation_routes, "evaluate_and_store_sync", fake_eval)
    monkeypatch.setattr(cv_queue, "enqueue_optimize", lambda text, vacancy_url=None, company_name=None: queued.append(vacancy_url))
    monkeypatch.setattr(cv_queue, "flush_batch", lambda: flushed.append(1))
    with TestClient(app) as client:
        base = {"sweep_id": "s1", "site": "linkedin",
                "search_url": "https://www.linkedin.com/jobs/search/?keywords=react&currentJobId=4012345678"}
        r = client.post("/v1/discovery/sweep/item", json={**base, "vacancy_text": TEXT,
                        "vacancy_url": "https://www.linkedin.com/jobs/search/?keywords=react&currentJobId=4012345678"}).json()
        assert r["status"] == "accepted"
        for _ in range(50):
            if calls:
                break
            time.sleep(0.02)
        # la misma vacante otra vez (ya evaluada): no se vuelve a mandar al LLM
        r2 = client.post("/v1/discovery/sweep/item", json={**base, "vacancy_text": TEXT,
                         "vacancy_url": "https://www.linkedin.com/jobs/view/4012345678/"}).json()
        assert r2["status"] == "seen"
        short = client.post("/v1/discovery/sweep/item", json={**base, "vacancy_text": "corta"})
        assert short.status_code == 400
        for _ in range(50):
            if client.get("/v1/discovery/sweep/s1").json().get("evaluated") == 1:
                break
            time.sleep(0.02)
        fin = client.post("/v1/discovery/sweep/finish", json={"sweep_id": "s1", "seen_on_page": 25}).json()
        assert fin["ok"]
    assert calls == [("sweep", "https://www.linkedin.com/jobs/view/4012345678/")]
    assert queued == ["https://www.linkedin.com/jobs/view/4012345678/"] and flushed == [1]
    run = D.recent_runs()[0]
    assert run["trigger"] == "extension" and run["fetched"] == {"linkedin": 25}
    assert run["searched"][0]["keys"] == ["«react»"] and run["filter"] == {"ya_vista": 1, "nuevas": 1}
    assert run["items"][0]["queue"] == "queued" and run["decisions"] == {"ADMITTED": 1}
