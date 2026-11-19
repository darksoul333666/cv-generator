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
        urls = [f"https://www.linkedin.com/jobs/view/40123456{i:02d}/" for i in range(25)]
        k = client.post("/v1/discovery/sweep/known", json={**base, "urls": urls}).json()
        assert k == {"new": urls, "known": 0, "off_profile": 0, "duplicate": 0, "blocked": 0}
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
        fin = client.post("/v1/discovery/sweep/finish", json={"sweep_id": "s1"}).json()
        assert fin["ok"]
    assert calls == [("sweep", "https://www.linkedin.com/jobs/view/4012345678/")]
    assert queued == ["https://www.linkedin.com/jobs/view/4012345678/"] and flushed == [1]
    run = D.recent_runs()[0]
    assert run["trigger"] == "extension" and run["fetched"] == {"linkedin": 25}
    assert run["searched"][0]["keys"] == ["«react»"] and run["filter"] == {"empresa_bloqueada": 0, "titulo_fuera_de_perfil": 0, "repetida": 0, "ya_vista": 1, "nuevas": 1}
    assert run["searched"][0]["to_evaluate"] == 1
    assert run["items"][0]["queue"] == "queued" and run["decisions"] == {"ADMITTED": 1}


def test_saved_searches_crud():
    from app.main import app

    with TestClient(app) as client:
        url = "https://www.linkedin.com/jobs/search/?keywords=react&location=M%C3%A9xico&f_WT=2&currentJobId=4012345678&start=25"
        r = client.post("/v1/discovery/saved-searches", json={"url": url, "pages": 2}).json()
        item = r["item"]
        assert item["site"] == "linkedin" and "currentJobId" not in item["url"] and "start" not in item["url"]
        assert item["label"] == "LinkedIn · «react» en México remoto" and item["expand"] is True
        # la misma búsqueda (otra página de resultados) no se duplica
        client.post("/v1/discovery/saved-searches", json={"url": url.replace("start=25", "start=50"), "pages": 3})
        items = client.get("/v1/discovery/saved-searches").json()["items"]
        assert len(items) == 1 and items[0]["pages"] == 3
        assert client.post("/v1/discovery/saved-searches", json={"url": "https://www.google.com/search?q=x"}).status_code == 400
        assert client.delete(f"/v1/discovery/saved-searches/{item['id']}").json()["ok"]
        assert client.get("/v1/discovery/saved-searches").json()["items"] == []



def test_keyword_expansion_keeps_filters():
    li = "https://www.linkedin.com/jobs/search/?keywords=react&location=M%C3%A9xico&f_WT=2&f_TPR=r86400"
    out = S.expand(li, pages=1, terms=["Angular Developer", "React.js Developer"])
    from urllib.parse import parse_qs, urlparse

    q = parse_qs(urlparse(out[0]["url"]).query)
    assert q["keywords"] == ["Angular Developer"] and q["location"] == ["México"] and q["f_WT"] == ["2"]
    assert q["f_TPR"] == ["r86400"] and out[1]["label"] == "LinkedIn · React.js Developer"
    assert "q=Front-end" in S.with_keyword("https://mx.indeed.com/jobs?q=react&l=Remoto", "Front-end").replace("+", " ") or \
        parse_qs(urlparse(S.with_keyword("https://mx.indeed.com/jobs?q=react&l=Remoto", "Front-end")).query)["q"] == ["Front-end"]
    assert urlparse(S.with_keyword("https://www.occ.com.mx/empleos/de-react/?tm=14", "Desarrollador Angular")).path == \
        "/empleos/de-desarrollador-angular/"


def test_keywords_editable_and_runnable(monkeypatch):
    from app.main import app

    with TestClient(app) as client:
        assert "React.js Developer" in client.get("/v1/discovery/sweep-keywords").json()["keywords"]
        r = client.put("/v1/discovery/sweep-keywords", json={"keywords": ["Frontend", " frontend ", "Angular Developer", ""]})
        assert r.json()["keywords"] == ["Frontend", "Angular Developer"]
        assert client.put("/v1/discovery/sweep-keywords", json={"keywords": []}).status_code == 400
        client.post("/v1/discovery/saved-searches", json={"url": "https://www.linkedin.com/jobs/search/?keywords=react&f_WT=2"})
        client.post("/v1/discovery/saved-searches", json={"url": "https://mx.indeed.com/jobs?q=react&l=Remoto"})
        run = client.get("/v1/discovery/saved-searches/runnable").json()["items"]
        assert [x["label"] for x in run] == ["LinkedIn · Frontend", "LinkedIn · Angular Developer",
                                             "Indeed · Frontend", "Indeed · Angular Developer"]
        # cada término sabe de qué búsqueda guardada viene (para el avance por búsqueda)
        saved = {x["id"]: x["label"] for x in client.get("/v1/discovery/saved-searches").json()["items"]}
        assert len({x["group"] for x in run}) == 2
        assert all(saved[x["group"]] == x["group_label"] for x in run)


def test_known_skips_already_evaluated():
    from app import evaluation_store

    evaluation_store._append({"type": "evaluation", "id": "x", "content_hash": "h", "decision": "REVIEW",
                              "vacancy_url": "https://www.linkedin.com/jobs/view/4011111111/"})
    urls = ["https://www.linkedin.com/jobs/view/4011111111/", "https://www.linkedin.com/jobs/view/4022222222/"]
    assert S.known_urls(urls) == {"https://www.linkedin.com/jobs/view/4011111111/"}


def test_known_skips_off_profile_and_duplicate_cards():
    from app import evaluation_store
    from app.main import app

    evaluation_store._append({"type": "evaluation", "id": "y", "content_hash": "h2", "decision": "REJECTED_GATE",
                              "title": "React + TypeScript Developer - Remote Work", "company_name": "BairesDev",
                              "vacancy_url": "https://www.linkedin.com/jobs/view/4000000001/"})
    u = [f"https://www.linkedin.com/jobs/view/40000000{i:02d}/" for i in range(2, 7)]
    cards = [
        {"url": u[0], "title": "React + TypeScript Developer - Remote Work | REF#305658", "company": "BairesDev"},
        {"url": u[1], "title": "Senior Software Engineer (.NET / C#)", "company": "Nexaminds"},
        {"url": u[2], "title": "Frontend Developer (React & Next.js)", "company": "Integreon"},
        {"url": u[3], "title": "Frontend Developer (React & Next.js) (Empleo verificado)", "company": "Integreon"},
        {"url": u[4], "title": "", "company": ""},  # sin datos de la tarjeta: se abre
    ]
    with TestClient(app) as client:
        r = client.post("/v1/discovery/sweep/known", json={"sweep_id": "s-cards", "site": "linkedin",
                                                           "search_url": "https://www.linkedin.com/jobs/search/?keywords=x",
                                                           "urls": u, "cards": cards}).json()
    assert r["new"] == [u[2], u[4]]
    assert (r["off_profile"], r["duplicate"], r["blocked"]) == (1, 1, 1)


def test_blocked_company_is_never_evaluated():
    from app.main import app

    assert D.company_blocked("BairesDev") and D.company_blocked("Baires Dev LLC")
    assert not D.company_blocked("Integreon")
    text = "React Developer\nBairesDev\n\n" + "Descripción larga de la vacante. " * 20
    with TestClient(app) as client:
        r = client.post("/v1/discovery/sweep/item", json={"sweep_id": "s-block", "site": "linkedin",
                                                          "search_url": "https://www.linkedin.com/jobs/search/?keywords=x",
                                                          "vacancy_url": "https://www.linkedin.com/jobs/view/4099999999/",
                                                          "vacancy_text": text, "company_name": "BairesDev"}).json()
    assert r["status"] == "blocked"


def test_failed_evaluation_is_not_seen():
    """Una evaluación que falló (p. ej. sin créditos) no marca la vacante como vista: se reintenta."""
    from app import evaluation_store

    url = "https://www.linkedin.com/jobs/view/4088888888/"
    text = "Frontend Developer\nAcme\n\n" + "Descripción de la vacante. " * 20
    evaluation_store._append({"type": "evaluation", "id": "err1", "content_hash": S.content_hash(text),
                              "decision": "ERROR", "title": "Frontend Developer", "company_name": "Acme",
                              "vacancy_url": url})
    assert S.already_seen(text, url) is None
    assert S.known_urls([url]) == set()
    assert "frontend developer|acme" not in S.evaluated_title_keys()
