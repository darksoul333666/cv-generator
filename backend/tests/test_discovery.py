"""Búsqueda en modo sombra: sin red ni LLM (fuentes y evaluador falsos)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app import discovery as D


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_EVALUATIONS_FILE", str(tmp_path / "evals.jsonl"))
    monkeypatch.setattr(D, "CACHE", tmp_path)
    monkeypatch.setattr(D, "SEEN_PATH", tmp_path / "seen.jsonl")
    monkeypatch.setattr(D, "RUNS_PATH", tmp_path / "runs.jsonl")
    monkeypatch.setattr(D, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(D, "TRIAGE_PATH", tmp_path / "triage.jsonl")
    monkeypatch.setattr(D, "AUTOQUEUE_PATH", tmp_path / "autoqueue.jsonl")
    monkeypatch.delenv("EMAIL_ALERTS_USER", raising=False)  # nunca leer correo real en pruebas
    monkeypatch.setitem(D.DEFAULT_CONFIG, "min_hours", {})  # el límite por fuente se prueba aparte
    monkeypatch.setattr(D, "CONFIG_PATH", tmp_path / "no-existe.json")


NOW = datetime(2026, 11, 16, tzinfo=timezone.utc)
BODY = "<p>Buscamos desarrollador con React, TypeScript y Node.</p>" + "<p>Detalle del puesto y responsabilidades.</p>" * 10


def job(title="Frontend Developer (React)", location="Remote", days=1, url="https://x/1", body=BODY, source="remotive"):
    return D.Job(source, url, url, title, "Acme", location, (NOW - timedelta(days=days)).isoformat(),
                 D.compose(title, "Acme", location, D.html_to_text(body)))


@pytest.mark.parametrize("title,ok", [
    ("Senior Frontend Engineer", True), ("Desarrollador Full-Stack", True), ("React Native Developer", True),
    ("Ingeniero de Software Senior", True), ("Java Developer", False), (".NET Engineer", False),
    ("JavaScript Engineer", True), ("Customer Success Engineer", False), ("Data Scientist", False),
    ("Account Executive", False), ("Engineering Manager", False),
])
def test_title_filter(title, ok):
    assert D.title_matches(title) is ok


@pytest.mark.parametrize("loc,excluded", [
    ("USA Only", True), ("Remote, United States", True), ("Chile", True), ("New York, NY (HQ)", True),
    ("Mexico", False), ("LATAM", False), ("LATAM, Europe, USA", False), ("Remote", False), ("", False),
    ("North America", False), ("Anywhere in the World", False), ("Americas", False),
])
def test_location_only_excludes_the_unambiguous(loc, excluded):
    assert D.location_excluded(job(location=loc)) is excluded


def test_html_to_text_keeps_lines_and_bullets():
    txt = D.html_to_text("<p>Requisitos:</p><ul><li>React</li><li>Inglés B2</li></ul>")
    assert "Requisitos:" in txt and "- React" in txt and "- Inglés B2" in txt


def test_select_new_filters_old_seen_and_duplicates():
    a, dup = job(url="https://x/a"), job(url="https://x/a-copia")  # mismo texto en dos URLs
    old = job(url="https://x/old", days=40, title="Frontend Dev")
    seen = job(url="https://x/seen", title="Angular Developer")
    short = job(url="https://x/s", body="<p>corto</p>", title="Fullstack Engineer")
    out, counts = D.select_new([a, dup, old, seen, short, job(title="Java Developer", url="https://x/j")],
                               {"max_age_days": 14}, now=NOW, seen_urls={"https://x/seen"})
    assert [j.url for j, _ in out] == ["https://x/a"]
    assert counts == {"empresa_bloqueada": 0, "titulo_fuera_de_perfil": 1, "ubicacion_sin_mexico": 0, "vieja": 1, "ya_vista": 2,
                      "texto_corto": 1, "rescatadas_por_llm": 0, "nuevas": 1}


def _fake_get(payloads):
    def get(url):
        for key, value in payloads.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(url)
    return get


def test_run_evaluates_marks_seen_and_survives_a_broken_source():
    recent = NOW.isoformat()
    remotive = {"jobs": [{"id": 1, "url": "https://remotive.com/1", "title": "Senior React Developer",
                          "company_name": "Acme", "candidate_required_location": "LATAM",
                          "publication_date": datetime.now(timezone.utc).isoformat(), "description": BODY}]}
    calls = []

    def evaluate(text, *, source, vacancy_url, company_name):
        calls.append((source, vacancy_url))
        return {"decision": "REVIEW"}

    get = _fake_get({"remotive": remotive, "remoteok": RuntimeError("caída")})
    s = D.run(sources=["remotive", "remoteok"], get=get, evaluate=evaluate, workers=1)
    assert calls == [("discovery", "https://remotive.com/1")]
    assert s["decisions"] == {"REVIEW": 1} and s["fetched"]["remotive"] == 1
    assert s["fetched"]["remoteok"].startswith("error")
    # segunda corrida: ya vista, no se vuelve a evaluar
    s2 = D.run(sources=["remotive"], get=get, evaluate=evaluate, workers=1)
    assert s2["evaluated"] == 0 and len(calls) == 1
    assert recent  # noqa


def test_failed_evaluation_is_retried_next_run():
    remotive = {"jobs": [{"id": 2, "url": "https://remotive.com/2", "title": "Fullstack Engineer",
                          "company_name": "Acme", "candidate_required_location": "Worldwide",
                          "publication_date": datetime.now(timezone.utc).isoformat(), "description": BODY}]}
    get = _fake_get({"remotive": remotive})
    D.run(sources=["remotive"], get=get, evaluate=lambda *a, **k: {"decision": "ERROR"}, workers=1)
    s = D.run(sources=["remotive"], get=get, evaluate=lambda *a, **k: {"decision": "ADMITTED"}, workers=1)
    assert s["decisions"] == {"ADMITTED": 1}


def test_dry_run_calls_nothing():
    remotive = {"jobs": [{"id": 3, "url": "https://remotive.com/3", "title": "Frontend Engineer",
                          "company_name": "Acme", "candidate_required_location": "Mexico",
                          "publication_date": datetime.now(timezone.utc).isoformat(), "description": BODY}]}

    def boom(*a, **k):
        raise AssertionError("no debe evaluar")

    s = D.run(sources=["remotive"], get=_fake_get({"remotive": remotive}), evaluate=boom, dry_run=True)
    assert s["preview"] and not D.SEEN_PATH.exists()


def test_getonbrd_parsing():
    data = {"data": [{"id": "fe-react", "links": {"public_url": "https://www.getonbrd.com/jobs/fe-react"},
                      "attributes": {"title": "Frontend React", "description": BODY, "functions": "<p>Hacer cosas</p>",
                                     "remote_modality": "fully_remote", "countries": ["Mexico"],
                                     "location_cities": {"data": []}, "published_at": NOW.timestamp(),
                                     "company": {"data": {"attributes": {"name": "Acme MX"}}}}}]}
    jobs = D.fetch_getonbrd(lambda url: data, {"getonbrd_queries": ["react"]})
    assert len(jobs) == 1 and jobs[0].company == "Acme MX"
    assert "Modalidad: 100% remoto" in jobs[0].text and "Hacer cosas" in jobs[0].text


def test_label_page_includes_discovery(monkeypatch):
    from app import evaluation_store, label_page

    evaluation_store._append({"type": "evaluation", "id": "e1", "content_hash": "h1", "source": "discovery",
                              "decision": "REVIEW", "scoring_version": "x", "created_at": NOW.isoformat()})
    assert [e["id"] for e in label_page.select_evaluations()] == ["e1"]


@pytest.mark.parametrize("countries,expected", [
    (["Remote"], "Modalidad: Remoto (no especifica desde qué país)"),
    (["Chile"], "Modalidad: Remoto solo desde: Chile"),
])
def test_getonbrd_local_remote_does_not_invent_a_country(countries, expected):
    data = {"data": [{"id": "x", "attributes": {"title": "Frontend", "description": BODY, "remote_modality": "remote_local",
                                                "countries": countries, "location_cities": {"data": []},
                                                "published_at": NOW.timestamp(), "company": {}}}]}
    assert expected in D.fetch_getonbrd(lambda url: data, {"getonbrd_queries": ["react"]})[0].text


def test_source_rate_limit_is_respected():
    calls = []

    def get(url):
        calls.append(url)
        return {"jobs": []}

    cfg = {**D.DEFAULT_CONFIG, "min_hours": {"remotive": 6}}
    D.collect(get, cfg, ["remotive"])
    _, stats = D.collect(get, cfg, ["remotive"])
    assert len(calls) == 1 and stats["remotive"].startswith("omitida")


def test_only_one_run_at_a_time(monkeypatch):
    import fcntl

    with (D.CACHE / "discovery.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # simula la corrida de launchd
        with pytest.raises(D.DiscoveryBusy):
            D.run(sources=["remotive"], get=lambda url: {"jobs": []}, evaluate=lambda *a, **k: {})


def test_manual_run_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    from app import discovery_routes
    from app.main import app

    monkeypatch.setattr(D, "run", lambda **k: {"evaluated": 2, "decisions": {"REVIEW": 2}})
    monkeypatch.setattr(D, "refresh_label_page", lambda: D.CACHE / "x.html")
    discovery_routes._state.update(running=False, summary=None, error=None)
    with TestClient(app) as client:
        r = client.post("/v1/discovery/run").json()
        assert r["started"] is True
        for _ in range(50):
            s = client.get("/v1/discovery/status").json()
            if not s["running"]:
                break
            import time

            time.sleep(0.05)
        assert s["summary"] == {"evaluated": 2, "decisions": {"REVIEW": 2}} and s["error"] is None


def test_run_records_what_was_searched_and_found():
    remotive = {"jobs": [{"id": 9, "url": "https://remotive.com/9", "title": "Senior React Developer",
                          "company_name": "Acme", "candidate_required_location": "LATAM",
                          "publication_date": datetime.now(timezone.utc).isoformat(), "description": BODY}]}
    s = D.run(sources=["remotive", "remoteok"], get=_fake_get({"remotive": remotive, "remoteok": []}),
              evaluate=lambda *a, **k: {"decision": "ADMITTED", "fit_score": 91.0, "id": "ev1"},
              workers=1, trigger="manual")
    assert s["trigger"] == "manual"
    rem = next(x for x in s["searched"] if x["source"] == "remotive")
    assert rem["name"] == "Remotive" and rem["keys"] == ["software-dev"] and rem["result"] == 1 and rem["to_evaluate"] == 1
    assert s["items"] == [{"title": "Senior React Developer", "company": "Acme", "location": "LATAM", "source": "remotive",
                           "url": "https://remotive.com/9", "published": s["items"][0]["published"],
                           "decision": "ADMITTED", "fit_score": 91.0, "evaluation_id": "ev1", "rescued": False}]
    assert D.recent_runs()[0]["items"][0]["title"] == "Senior React Developer"


def test_jobicy_and_himalayas_parsing():
    jobicy = {"jobs": [{"id": 5, "url": "https://jobicy.com/jobs/5", "jobTitle": "Frontend Engineer", "companyName": "Acme",
                        "jobGeo": "LATAM", "pubDate": NOW.isoformat(), "jobDescription": BODY}]}
    jobs = D.fetch_jobicy(lambda url: jobicy, {"jobicy_geos": ["latam", "mexico"]})
    assert len(jobs) == 1 and jobs[0].location == "LATAM" and "Modalidad: 100% remoto" in jobs[0].text
    hima = {"jobs": [
        {"title": "React Dev", "companyName": "A", "guid": "https://himalayas.app/a", "pubDate": str(int(NOW.timestamp())),
         "locationRestrictions": ["Mexico", "Brazil"], "description": BODY},
        {"title": "Node Dev", "companyName": "B", "guid": "https://himalayas.app/b", "pubDate": str(int(NOW.timestamp())),
         "locationRestrictions": [], "description": BODY},
    ]}
    a, b = D.fetch_himalayas(lambda url: hima, {"himalayas_queries": ["react"], "himalayas_country": "Mexico"})
    assert a.location == "Mexico (y 1 países más)" and "Países permitidos: incluye Mexico" in a.text
    assert b.location == "Worldwide" and not D.location_excluded(a) and not D.location_excluded(b)


def test_llm_rescues_mixed_stack_titles_only():
    good = job(title="Senior Full-Stack Engineer (Go + Next.JS + React Native)", url="https://x/go")
    java = job(title="Java Backend Developer", url="https://x/java", body=BODY + "<p>Java</p>")
    usa = job(title="Golang Engineer", url="https://x/usa", location="USA Only", body=BODY + "<p>x</p>")
    seen_titles = []

    def triage(cands):
        seen_titles.extend(j.title for j in cands)
        return {i for i, j in enumerate(cands) if "Next" in j.title}

    out, counts = D.select_new([good, java, usa], {"max_age_days": 14}, now=NOW, triage=triage)
    assert [j.url for j, _ in out] == ["https://x/go"] and out[0][0].rescued
    assert counts["rescatadas_por_llm"] == 1 and counts["titulo_fuera_de_perfil"] == 3
    assert "Golang Engineer" not in seen_titles  # lo que otra regla ya descarta ni se le pregunta al LLM


def test_triage_failure_never_breaks_the_search():
    def boom(cands):
        raise RuntimeError("sin cuota")

    out, counts = D.select_new([job(title="Go + React Engineer", url="https://x/g")], {"max_age_days": 14},
                               now=NOW, triage=boom)
    assert out == [] and counts["rescatadas_por_llm"] == 0


def test_triage_verdicts_are_cached():
    calls = []

    def complete(prompt):
        calls.append(prompt)
        return '{"keep": [1]}'

    jobs = [job(title="Go + React Engineer", url="https://x/1"), job(title="Ruby Dev", url="https://x/2")]
    assert D.llm_title_triage(jobs, complete) == {0}
    assert D.llm_title_triage(jobs, complete) == {0} and len(calls) == 1  # segunda vez sale del caché
    assert "1. Go + React Engineer" in calls[0]


def _remotive(*ids):
    return {"jobs": [{"id": i, "url": f"https://remotive.com/{i}", "title": "Senior React Developer", "company_name": "Acme",
                      "candidate_required_location": "LATAM", "publication_date": datetime.now(timezone.utc).isoformat(),
                      "description": BODY + f"<p>{i}</p>"} for i in ids]}


def test_admitted_go_to_cv_queue_and_get_flushed():
    posts = []

    def post(path, body):
        posts.append((path, body.get("vacancy_url")))
        return {"id": "job1"}

    decide = {"https://remotive.com/1": "ADMITTED", "https://remotive.com/2": "REVIEW"}
    s = D.run(sources=["remotive"], get=_fake_get({"remotive": _remotive(1, 2)}), workers=1, post=post,
              evaluate=lambda text, *, source, vacancy_url, company_name: {"decision": decide[vacancy_url]})
    assert posts == [("/v1/queue", "https://remotive.com/1"), ("/v1/queue/flush", None)]
    item = {i["url"]: i for i in s["items"]}
    assert item["https://remotive.com/1"]["queue"] == "queued" and "queue" not in item["https://remotive.com/2"]
    assert "_text" not in item["https://remotive.com/1"]


def test_backend_down_leaves_it_pending_and_retries_next_run():
    def down(path, body):
        raise ConnectionError("backend apagado")

    s = D.run(sources=["remotive"], get=_fake_get({"remotive": _remotive(3)}), workers=1, post=down,
              evaluate=lambda *a, **k: {"decision": "ADMITTED"})
    assert s["queue"][0]["status"] == "pending"
    posts = []

    def up(path, body):
        posts.append((path, body.get("vacancy_url"), bool(body.get("vacancy_text"))))
        return {"id": "job2"}

    D.run(sources=["remotive"], get=_fake_get({"remotive": {"jobs": []}}), workers=1, post=up,
          evaluate=lambda *a, **k: {"decision": "ADMITTED"})
    assert posts[0] == ("/v1/queue", "https://remotive.com/3", True)
    # ya encolada: una tercera corrida no la vuelve a mandar
    posts.clear()
    D.run(sources=["remotive"], get=_fake_get({"remotive": {"jobs": []}}), workers=1, post=up,
          evaluate=lambda *a, **k: {"decision": "ADMITTED"})
    assert posts == []


def test_himalayas_paginates_until_old_and_skips_expired(monkeypatch):
    monkeypatch.setattr(D.time, "sleep", lambda s: None)
    now = int(D.time.time())
    def page(n, age_days, expired=False):
        return [{"title": f"React Dev {n}-{i}", "companyName": "A", "guid": f"https://himalayas.app/{n}/{i}",
                 "pubDate": str(now - age_days * 86400), "expiryDate": str(now - 10 if expired and i == 0 else now + 86400),
                 "locationRestrictions": ["Mexico"], "description": BODY} for i in range(20)]
    pages = {1: page(1, 2, expired=True), 2: page(2, 10), 3: page(3, 20), 4: page(4, 30)}
    asked = []

    def get(url):
        n = int(url.rsplit("page=", 1)[1])
        asked.append(n)
        assert "sort=recent" in url
        return {"jobs": pages.get(n, [])}

    jobs = D.fetch_himalayas(get, {"himalayas_queries": ["react"], "himalayas_country": "Mexico", "max_age_days": 14,
                                   "himalayas_max_pages": 10})
    assert asked == [1, 2, 3]  # la página 3 ya es mayoría vieja (20 días): no sigue
    assert len(jobs) == 59  # 60 menos 1 expirada


def test_himalayas_keeps_what_it_got_when_rate_limited(monkeypatch):
    monkeypatch.setattr(D.time, "sleep", lambda s: None)
    now = int(D.time.time())
    first = [{"title": f"React {i}", "companyName": "A", "guid": f"https://h/{i}", "pubDate": str(now - 86400),
              "locationRestrictions": ["Mexico"], "description": BODY} for i in range(20)]

    def get(url):
        if "page=1" in url and "q=react" in url:
            return {"jobs": first}
        raise RuntimeError("429 Too Many Requests")

    jobs = D.fetch_himalayas(get, {"himalayas_queries": ["react", "angular"], "himalayas_country": "Mexico"})
    assert len(jobs) == 20


def test_disabled_sources_are_not_queried():
    asked = []

    def get(url):
        asked.append(url)
        return {"jobs": []}

    cfg = {**D.DEFAULT_CONFIG, "disabled_sources": ["himalayas"], "jobicy_geos": [], "jobicy_tags": []}
    for name in ("getonbrd_queries", "wwr_feeds", "remotive_categories", "greenhouse", "lever", "ashby"):
        cfg[name] = []
    cfg["remoteok"] = False
    _, stats = D.collect(get, cfg)
    assert "himalayas" not in stats and not any("himalayas" in u for u in asked)
    assert "himalayas" in D.DEFAULT_CONFIG["disabled_sources"]
    assert "wwr" in D.DEFAULT_CONFIG["disabled_sources"]


def test_wwr_is_not_queried_by_default():
    asked = []

    def get(url):
        asked.append(url)
        return {"jobs": []}

    cfg = {**D.DEFAULT_CONFIG, "jobicy_geos": [], "jobicy_tags": []}
    for name in ("getonbrd_queries", "remotive_categories", "greenhouse", "lever", "ashby"):
        cfg[name] = []
    cfg["remoteok"] = False
    _, stats = D.collect(get, cfg)
    assert "wwr" not in stats and not any("weworkremotely" in u for u in asked)


def test_retry_errors_replaces_failed_evaluations():
    from app import evaluation_store

    started = "2026-11-30T14:05:02+00:00"
    evaluation_store._append({"type": "evaluation", "id": "bad", "content_hash": "h1", "source": "sweep",
                              "decision": "ERROR", "vacancy_url": "https://x/1", "vacancy_text": "Frontend React",
                              "created_at": started})
    evaluation_store._append({"type": "evaluation", "id": "ok", "content_hash": "h2", "source": "sweep",
                              "decision": "REVIEW", "vacancy_url": "https://x/2", "vacancy_text": "Otra",
                              "created_at": started})
    items = [{"title": "", "source": "linkedin", "url": "https://x/1", "decision": "ERROR", "evaluation_id": "bad"},
             {"title": "Otra", "source": "linkedin", "url": "https://x/2", "decision": "REVIEW", "evaluation_id": "ok"}]
    D.RUNS_PATH.write_text(json.dumps({"started": started, "finished": started, "evaluated": 2,
                                       "decisions": {"ERROR": 1, "REVIEW": 1}, "items": items}) + "\n")
    calls = []

    def evaluate(text, **kw):
        calls.append((text, kw["retry_of"]))
        ev = {"type": "evaluation", "id": "new", "content_hash": "h1", "source": "sweep", "decision": "ADMITTED",
              "fit_score": 88.0, "title": "Frontend Developer", "rescored_from": kw["retry_of"],
              "vacancy_url": kw["vacancy_url"], "vacancy_text": text, "created_at": started}
        evaluation_store._append(ev)
        return ev

    res = D.retry_errors(started, evaluate=evaluate)
    assert calls == [("Frontend React", "bad")]  # solo la que falló
    assert res["retried"] == 1 and res["decisions"] == {"ADMITTED": 1} and len(res["admitted"]) == 1
    run = D.recent_runs(1)[0]
    fixed = next(it for it in run["items"] if it["url"] == "https://x/1")
    assert fixed["decision"] == "ADMITTED" and fixed["retried"] and fixed["title"] == "Frontend Developer"
    assert run["decisions"] == {"ADMITTED": 1, "REVIEW": 1}
    assert D.retry_errors(started, evaluate=evaluate)["retried"] == 0  # ya no queda nada que reintentar
    with pytest.raises(KeyError):
        D.retry_errors("no-existe", evaluate=evaluate)


def _talenteca_page(results, total_pages=0):
    payload = {"status": "ok", "payload": {"search_response": {"job_ads_results": {
        "total": len(results), "total_pages": total_pages, "results": results}}}}
    return ("<html><script class=\"tk\">window._tk_tamarin_job_ad_search_initial_payload = "
            + json.dumps(payload, ensure_ascii=False) + ";</script></html>")


def _talenteca_ad(i, **kw):
    ad = {"id": f"ad{i}", "title": "Fullstack Developer (React Native)", "company_name": "Direx",
          "location": "Remoto (Home Office)", "country": "México", "salary_as_text": "50000",
          "skills": ["React Native", "Node.js"], "published_at": str(int(NOW.timestamp() * 1000)),
          "job_ad_url": f"https://www.talenteca.com/anuncio?j_id=ad{i}&from_search=true",
          "description_html_safe": "<p>Buscamos dev con <strong>React Native</strong></p><ul><li>TypeScript</li></ul>",
          "is_active": True}
    ad.update(kw)
    return ad


def test_talenteca_reads_the_embedded_results_and_pages(monkeypatch):
    monkeypatch.setattr(D.time, "sleep", lambda s: None)
    base = "https://www.talenteca.com/empleos-de-tecnologia-internet?wt=Remoto"
    pages = {base + "&page=2": _talenteca_page([_talenteca_ad(3)], 2),
             base: _talenteca_page([_talenteca_ad(1), _talenteca_ad(2, is_active=False)], 2)}
    asked = []

    def get(url):
        asked.append(url)
        return pages[url]

    jobs = D.fetch_talenteca(get, {"talenteca_pages": [base], "talenteca_max_pages": 5})
    assert asked == [base, base + "&page=2"]
    assert [j.url for j in jobs] == ["https://www.talenteca.com/anuncio?j_id=ad1",
                                     "https://www.talenteca.com/anuncio?j_id=ad3"]
    j = jobs[0]
    assert (j.source, j.title, j.company) == ("talenteca", "Fullstack Developer (React Native)", "Direx")
    assert j.location == "Remoto (Home Office), México" and not D.location_excluded(j)
    assert "Modalidad: 100% remoto" in j.text and "Habilidades: React Native, Node.js" in j.text
    assert "- TypeScript" in j.text
    assert j.published.startswith(NOW.date().isoformat())


def test_talenteca_without_payload_returns_nothing():
    assert D.talenteca_results("<html>sin resultados</html>") == ([], 0)
    assert D.fetch_talenteca(lambda url: "<html></html>", {"talenteca_pages": ["https://www.talenteca.com/x"]}) == []
