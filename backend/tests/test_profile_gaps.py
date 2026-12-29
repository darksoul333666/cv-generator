"""«Sí lo sé»: agregar al perfil tecnologías que la vacante pedía y volver a puntuarla sin LLM."""
from __future__ import annotations

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from app import discovery as D
from app import evaluation_store, profile_gaps
from app.profile_store import profile_path, read_profile
from app.vacancy_evaluator import score_extraction

TEXT = (
    "Senior Frontend Developer\nAcme Corp\n"
    "Trabajo 100% remoto para candidatos en México.\n"
    "Requisitos: 5 años de experiencia. React y Quasarion indispensables.\n"
    "Deseable: Zorblex Analytics.\n"
    "Responsabilidades: construir dashboards financieros con React; mejorar el rendimiento de tablas.\n"
)


def ev(value="unspecified", quote=""):
    return {"value": value, "quote": quote}


RAW = {
    "title": ev("Senior Frontend Developer", "Senior Frontend Developer"),
    "company": ev("Acme Corp", "Acme Corp"),
    "role_family": ev("frontend", "Senior Frontend Developer"),
    "years_required": {"years": 5, "quote": "5 años de experiencia"},
    "modality": ev("remote", "100% remoto"),
    "remote_scope": ev("mexico", "candidatos en México"),
    "location": ev(),
    "english": {"level": "unspecified", "requirement": "unspecified", "quote": ""},
    "tech_requirements": [
        {"any_of": ["React"], "requirement": "mandatory", "quote": "React y Quasarion indispensables"},
        {"any_of": ["Quasarion"], "requirement": "mandatory", "quote": "React y Quasarion indispensables"},
        {"any_of": ["Zorblex Analytics"], "requirement": "nice_to_have", "quote": "Deseable: Zorblex Analytics"},
    ],
    "responsibilities": [
        {"text": "dashboards", "quote": "construir dashboards financieros con React", "evidence_ids": ["exp_grainchain"]},
        {"text": "rendimiento", "quote": "mejorar el rendimiento de tablas", "evidence_ids": ["exp_lumston"]},
    ],
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    kb = tmp_path / "kb"
    kb.mkdir()
    shutil.copy2(profile_path(), kb / "master_profile.json")
    monkeypatch.setenv("CV_KB_DIR", str(kb))
    monkeypatch.setenv("CV_EVALUATIONS_FILE", str(tmp_path / "evals.jsonl"))
    monkeypatch.setattr(D, "RUNS_PATH", tmp_path / "runs.jsonl")
    monkeypatch.setattr(D, "AUTOQUEUE_PATH", tmp_path / "autoqueue.jsonl")


def _saved():
    r = score_extraction(RAW, TEXT, read_profile())
    return evaluation_store.save_evaluation(r, source="sweep", vacancy_url="https://x/job/1",
                                            company_name="Acme Corp", vacancy_excerpt=TEXT)


def test_gaps_lists_missing_required_and_nice():
    g = {x["name"]: x for x in profile_gaps.gaps(_saved())}
    assert g["Quasarion"]["kind"] == "required"
    assert g["Zorblex Analytics"]["kind"] == "nice"
    assert "React" not in g


def test_guess_category():
    assert profile_gaps.guess_category("Crashlytics") == "mobile"
    assert profile_gaps.guess_category("Firebase Remote Config") == "mobile"
    assert profile_gaps.guess_category("Pruebas Golden") == "testing"
    assert profile_gaps.guess_category("Docker Compose") == "devops"


def test_add_skills_skips_existing():
    raw = read_profile()
    added, already = profile_gaps.add_skills(raw, [{"name": "React"}, {"name": "Quasarion", "category": "frontend"}])
    assert already == ["React"]
    assert added == [{"name": "Quasarion", "category": "frontend"}]
    assert "Quasarion" in raw["skills"]["frontend"]


def test_endpoint_adds_to_master_and_rescores(monkeypatch):
    from app import main

    before = _saved()
    assert before["decision"] != "ADMITTED"
    queued = []
    monkeypatch.setattr(main, "enqueue_optimize", lambda text, **kw: queued.append(kw) or {"job_id": "j1"})
    monkeypatch.setattr(main, "flush_batch", lambda: {})
    with TestClient(main.app) as client:
        res = client.post("/v1/master-profile/known-skills", json={
            "evaluation_id": before["id"],
            "items": [{"name": "Quasarion"}, {"name": "Zorblex Analytics", "category": "frontend"}]})
    assert res.status_code == 200, res.text
    out = res.json()
    assert [a["name"] for a in out["added"]] == ["Quasarion", "Zorblex Analytics"]
    assert "Quasarion" in json.dumps(read_profile()["skills"])
    assert out["evaluation"]["fit_score"] > before["fit_score"]
    assert out["evaluation"]["gaps"] == []
    if out["evaluation"]["decision"] == "ADMITTED":
        assert queued and queued[0]["vacancy_url"] == "https://x/job/1"

    # la búsqueda muestra la evaluación nueva
    D.RUNS_PATH.write_text(json.dumps({"started": "2026-11-17T01:00:00+00:00", "evaluated": 1, "items": [
        {"title": "v", "evaluation_id": before["id"], "decision": before["decision"],
         "fit_score": before["fit_score"]}]}) + "\n")
    item = D.recent_runs()[0]["items"][0]
    assert item["rescored"] and item["evaluation_id"] == out["evaluation"]["evaluation_id"]
    assert item["original_fit_score"] == before["fit_score"] and item["gaps"] == []


def test_endpoint_rejects_empty_and_unknown():
    from app import main

    with TestClient(main.app) as client:
        assert client.post("/v1/master-profile/known-skills", json={"items": []}).status_code == 400
        assert client.post("/v1/master-profile/known-skills",
                           json={"items": [{"name": "X"}], "evaluation_id": "nope"}).status_code == 404
