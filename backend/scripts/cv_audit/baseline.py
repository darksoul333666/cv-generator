"""Genera CVs para un conjunto fijo de vacantes con el código actual y guarda todo el rastro.

No escribe en el historial de la app. Por cada vacante guarda en ``<out>/<id>.json``:
el CV final, las notas, y cada llamada al modelo (tipo, prompt, respuesta cruda y tokens).
Si el archivo ya existe, la vacante se salta (se puede reanudar).

Uso (desde backend/):
    .venv/bin/python scripts/cv_audit/baseline.py --out .cache/baseline/v0 --limit 1
    .venv/bin/python scripts/cv_audit/baseline.py --out .cache/baseline/v0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.vacancy_pipeline import run_match_for_blob, run_tailor_optimize  # noqa: E402

CALLS: list[dict] = []
_original_post = httpx.Client.post


def _recording_post(self, url, *args, **kwargs):  # type: ignore[no-untyped-def]
    """Guarda prompt, respuesta y tokens de cada llamada al modelo."""
    started = time.time()
    response = _original_post(self, url, *args, **kwargs)
    body = kwargs.get("json") or {}
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        data = {"raw_text": response.text[:2000]}
    messages = body.get("messages") or []
    CALLS.append(
        {
            "url": str(url),
            "status": response.status_code,
            "seconds": round(time.time() - started, 1),
            "model": body.get("model"),
            "prompt": messages[-1]["content"] if messages else "",
            "response": ((data.get("choices") or [{}])[0].get("message") or {}).get("content") if isinstance(data, dict) else None,
            "usage": data.get("usage") if isinstance(data, dict) else None,
        }
    )
    return response


httpx.Client.post = _recording_post  # type: ignore[method-assign]


def _kind(prompt: str) -> str:
    if prompt.startswith("You are a professional CV editor"):
        return "proofread"
    if prompt.startswith("Translate each string in ITEMS"):
        return "translate"
    return "tailor"


async def run_one(vacancy: dict) -> dict:
    CALLS.clear()
    started = time.time()
    match = await run_match_for_blob(vacancy["vacancy_text"])
    result = await run_tailor_optimize(vacancy["vacancy_text"], match.cv)
    calls = [{**c, "kind": _kind(c["prompt"])} for c in CALLS]
    tokens_in = sum((c.get("usage") or {}).get("prompt_tokens") or 0 for c in calls)
    tokens_out = sum((c.get("usage") or {}).get("completion_tokens") or 0 for c in calls)
    return {
        "vacancy": {k: vacancy[k] for k in ("id", "history_id", "title", "company", "lane", "locale")},
        "seconds": round(time.time() - started, 1),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "calls": calls,
        "result": result.model_dump(mode="json"),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vacancies", default=".cache/baseline/vacancies.json")
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    vacancies = json.loads(Path(args.vacancies).read_text(encoding="utf-8"))
    done = 0
    for vacancy in vacancies:
        target = out / f"{vacancy['id']}.json"
        if target.exists():
            continue
        if args.limit and done >= args.limit:
            break
        try:
            record = await run_one(vacancy)
        except Exception as exc:  # noqa: BLE001 - una vacante fallida no detiene el lote
            print(f"[baseline] {vacancy['id']} falló: {exc}", flush=True)
            continue
        target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        done += 1
        print(
            f"[baseline] {vacancy['id']} {vacancy['lane']}/{vacancy['locale']} · {record['seconds']}s · "
            f"llamadas={len(record['calls'])} · tokens in={record['tokens_in']} out={record['tokens_out']}",
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
