"""Evaluador de vacantes en modo sombra: filtros, citas, puntaje, almacenamiento y endpoints.

El LLM se sustituye por un extractor falso que devuelve hechos fijos. Lo que se prueba es lo
que hace el código con esos hechos: verificar citas, aplicar filtros y calcular el puntaje.
"""

from __future__ import annotations

import json

import pytest

from app import evaluation_store
from app.profile_store import read_profile
from app.vacancy_evaluator import (
    DECISION_ADMITTED,
    DECISION_ERROR,
    DECISION_INSUFFICIENT,
    DECISION_REJECTED_GATE,
    DECISION_REJECTED_SCORE,
    DECISION_REVIEW,
    SCORING_VERSION,
    build_profile_view,
    canon_tech,
    decide,
    evaluate_text,
    verify_quote,
)


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_EVALUATIONS_FILE", str(tmp_path / "evals.jsonl"))
    monkeypatch.delenv("CV_EVALUATOR_SHADOW", raising=False)


@pytest.fixture(scope="module")
def master():
    return read_profile()


BASE_TEXT = (
    "Senior Frontend Developer\nAcme Corp\n"
    "Trabajo 100% remoto para candidatos en México.\n"
    "Requisitos: 5 años de experiencia. React y TypeScript indispensables.\n"
    "Responsabilidades: construir dashboards financieros con React; mejorar el rendimiento de tablas.\n"
    "Inglés intermedio B1.\n"
)


def ev(value="unspecified", quote=""):
    return {"value": value, "quote": quote}


def facts(**over):
    base = {
        "title": ev("Senior Frontend Developer", "Senior Frontend Developer"),
        "company": ev("Acme Corp", "Acme Corp"),
        "role_family": ev("frontend", "Senior Frontend Developer"),
        "years_required": {"years": 5, "quote": "5 años de experiencia"},
        "modality": ev("remote", "100% remoto"),
        "remote_scope": ev("mexico", "candidatos en México"),
        "location": ev(),
        "english": {"level": "B1", "requirement": "mandatory", "quote": "Inglés intermedio B1"},
        "tech_requirements": [
            {"any_of": ["React"], "requirement": "mandatory", "quote": "React y TypeScript indispensables"},
            {"any_of": ["TypeScript"], "requirement": "mandatory", "quote": "React y TypeScript indispensables"},
        ],
        "responsibilities": [
            {"text": "dashboards", "quote": "construir dashboards financieros con React", "evidence_ids": ["exp_grainchain"]},
            {"text": "rendimiento", "quote": "mejorar el rendimiento de tablas", "evidence_ids": ["exp_lumston"]},
        ],
    }
    base.update(over)
    return base


def fake(payload, calls=None):
    def run(prompt: str) -> str:
        if calls is not None:
            calls.append(prompt)
        return json.dumps(payload, ensure_ascii=False)

    return run


def gate(result, name):
    return next(g for g in result["gates"] if g["gate"] == name)


# --------------------------------------------------------------------------- caso base


def test_strong_match_is_admitted_with_evidence(master):
    r = evaluate_text(BASE_TEXT, master, fake(facts()))
    assert r["decision"] == DECISION_ADMITTED
    assert r["fit_score"] > 85
    assert r["scoring_version"] == SCORING_VERSION
    assert all(g["result"] == "PASS" for g in r["gates"])
    assert r["facts"]["quote_failures"] == []
    assert r["components"]["T"]["points"] == 45


# --------------------------------------------------------------------------- regla 4.3 de tecnologías


def tech_case(text_line: str, reqs: list[dict]):
    text = BASE_TEXT + text_line + "\n"
    return text, facts(tech_requirements=reqs)


@pytest.mark.parametrize(
    "line,reqs,expected",
    [
        ("Backend: JavaScript, Java o C#.",
         [{"any_of": ["JavaScript", "Java", "C#"], "requirement": "mandatory", "quote": "JavaScript, Java o C#"}], "PASS"),
        ("Lenguaje: TypeScript o Java.",
         [{"any_of": ["TypeScript", "Java"], "requirement": "mandatory", "quote": "TypeScript o Java"}], "PASS"),
        ("APIs con Node.js o .NET.",
         [{"any_of": ["Node.js", ".NET"], "requirement": "mandatory", "quote": "Node.js o .NET"}], "PASS"),
        ("TypeScript indispensable. Java deseable.",
         [{"any_of": ["TypeScript"], "requirement": "mandatory", "quote": "TypeScript indispensable"},
          {"any_of": ["Java"], "requirement": "nice", "quote": "Java deseable"}], "PASS"),
        ("Java obligatorio.",
         [{"any_of": ["Java"], "requirement": "mandatory", "quote": "Java obligatorio"}], "REJECT"),
        ("C# indispensable.",
         [{"any_of": ["C#"], "requirement": "mandatory", "quote": "C# indispensable"}], "REJECT"),
        (".NET obligatorio.",
         [{"any_of": [".NET"], "requirement": "mandatory", "quote": ".NET obligatorio"}], "REJECT"),
        ("Python obligatorio para scripts.",  # fit-v6: Python es profesional
         [{"any_of": ["Python"], "requirement": "mandatory", "quote": "Python obligatorio"}], "PASS"),
        ("Flask obligatorio.",  # no está en el perfil: resta puntaje, pero no rechaza por filtro
         [{"any_of": ["Flask"], "requirement": "mandatory", "quote": "Flask obligatorio"}], "PASS"),
        ("Spring Boot indispensable.",
         [{"any_of": ["Spring Boot"], "requirement": "mandatory", "quote": "Spring Boot indispensable"}], "REJECT"),
    ],
)
def test_tech_rules_from_spec(master, line, reqs, expected):
    text, payload = tech_case(line, reqs)
    r = evaluate_text(text, master, fake(payload))
    g = gate(r, "G5_tecnologia")
    assert g["result"] == expected, (line, g)
    if expected == "REJECT":
        assert r["decision"] == DECISION_REJECTED_GATE
        assert g["quote"] and verify_quote(g["quote"], text)


def test_java_in_skills_does_not_count_as_yours(master):
    view = build_profile_view(master)
    assert canon_tech("Java") not in view.yours
    assert canon_tech("JavaScript (ES6+)") in view.yours
    assert canon_tech("NodeJS") == canon_tech("Node.js")


# --------------------------------------------------------------------------- citas inventadas


def test_invented_quote_cannot_reject(master):
    """El modelo dice «Java obligatorio» con una cita que no está en el texto: no se rechaza."""
    text = BASE_TEXT + "Se valora conocer Java.\n"
    payload = facts(tech_requirements=[
        {"any_of": ["Java"], "requirement": "mandatory", "quote": "Java es obligatorio para el puesto"},
        {"any_of": ["React"], "requirement": "mandatory", "quote": "React y TypeScript indispensables"},
    ])
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G5_tecnologia")["result"] == "PASS"
    assert any(f["field"] == "tech_requirements" for f in r["facts"]["quote_failures"])
    java = next(t for t in r["facts"]["tech_requirements"] if t["any_of"] == ["Java"])
    assert java["requirement"] == "unverified"


def test_invented_technology_is_dropped(master):
    """Kubernetes no aparece en el texto: se descarta aunque el modelo lo liste."""
    payload = facts(tech_requirements=facts()["tech_requirements"] + [
        {"any_of": ["Kubernetes"], "requirement": "mandatory", "quote": "Kubernetes indispensable"},
    ])
    r = evaluate_text(BASE_TEXT, master, fake(payload))
    assert all("Kubernetes" not in t["any_of"] for t in r["facts"]["tech_requirements"])
    assert r["facts"]["dropped"] == [{"any_of": ["Kubernetes"], "not_in_text": ["Kubernetes"]}]
    assert r["components"]["T"]["points"] == 45


def test_invented_alternative_is_dropped_and_gate_applies(master):
    """El texto dice «Java obligatorio»; el modelo agrega «o Node.js», que no existe en el texto."""
    text = BASE_TEXT.replace("React y TypeScript indispensables", "Java obligatorio") + "Frontend con React.\n"
    payload = facts(tech_requirements=[
        {"any_of": ["Java", "Node.js"], "requirement": "mandatory", "quote": "Java obligatorio"},
    ])
    r = evaluate_text(text, master, fake(payload))
    assert r["facts"]["dropped"][0]["not_in_text"] == ["Node.js"]
    assert gate(r, "G5_tecnologia")["result"] == "REJECT"


def test_invented_onsite_quote_does_not_reject(master):
    payload = facts(modality=ev("onsite", "Trabajo 100% presencial en oficina"))
    r = evaluate_text(BASE_TEXT, master, fake(payload))
    assert gate(r, "G1_modalidad")["result"] == "PASS"
    assert r["facts"]["modality"]["status"] == "rejected_quote"


def test_invented_evidence_ids_do_not_count(master):
    payload = facts(responsibilities=[
        {"text": "dashboards", "quote": "construir dashboards financieros con React", "evidence_ids": ["exp_inventada"]},
    ])
    r = evaluate_text(BASE_TEXT, master, fake(payload))
    resp = r["facts"]["responsibilities"][0]
    assert resp["evidence_ids"] == [] and resp["invalid_ids"] == ["exp_inventada"]
    assert r["components"]["D"]["points"] == 0


def test_many_invented_quotes_send_to_review(master):
    bad = ev("frontend", "cita que no existe en ningún lado")
    payload = facts(role_family=bad, title=bad, company=bad, modality=bad, remote_scope=bad)
    r = evaluate_text(BASE_TEXT, master, fake(payload))
    assert r["decision"] in {DECISION_REVIEW, DECISION_REJECTED_SCORE}
    assert r["decision"] != DECISION_ADMITTED


def test_quote_verification_tolerates_spacing_and_case_only():
    text = "Requisitos:\n  React   y TypeScript  INDISPENSABLES."
    assert verify_quote("react y typescript indispensables", text)
    assert verify_quote("Requisitos: … TypeScript", text)
    assert not verify_quote("React y Angular indispensables", text)
    assert not verify_quote("ab", text)


# --------------------------------------------------------------------------- modalidad ambigua


def test_remote_without_country_passes_with_lower_confidence(master):
    text = BASE_TEXT.replace("Trabajo 100% remoto para candidatos en México.", "Remote position.")
    payload = facts(modality=ev("remote", "Remote position"), remote_scope=ev())
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G2_alcance_remoto")["result"] == "PASS"
    assert r["components"]["M"]["points"] == 5
    assert r["confidence"] < 1


def test_us_company_without_restriction_is_not_us_only(master):
    text = BASE_TEXT + "We are a US-based startup hiring remotely.\n"
    payload = facts(remote_scope=ev("global", "hiring remotely"))
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G2_alcance_remoto")["result"] == "PASS"


def test_us_only_with_explicit_quote_is_rejected(master):
    text = BASE_TEXT + "Candidates must reside in the United States.\n"
    payload = facts(remote_scope=ev("us_only", "must reside in the United States"))
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G2_alcance_remoto")["result"] == "REJECT"
    assert r["decision"] == DECISION_REJECTED_GATE


@pytest.mark.parametrize(
    "city,expected",
    [("Ciudad de México", "PASS"), ("Naucalpan, Edo. Méx.", "PASS"), ("Xalapa, Veracruz", "PASS"),
     ("Puebla", "PASS"), ("Guadalajara, Jalisco", "REJECT"), ("Monterrey", "REJECT")],
)
def test_hybrid_places(master, city, expected):
    text = BASE_TEXT.replace("Trabajo 100% remoto para candidatos en México.", f"Esquema híbrido en {city}.")
    payload = facts(modality=ev("hybrid", "Esquema híbrido"), remote_scope=ev(), location=ev(city, city))
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G3_hibrido")["result"] == expected


def test_hybrid_without_city_is_not_rejected(master):
    text = BASE_TEXT.replace("Trabajo 100% remoto para candidatos en México.", "Modalidad híbrida, 2 días en oficina.")
    payload = facts(modality=ev("hybrid", "Modalidad híbrida"), remote_scope=ev(), location=ev())
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G3_hibrido")["result"] == "UNKNOWN"
    assert r["decision"] != DECISION_REJECTED_GATE


def test_explicit_onsite_is_rejected(master):
    text = BASE_TEXT.replace("Trabajo 100% remoto para candidatos en México.", "Trabajo 100% presencial en Monterrey.")
    payload = facts(modality=ev("onsite", "100% presencial"), remote_scope=ev())
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G1_modalidad")["result"] == "REJECT"


# --------------------------------------------------------------------------- inglés


@pytest.mark.parametrize(
    "line,level,req,expected",
    [
        ("Inglés C1 indispensable.", "C1", "mandatory", "REJECT"),
        ("Fluent English required.", "fluent", "mandatory", "REJECT"),
        ("Inglés avanzado obligatorio.", "avanzado", "mandatory", "REJECT"),
        ("Inglés avanzado deseable.", "advanced", "nice", "PASS"),
        ("Inglés B2 requerido.", "B2", "mandatory", "PASS"),
        ("English: conversational.", "conversational", "mandatory", "PASS"),
    ],
)
def test_english_rules(master, line, level, req, expected):
    text = BASE_TEXT.replace("Inglés intermedio B1.", line)
    payload = facts(english={"level": level, "requirement": req, "quote": line.rstrip(".")})
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G4_ingles")["result"] == expected


def test_nice_to_have_advanced_english_lowers_score(master):
    text = BASE_TEXT.replace("Inglés intermedio B1.", "Inglés avanzado deseable.")
    payload = facts(english={"level": "advanced", "requirement": "nice", "quote": "Inglés avanzado deseable"})
    r = evaluate_text(text, master, fake(payload))
    assert r["components"]["L"]["points"] == 6


# --------------------------------------------------------------------------- información incompleta


def test_very_short_text_is_insufficient_without_llm(master):
    calls: list[str] = []
    r = evaluate_text("Frontend Developer React", master, fake(facts(), calls))
    assert r["decision"] == DECISION_INSUFFICIENT
    assert calls == []


def test_sparse_vacancy_is_not_admitted(master):
    text = "React Developer\nBuscamos desarrollador React para proyecto de e-commerce. Contáctanos para más información."
    payload = {
        "title": ev("React Developer", "React Developer"), "company": ev(), "role_family": ev("frontend", "React Developer"),
        "years_required": {"years": -1, "quote": ""}, "modality": ev(), "remote_scope": ev(), "location": ev(),
        "english": {"level": "unspecified", "requirement": "unspecified", "quote": ""},
        "tech_requirements": [{"any_of": ["React"], "requirement": "mandatory", "quote": "desarrollador React"}],
        "responsibilities": [],
    }
    r = evaluate_text(text, master, fake(payload))
    assert r["decision"] in {DECISION_REVIEW, DECISION_REJECTED_SCORE}
    assert r["confidence"] < 0.8


def test_no_tech_extracted_gives_half_credit(master):
    r = evaluate_text(BASE_TEXT, master, fake(facts(tech_requirements=[])))
    assert r["components"]["T"]["points"] == 22.5
    assert r["decision"] != DECISION_ADMITTED


def test_title_prefilter_skips_llm(master):
    calls: list[str] = []
    text = "Senior Java Developer\nSpring Boot, microservicios, Oracle, Kafka. 6 años de experiencia. Remoto LATAM."
    r = evaluate_text(text, master, fake(facts(), calls))
    assert r["decision"] == DECISION_REJECTED_GATE and r["prefilter"] is True
    assert calls == []


def test_title_prefilter_defers_when_js_is_mentioned(master):
    calls: list[str] = []
    text = "Java Developer\nBackend en Java o Node.js, frontend con React. Remoto para México, 5 años."
    evaluate_text(text, master, fake(facts(), calls))
    assert len(calls) == 1


def test_llm_failure_is_recorded_not_raised(master):
    def boom(prompt):
        raise RuntimeError("429 quota")

    r = evaluate_text(BASE_TEXT, master, boom)
    assert r["decision"] == DECISION_ERROR and "429" in r["error"]


def test_malformed_llm_json_is_error(master):
    r = evaluate_text(BASE_TEXT, master, lambda p: '{"title": 3}')
    assert r["decision"] == DECISION_ERROR


def test_no_backend_is_error(master):
    r = evaluate_text(BASE_TEXT, master, None)
    assert r["decision"] == DECISION_ERROR


# --------------------------------------------------------------------------- umbral estricto


def test_threshold_is_strict(monkeypatch):
    import app.vacancy_evaluator as V

    monkeypatch.setattr(V, "BORDERLINE_HIGH", V.BORDERLINE_LOW)  # sin franja dudosa, para probar solo el umbral
    ok = [{"gate": "G1", "result": "PASS", "rule": "", "quote": ""}]
    assert decide(85.0, 1.0, ok) == DECISION_REJECTED_SCORE
    assert decide(85.04, 1.0, ok) == DECISION_REJECTED_SCORE  # redondea a 85.0
    assert decide(85.1, 1.0, ok) == DECISION_ADMITTED
    assert decide(85.1, 0.5, ok) == DECISION_REVIEW
    assert decide(99, 1.0, [{"gate": "G1", "result": "REJECT", "rule": "", "quote": ""}]) == DECISION_REJECTED_GATE


@pytest.mark.parametrize("score,expected", [
    (79.9, DECISION_REJECTED_SCORE), (79.96, DECISION_REVIEW), (80.0, DECISION_REVIEW), (85.0, DECISION_REVIEW),
    (85.3, DECISION_REVIEW), (86.9, DECISION_REVIEW), (87.0, DECISION_ADMITTED), (95, DECISION_ADMITTED),
])
def test_borderline_scores_go_to_review(score, expected):
    ok = [{"gate": "G1", "result": "PASS", "rule": "", "quote": ""}]
    assert decide(score, 1.0, ok) == expected


def test_borderline_never_overrides_a_gate_reject():
    assert decide(83, 1.0, [{"gate": "G4", "result": "REJECT", "rule": "", "quote": ""}]) == DECISION_REJECTED_GATE


def test_borderline_explanation_says_why():
    from app.vacancy_evaluator import explain

    txt = explain({"decision": DECISION_REVIEW, "fit_score": 83.4, "gates": [], "components": {}})
    assert "cerca del umbral" in txt and "83.4" in txt


# --------------------------------------------------------------------------- almacenamiento y override


def test_store_saves_version_cache_and_override(master, monkeypatch):
    from app import evaluation_routes

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    calls: list[str] = []
    first = evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="test", extract=fake(facts(), calls))
    again = evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="test", extract=fake(facts(), calls))
    assert len(calls) == 1 and again.get("cached") is True and again["id"] == first["id"]

    saved = evaluation_store.get_evaluation(first["id"])
    assert saved["scoring_version"] == SCORING_VERSION and saved["shadow"] is True
    assert saved["gates"] and saved["components"] and "quote_failures" in saved["facts"]

    ov = evaluation_store.record_override(first["id"], reason="Me interesa la empresa")
    assert ov["manual"] is True and ov["decision"] == "force_generate"
    assert evaluation_store.manual_override_for(first["content_hash"])["reason"] == "Me interesa la empresa"
    assert evaluation_store.list_evaluations(10)[0]["manual_override"]["id"] == ov["id"]


def test_errors_are_not_served_from_cache(master, monkeypatch):
    from app import evaluation_routes

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="t", extract=lambda p: (_ for _ in ()).throw(RuntimeError("x")))
    calls: list[str] = []
    r = evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="t", extract=fake(facts(), calls))
    assert len(calls) == 1 and r["decision"] == DECISION_ADMITTED


# --------------------------------------------------------------------------- endpoints y no-interferencia


def test_endpoints(master, monkeypatch):
    from fastapi.testclient import TestClient

    from app import evaluation_routes
    from app.main import app

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    monkeypatch.setattr(evaluation_routes, "default_extractor", lambda: (fake(facts()), {"provider": "fake"}))
    client = TestClient(app)
    r = client.post("/v1/evaluate", json={"vacancy_text": BASE_TEXT, "source": "test"})
    assert r.status_code == 200 and r.json()["decision"] == DECISION_ADMITTED
    eid = r.json()["id"]
    assert client.get(f"/v1/evaluations/{eid}").status_code == 200
    assert client.get("/v1/evaluations").json()["items"][0]["id"] == eid
    o = client.post(f"/v1/evaluations/{eid}/override", json={"reason": "decisión manual"})
    assert o.status_code == 200 and o.json()["manual"] is True
    assert client.post("/v1/evaluations/nope/override", json={"reason": "abc"}).status_code == 404


def test_queue_does_not_evaluate_when_shadow_disabled(monkeypatch):
    from app import evaluation_routes

    called = []
    monkeypatch.setattr(evaluation_routes, "_safe_evaluate", lambda *a: called.append(a))
    evaluation_routes.schedule_shadow_evaluation(BASE_TEXT, vacancy_url=None, company_name=None)
    assert called == []


def test_shadow_scheduling_never_raises_without_loop(monkeypatch):
    from app import evaluation_routes

    monkeypatch.setenv("CV_EVALUATOR_SHADOW", "1")
    # Sin event loop corriendo: debe tragarse el error, no romper el encolado.
    evaluation_routes.schedule_shadow_evaluation(BASE_TEXT, vacancy_url=None, company_name=None)


# --------------------------------------------------------------------------- vocabulario (fit-v2)


@pytest.mark.parametrize(
    "name,min_credit,max_credit",
    [
        ("Node and React", 1.0, 1.0),          # ambas tuyas
        ("React and Go", 0.75, 0.75),          # React=1, Go=0.5 por la tabla de equivalencias del repo
        ("CSS/SCSS", 1.0, 1.0),                # cualquiera
        ("CSS", 1.0, 1.0),                     # CSS3 en el perfil
        ("RESTful APIs", 1.0, 1.0),            # REST APIs en el perfil
        ("relational databases", 1.0, 1.0),    # concepto → PostgreSQL/MySQL
        ("AWS", 1.0, 1.0),                     # concepto → AWS S3, Lambda…
        ("Cloud Messaging", 0.75, 0.75),       # nombre parcial de Firebase Cloud Messaging
        ("Java", 0.0, 0.5),                    # nunca crédito por parecerse a JavaScript
        ("Cloudflare", 0.0, 0.0),              # «cloud» solo vale como palabra completa
        ("SQL Server", 0.0, 0.5),
        ("Amazon S3", 1.0, 1.0),               # = AWS S3; nunca «nombre parcial» de SageMaker
        ("Amazon SQS", 0.5, 0.5),              # servicio AWS no usado: misma nube
        ("EC2", 1.0, 1.0),                     # = AWS EC2 del perfil
        ("APIs / servicios REST", 1.0, 1.0),   # fit-v5: concepto → REST APIs
        ("APIs", 1.0, 1.0),
        ("API Gateway", 1.0, 1.0),             # sigue siendo AWS API Gateway, no el concepto
        ("Android", 1.0, 1.0),                 # fit-v5: projects[].platforms
        ("pipelines de CI/CD", 1.0, 1.0),      # fit-v5: CI/CD no se parte en «CI» y «CD»
        ("Relational and NoSQL databases", 1.0, 1.0),
        ("Cloud-based applications", 1.0, 1.0),
        ("Azure DevOps", 0.0, 0.75),           # «devops» solo como palabra completa
        ("iOS", 1.0, 1.0),
    ],
)
def test_tech_vocabulary_credit(master, name, min_credit, max_credit):
    from app.vacancy_evaluator import _credit

    view = build_profile_view(master)
    credit, how = _credit(name, view)
    assert min_credit <= credit <= max_credit, (name, credit, how)


def test_unspecified_requirement_counts_for_score_not_gate(master):
    text = BASE_TEXT + "Conocimiento de Java.\n"
    payload = facts(tech_requirements=[
        {"any_of": ["React"], "requirement": "unspecified", "quote": "React y TypeScript indispensables"},
        {"any_of": ["Java"], "requirement": "unspecified", "quote": "Conocimiento de Java"},
    ])
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G5_tecnologia")["result"] == "PASS"
    assert len(r["components"]["T"]["detail"]) == 2


def test_role_family_falls_back_to_title(master):
    text = BASE_TEXT.replace("Senior Frontend Developer", "Ingeniero Líder de Software JavaScript")
    payload = facts(title=ev("Ingeniero Líder de Software JavaScript", "Ingeniero Líder de Software JavaScript"),
                    role_family=ev())
    r = evaluate_text(text, master, fake(payload))
    assert "deducido del título" in r["components"]["R1"]["detail"]
    assert r["components"]["R1"]["points"] >= 7


def test_rescore_without_llm_when_only_scoring_version_changes(master, monkeypatch):
    from app import evaluation_routes

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    calls: list[str] = []
    first = evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="t", extract=fake(facts(), calls))
    monkeypatch.setattr(evaluation_routes, "SCORING_VERSION", "fit-test-next")
    again = evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="t", extract=fake(facts(), calls))
    assert len(calls) == 1, "re-puntuar no debe volver a llamar al LLM"
    assert again["rescored_from"] == first["id"]
    assert again["raw_extraction"] == first["raw_extraction"]
    assert again["vacancy_text"] == BASE_TEXT


# --------------------------------------------------------------------------- casos reales (fit-v3)


def test_es6_plus_is_not_split(master):
    from app.vacancy_evaluator import _credit

    assert _credit("JavaScript (ES6+)", build_profile_view(master))[0] == 1.0


@pytest.mark.parametrize(
    "line,quote",
    [
        # Descripción del stack, no requisito (vacante real «Senior Software Engineer»).
        ("Our backend services are built primarily in TypeScript and Java.",
         "built primarily in TypeScript and Java"),
        # Lista con «or similar» (vacante real «Senior Software Engineer (Fullstack) - Mexico City»).
        ("Experience across TypeScript, Java, Node, with React, or similar is a strong signal.",
         "Experience across TypeScript, Java, Node, with React, or similar"),
    ],
)
def test_nonprofessional_next_to_core_tech_is_unknown_not_reject(master, line, quote):
    text = BASE_TEXT + line + "\n"
    payload = facts(tech_requirements=facts()["tech_requirements"] + [
        {"any_of": ["Java"], "requirement": "mandatory", "quote": quote},
    ])
    r = evaluate_text(text, master, fake(payload))
    g = gate(r, "G5_tecnologia")
    assert g["result"] == "UNKNOWN", g
    assert r["decision"] in {DECISION_REVIEW, DECISION_REJECTED_SCORE}


def test_home_office_quote_cannot_support_hybrid(master):
    """Vacante real «Front End Architect (Remote in México)»: «Home Office» clasificado como híbrido."""
    text = BASE_TEXT + "Capgemini · Aguascalientes, Ags. • Home Office (Desde casa)\n"
    payload = facts(modality=ev("hybrid", "Aguascalientes, Ags. • Home Office (Desde casa)"),
                    location=ev("Aguascalientes, Ags.", "Aguascalientes, Ags."))
    r = evaluate_text(text, master, fake(payload))
    assert r["facts"]["modality"]["status"] == "unsupported_quote"
    assert all(g["gate"] != "G3_hibrido" for g in r["gates"])
    assert r["decision"] != DECISION_REJECTED_GATE


def test_presencial_with_remote_days_is_not_onsite(master):
    from app.vacancy_evaluator import modality_supported

    assert modality_supported("onsite", "Modalidad: 100% presencial")
    assert not modality_supported("onsite", "3 días presencial, 2 remoto")
    assert modality_supported("hybrid", "Híbrido (2 días en oficina)")
    assert not modality_supported("hybrid", "Home Office (Desde casa)")


# --------------------------------------------------------------------------- fit-v5 (calibración)


@pytest.mark.parametrize(
    "quote,llm_level,expected",
    [
        # Casos reales en los que el LLM bajó el nivel.
        ("Fluent English (written and spoken) at a B2 level or higher", "B2", "REJECT"),
        ("Inglés conversacional fluido (indispensable)", "B1", "REJECT"),
        ("Inglés avanzado conversacional", "B2", "REJECT"),
        ("Inglés bilingüe", "B2", "REJECT"),
        # Con cota baja aceptable no se escala; «intermedio/avanzado» se acepta.
        ("Inglés intermedio/avanzado", "advanced", "PASS"),
        ("Inglés B2 o avanzado", "advanced", "PASS"),
        ("Inglés intermedio", "B1", "PASS"),
        # Negación: no se interpreta «fluido» como requisito.
        ("Inglés fluido no es indispensable", "B1", "PASS"),
    ],
)
def test_english_level_follows_the_quote(master, quote, llm_level, expected):
    text = BASE_TEXT.replace("Inglés intermedio B1.", quote + ".")
    payload = facts(english={"level": llm_level, "requirement": "mandatory", "quote": quote})
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G4_ingles")["result"] == expected, r["facts"]["english"]


def test_english_override_is_recorded(master):
    quote = "Fluent English at a B2 level or higher"
    text = BASE_TEXT.replace("Inglés intermedio B1.", quote + ".")
    r = evaluate_text(text, master, fake(facts(english={"level": "B2", "requirement": "mandatory", "quote": quote})))
    eng = r["facts"]["english"]
    assert eng["llm_value"] == "B2" and eng["value"] == "fluent" and "fluent" in eng["override"]


def test_english_override_needs_a_verified_quote(master):
    # Cita inventada: no se usa para escalar el nivel ni para rechazar.
    payload = facts(english={"level": "B1", "requirement": "mandatory", "quote": "Fluent English required"})
    r = evaluate_text(BASE_TEXT, master, fake(payload))
    assert gate(r, "G4_ingles")["result"] != "REJECT"


def test_talent_community_goes_to_review(master):
    text = BASE_TEXT + "Join our Talent Community. This is not an active job opening.\n"
    r = evaluate_text(text, master, fake(facts()))
    assert r["decision"] == DECISION_REVIEW
    assert gate(r, "G0_vacante_activa")["result"] == "UNKNOWN"


def test_talent_community_still_rejected_by_hard_gate(master):
    text = BASE_TEXT.replace("Inglés intermedio B1.", "Inglés C1 indispensable.") + "Talent community.\n"
    payload = facts(english={"level": "C1", "requirement": "mandatory", "quote": "Inglés C1 indispensable"})
    r = evaluate_text(text, master, fake(payload))
    assert r["decision"] == DECISION_REJECTED_GATE


def test_ordinary_vacancy_is_not_a_talent_pool(master):
    r = evaluate_text(BASE_TEXT, master, fake(facts()))
    assert not any(g["gate"] == "G0_vacante_activa" for g in r["gates"])
    assert r["decision"] == DECISION_ADMITTED


def test_python_is_professional_but_policy_can_restore_it(master):
    assert canon_tech("Python") in build_profile_view(master).yours
    strict = {**master, "evaluationPolicy": {"nonProfessionalTechs": ["Java", "C#", ".NET", "Python"]}}
    assert canon_tech("Python") not in build_profile_view(strict).yours


def test_python_title_is_not_prefiltered(master):
    calls: list[str] = []
    evaluate_text("Senior Python Developer\nDjango, PostgreSQL, AWS. Remoto México. 5 años de experiencia.",
                  master, fake(facts(), calls))
    assert len(calls) == 1


def test_talent_community_tech_list_is_not_a_hard_requirement(master):
    text = BASE_TEXT + "Talent Community. Experience may include technologies such as Java.\n"
    reqs = facts()["tech_requirements"] + [
        {"any_of": ["Java"], "requirement": "mandatory", "quote": "technologies such as Java"}]
    r = evaluate_text(text, master, fake(facts(tech_requirements=reqs)))
    assert r["decision"] == DECISION_REVIEW
    assert gate(r, "G5_tecnologia")["result"] == "UNKNOWN"


# --------------------------------------------------------------------------- página de etiquetado a ciegas


def test_label_page_hides_verdict_and_keeps_latest_per_vacancy(master, monkeypatch):
    from app import evaluation_routes, label_page

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="queue", extract=fake(facts()))
    evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="queue", extract=fake(facts()), use_cache=False)
    evaluation_routes.evaluate_and_store_sync(BASE_TEXT + "otra", source="history", extract=fake(facts()))
    evals = label_page.select_evaluations("queue")
    assert len(evals) == 1
    page = label_page.build_page(evals)
    assert '<div class="reveal" hidden>' in page and "Admitida" in page
    assert len(label_page.select_evaluations("all")) == 2


# --------------------------------------------------------------------------- botón «No me interesa»


def test_discard_records_label_and_hides_verdict(master, monkeypatch):
    from fastapi.testclient import TestClient

    from app import evaluation_routes
    from app.main import app

    calls: list[tuple] = []
    monkeypatch.setattr(evaluation_routes, "_safe_evaluate", lambda *a: calls.append(a))
    client = TestClient(app)
    r = client.post("/v1/discard", json={"vacancy_text": BASE_TEXT, "vacancy_url": "https://example.com/job/1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and "decision" not in body and "fit_score" not in body  # a ciegas
    labels = evaluation_store.user_labels()
    assert labels[body["content_hash"]]["label"] == "no"
    assert calls and calls[0][3] == "discard"
    assert client.post("/v1/discard", json={"vacancy_text": "corto"}).status_code == 400


def test_label_page_prefills_discarded_as_no(master, monkeypatch):
    from app import evaluation_routes, label_page
    from app.vacancy_evaluator import content_hash

    monkeypatch.setattr(evaluation_routes, "_master", lambda: master)
    # Ya evaluada antes desde el historial: la etiqueta la incluye aunque la fuente no sea «discard».
    evaluation_routes.evaluate_and_store_sync(BASE_TEXT, source="history", extract=fake(facts()))
    evaluation_store.record_user_label(content_hash(BASE_TEXT), label="no", via="extension")
    evals = label_page.select_evaluations()
    assert len(evals) == 1 and evals[0]["_user_label"] == "no"
    assert 'data-pre="no"' in label_page.build_page(evals)


# --------------------------------------------------------------------------- explicación en lenguaje claro


def test_explain_says_why(master):
    from app.vacancy_evaluator import explain

    ok = evaluate_text(BASE_TEXT, master, fake(facts()))
    assert explain(ok).startswith("Se aprueba con")
    text = BASE_TEXT.replace("Inglés intermedio B1.", "Inglés C1 indispensable.")
    gate_r = evaluate_text(text, master, fake(facts(english={"level": "C1", "requirement": "mandatory",
                                                             "quote": "Inglés C1 indispensable"})))
    assert "Inglés C1 indispensable" in explain(gate_r)
    stack = "Stack obligatorio: React, Elixir, Haskell y Erlang."
    reqs = [{"any_of": [t], "requirement": "mandatory", "quote": stack.rstrip(".")}
            for t in ["React", "Elixir", "Haskell", "Erlang"]]
    low = evaluate_text(BASE_TEXT + stack + "\n", master, fake(facts(tech_requirements=reqs)))
    assert low["decision"] == DECISION_REJECTED_SCORE
    msg = explain(low)
    assert "necesita más de 85" in msg and "Elixir" in msg


# --------------------------------------------------------------------------- fit-v7 (prueba a ciegas)


@pytest.mark.parametrize(
    "name,min_credit",
    [
        ("React Hooks", 1.0), ("Functional Components", 1.0), ("Reactive Forms", 1.0), ("FormArray", 1.0),
        ("interceptors HTTP", 1.0), ("standalone components", 1.0), ("inject()", 1.0), ("AJAX", 1.0),
        ("JSON", 1.0), ("Diseño responsivo", 1.0), ("Git", 1.0), ("bases de datos SQL", 1.0),
        ("React Navigation v6+", 1.0),            # versión ignorada
        ("Angular 16 o superior", 1.0),
        ("Angular Signals", 0.9),                  # contiene tu «Signals»
    ],
)
def test_fundamentals_of_what_you_know_count(master, name, min_credit):
    from app.vacancy_evaluator import _credit

    credit, how = _credit(name, build_profile_view(master))
    assert credit >= min_credit, (name, credit, how)


@pytest.mark.parametrize("name", ["Drupal", "Kubernetes", "Elixir", "Apache Tomcat", "JSP"])
def test_unrelated_tech_still_missing(master, name):
    from app.vacancy_evaluator import _credit

    assert _credit(name, build_profile_view(master))[0] <= 0.5


def test_fundamentals_need_the_parent_skill(master):
    from app.vacancy_evaluator import _credit

    only_react = {**master, "skills": {"frontend": ["React"]}, "experience": [], "projects": []}
    view = build_profile_view(only_react)
    assert _credit("Reactive Forms", view)[0] == 0.0  # de Angular, que este perfil no tiene; «React» no cuenta
    assert _credit("React Hooks", view)[0] == 1.0


@pytest.mark.parametrize("city", ["Santa Fe, CDMX", "Polanco", "Estado de México", "Toluca", "Coyoacán"])
def test_hybrid_anywhere_in_cdmx_and_edomex(master, city):
    text = BASE_TEXT.replace("Trabajo 100% remoto para candidatos en México.", f"Esquema híbrido en {city}.")
    payload = facts(modality=ev("hybrid", "Esquema híbrido"), remote_scope=ev(), location=ev(city, city))
    r = evaluate_text(text, master, fake(payload))
    assert gate(r, "G3_hibrido")["result"] == "PASS"


def test_spanish_vacancy_without_english_is_not_doubtful(master):
    text = BASE_TEXT.replace("Inglés intermedio B1.\n", "")
    r = evaluate_text(text, master, fake(facts(english={"level": "unspecified", "requirement": "", "quote": ""})))
    assert r["components"]["L"]["conf"] == 1.0


def test_english_vacancy_without_level_keeps_low_confidence(master):
    text = ("Senior Frontend Developer\nAcme Corp\nWe are looking for a developer to join our team. "
            "You will work with React and TypeScript, and you will be part of the product team.\n"
            "100% remote for candidates in Mexico. 5 years of experience.\n")
    payload = facts(english={"level": "unspecified", "requirement": "", "quote": ""},
                    modality=ev("remote", "100% remote"), remote_scope=ev("mexico", "candidates in Mexico"),
                    years_required={"years": 5, "quote": "5 years of experience"},
                    tech_requirements=[{"any_of": ["React"], "requirement": "mandatory", "quote": "React and TypeScript"}],
                    responsibilities=[])
    r = evaluate_text(text, master, fake(payload))
    assert r["components"]["L"]["conf"] == 0.5


# --------------------------------------------------------------------------- fit-v8 (estabilidad)

EN_TEXT = ("Senior Frontend Developer\nAcme Corp\nWe are looking for a developer to join our team. "
           "You will work with React and TypeScript, and you will be part of the product team.\n"
           "100% remote for candidates in Mexico. 5 years of experience.\n")


def _en_payload(**kw):
    base = dict(english={"level": "unspecified", "requirement": "", "quote": ""},
                modality=ev("remote", "100% remote"), remote_scope=ev("mexico", "candidates in Mexico"),
                years_required={"years": 5, "quote": "5 years of experience"},
                tech_requirements=[{"any_of": ["React"], "requirement": "mandatory", "quote": "React and TypeScript"}],
                responsibilities=[])
    base.update(kw)
    return facts(**base)


def test_english_line_found_even_if_llm_missed_it(master):
    text = EN_TEXT + "Excellent English communication skills.\n"
    r = evaluate_text(text, master, fake(_en_payload()))
    assert r["decision"] == "REJECTED_GATE"
    assert "Excellent English" in r["facts"]["english"]["quote"]


def test_desirable_english_line_is_not_a_gate(master):
    text = EN_TEXT + "Fluent English is a plus.\n"
    r = evaluate_text(text, master, fake(_en_payload()))
    assert r["facts"]["english"]["requirement"] == "nice"
    assert r["decision"] != "REJECTED_GATE"


def test_negated_english_line_is_ignored(master):
    text = EN_TEXT + "Advanced English not required.\n"
    r = evaluate_text(text, master, fake(_en_payload()))
    assert r["facts"]["english"]["status"] == "unspecified"


def test_desirable_quote_downgrades_mandatory(master):
    text = BASE_TEXT + "Java (deseable).\n"
    payload = facts(tech_requirements=[{"any_of": ["Java"], "requirement": "mandatory", "quote": "Java (deseable)"}])
    r = evaluate_text(text, master, fake(payload))
    java = [t for t in r["facts"]["tech_requirements"] if "Java" in t["any_of"]][0]
    assert java["requirement"] == "nice" and java["llm_requirement"] == "mandatory"
    assert r["decision"] != "REJECTED_GATE"


@pytest.mark.parametrize("name", ["Decorators", "Dependency Injection", "Routing", "Services", "Components", "Props"])
def test_more_angular_react_fundamentals(master, name):
    from app.vacancy_evaluator import _credit

    assert _credit(name, build_profile_view(master))[0] == 1.0


@pytest.mark.parametrize("name,credit", [
    ("Styling (SCSS)", 1.0), ("Frameworks modernos (React, Vue)", 1.0), ("Express (Node.js)", 1.0),
    ("Drupal (PHP CMS)", 0.0),
])
def test_parenthesis_counts_any_side(master, name, credit):
    from app.vacancy_evaluator import _credit

    assert _credit(name, build_profile_view(master))[0] == credit


@pytest.mark.parametrize("name,base", [("Ubuntu", "Linux"), ("Bash scripting", "Linux"),
                                        ("AI-assisted coding", "Cursor"), ("Desktop apps", "Electron")])
def test_fit_v11_fundamentals(master, name, base):
    from app.vacancy_evaluator import _credit

    with_base = {**master, "skills": {**master["skills"], "tools": [base]}}
    without = {**master, "skills": {"frontend": ["React"]}, "experience": [], "projects": []}
    assert _credit(name, build_profile_view(with_base))[0] == 1.0
    assert _credit(name, build_profile_view(without))[0] < 1.0


# --- G6_carril: solo tus cuatro carriles -------------------------------------------------------

def _lane(title, family="unspecified", mandatory=()):
    from app.vacancy_evaluator import lane_gate

    facts = {
        "title": {"value": title, "quote": title, "status": "verified"},
        "role_family": {"value": family},
        "tech_requirements": [{"requirement": "mandatory", "any_of": list(mandatory)}] if mandatory else [],
    }
    return lane_gate(facts)["result"]


def test_lane_rejects_out_of_lane_titles():
    for title in ("Staff Software Engineer", "Senior Principal Platform Engineer", "Engineering Manager - FDE MX",
                  "Senior Laravel developer", "Developer Java", "Senior Automation Tester in JavaScript",
                  "Desarrollador Python", "Senior Software Engineer .NET / C#",
                  "Head de Ingeniería de Soluciones", "Head of Engineering", "Directora de Tecnología",
                  "Full Stack Developer (.NET / C#)", "Senior Vue Developer", "Desarrollador Ionic",
                  "Senior Python Developer (Django)"):
        assert _lane(title) == "REJECT", title


def test_lane_keeps_your_lanes():
    for title in ("Senior Frontend Engineer", "Senior Python Full-Stack Developer (Next.js, React, AWS)",
                  "Desarrollador React Native Senior", "AI Engineer (LLM, RAG)", "Angular Developer",
                  "Full-Stack Software Engineer (React + Python)", "Mobile App Developer (Flutter / React Native)",
                  "Senior Backend Engineer (FastAPI)", "Tech Lead Fullstack Engineer"):
        assert _lane(title) == "PASS", title


def test_lane_node_backend_is_a_lane():
    assert _lane("Backend NestJs Developer (LATAM)", "backend", ["Node.js", "NestJS"]) == "PASS"
    assert _lane("Backend Developer (Senior)", "backend", ["Go"]) == "REJECT"


def test_error_explains_the_cause():
    from app.vacancy_evaluator import explain

    expired = {"decision": "ERROR", "error": 'HTTPStatusError: 401 {"code": "expired_secret_key"}'}
    assert explain(expired) == "No se pudo evaluar (error del LLM: la API key venció o no es válida)."
    assert explain({"decision": "ERROR"}) == "No se pudo evaluar (error del LLM)."
