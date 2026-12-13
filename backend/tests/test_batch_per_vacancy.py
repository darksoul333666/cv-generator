"""La cola manda un CV por petición con el prompt por vacante, no un lote con el perfil completo."""

import asyncio

from app.llm.openai_backend import OpenAICvLlmBackend
from app.models import CvDocument


def test_batch_uses_the_per_vacancy_path(monkeypatch):
    backend = OpenAICvLlmBackend("key", "gpt-5.4-mini", "")
    seen: list[str] = []

    def single(vacancy, cv):
        seen.append(vacancy)
        return (cv, 80.0, vacancy, [], [], [], {})

    monkeypatch.setattr(backend, "_tailor_cv_sync", single)
    monkeypatch.setattr(backend, "_tailor_cv_batch_sync", lambda items: (_ for _ in ()).throw(AssertionError("lote")))
    cv = CvDocument(id="b", name="x", email="")
    out = asyncio.run(backend.tailor_cv_batch([("Vacante A", cv), ("Vacante B", cv)]))
    assert sorted(seen) == ["Vacante A", "Vacante B"]
    assert [r[2] for r in out] == ["Vacante A", "Vacante B"]
