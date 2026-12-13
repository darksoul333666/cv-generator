"""Vuelve a armar los CVs de una línea base con el código actual, sin llamar al modelo.

Reusa lo que el modelo respondió en la línea base (la llamada «tailor») y lo pasa por el
armado actual. La traducción y el corrector se reproducen con sus respuestas guardadas cuando
reciben exactamente los mismos textos; si no, se omiten y se marca en ``replay_gaps``.
Sirve para medir cambios del código (habilidades, validación, compuerta) gratis.

Uso (desde backend/):
    .venv/bin/python scripts/cv_audit/replay.py --base .cache/baseline/v0 --out .cache/baseline/v0-replay
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.compact_master import load_compact_profile  # noqa: E402
from app.llm.parse_json import parse_json_object  # noqa: E402
from app.llm.prompts import build_proofread_prompt, build_translation_prompt  # noqa: E402
from app.llm.result_pack import pack_optimizer  # noqa: E402
from app.llm.schemas import OptimizerOut  # noqa: E402
from app.locale_util import detect_vacancy_locale  # noqa: E402
from app.compact_master import protected_terms  # noqa: E402
from app.vacancy_pipeline import run_match_for_blob  # noqa: E402


def _items(prompt: str) -> str:
    """La parte del prompt con los textos (lo que sigue al último «ITEMS»), para empatar
    aunque cambie la lista de nombres protegidos."""
    return prompt.rsplit("ITEMS", 1)[-1].strip()


def _saved(calls: list[dict], kind: str) -> dict[str, str]:
    return {_items(c["prompt"]): c["response"] for c in calls if c.get("kind") == kind}


async def replay(record: dict, vacancy_text: str, master: dict, gaps: list[str]) -> dict:
    calls = record["calls"]
    tailor = next(c for c in calls if c["kind"] == "tailor")
    data = OptimizerOut.model_validate(parse_json_object(tailor["response"], context="replay")).model_dump()
    locale = detect_vacancy_locale(vacancy_text)
    protected = protected_terms(master)
    translations, proofreads = _saved(calls, "translate"), _saved(calls, "proofread")

    def translator(texts: list[str], loc: str) -> list[str]:
        raw = translations.get(_items(build_translation_prompt(texts, loc, protected)))
        if raw is None:
            gaps.append("translate")
            raise RuntimeError("sin traducción guardada para estos textos")
        return [str(x) for x in parse_json_object(raw, context="replay")["items"]]

    def proofreader(texts: list[str], loc: str, hints: list[list[str]]) -> list[str]:
        raw = proofreads.get(_items(build_proofread_prompt(texts, loc, protected, hints)))
        if raw is None:
            gaps.append("proofread")
            raise RuntimeError("sin corrección guardada para estos textos")
        items = parse_json_object(raw, context="replay")["items"]
        return [str(i.get("text") if isinstance(i, dict) else i) for i in items]

    match = await run_match_for_blob(vacancy_text)
    cv, *_rest, meta = pack_optimizer(data, match.cv, master, locale, vacancy_text, provider="replay", model="replay",
                                      translator=translator, proofreader=proofreader)
    return {"cv": cv.model_dump(mode="json"), "raw_meta": meta}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--vacancies", default=".cache/baseline/vacancies.json")
    parser.add_argument("--old-skills", action="store_true",
                        help="Arma habilidades como antes del 2026-12-10 (para validar que el replay reproduce v0)")
    args = parser.parse_args()
    if args.old_skills:
        import app.llm.cv_builder as builder

        original = builder.build_stack_from_master
        builder.build_stack_from_master = lambda m, v, overlay=None, shown_text=None: original(m, v, overlay=overlay)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    by_id = {v["id"]: v for v in json.loads(Path(args.vacancies).read_text(encoding="utf-8"))}
    master = load_compact_profile()
    for path in sorted(Path(args.base).glob("*.json")):
        if path.name == "audit.json":
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        gaps: list[str] = []
        result = await replay(record, by_id[record["vacancy"]["id"]]["vacancy_text"], master, gaps)
        new = {**record, "result": result, "replay_gaps": sorted(set(gaps)), "calls": [], "tokens_in": 0, "tokens_out": 0}
        (out / path.name).write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[replay] {path.stem} · sin repetir: {', '.join(new['replay_gaps']) or 'nada'}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
