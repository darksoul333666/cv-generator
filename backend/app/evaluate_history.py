"""Evalúa en modo sombra las vacantes del historial y exporta un CSV para calibrar.

Uso (desde ``backend/``):

    .venv/bin/python -m app.evaluate_history --limit 20
    .venv/bin/python -m app.evaluate_history --all --pause 4
    .venv/bin/python -m app.evaluate_history --export-csv calibracion.csv   # sin llamar al LLM

El CSV trae una columna ``label`` vacía: escribe ``si``, ``no`` o ``dudosa`` (¿te postularías?)
y una ``label_reason``. Con eso se calibran los pesos (ver ``calibration_report``).
El ``match_percent`` del LLM se exporta SOLO como referencia; no participa en la decisión.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from . import evaluation_store
from .vacancy_evaluator import SCORING_VERSION, THRESHOLD, summarize

_HISTORY = Path(__file__).resolve().parent.parent / ".cache" / "generated_cvs.json"


def _history_items() -> list[dict]:
    if not _HISTORY.exists():
        return []
    data = json.loads(_HISTORY.read_text(encoding="utf-8"))
    return list(data.get("items") or [])


def _latest_by_history() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for ev in evaluation_store.list_evaluations(0):
        if ev.get("history_id") and ev.get("scoring_version") == SCORING_VERSION and ev["history_id"] not in out:
            out[ev["history_id"]] = ev
    return out


def run(limit: int, offset: int, pause: float, retry_errors: bool) -> None:
    from .evaluation_routes import evaluate_and_store_sync

    items = _history_items()[offset: offset + limit if limit else None]
    done = _latest_by_history()
    for n, item in enumerate(items, 1):
        prev = done.get(item["id"])
        if prev and not (retry_errors and prev.get("decision") == "ERROR"):
            print(f"[{n}/{len(items)}] ya evaluada · {summarize(prev)} · {item.get('vacancy_title', '')[:60]}")
            continue
        ev = evaluate_and_store_sync(
            item.get("vacancy_text") or "",
            source="history",
            vacancy_url=item.get("vacancy_url"),
            company_name=item.get("company_name"),
            history_id=item["id"],
            use_cache=not retry_errors,
        )
        print(f"[{n}/{len(items)}] {summarize(ev)} · llm%={item.get('match_percent')} · "
              f"{item.get('vacancy_title', '')[:60]}", flush=True)
        if pause and not ev.get("cached") and not ev.get("prefilter"):
            time.sleep(pause)


def export_csv(path: Path) -> int:
    hist = {i["id"]: i for i in _history_items()}
    rows = 0
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["history_id", "evaluation_id", "title", "company", "decision", "fit_score",
                    "confidence", "reject_reasons", "T", "R1", "R2", "L", "M", "D", "N",
                    "llm_match_percent_ref", "label", "label_reason"])
        for hid, ev in _latest_by_history().items():
            item = hist.get(hid, {})
            comps = ev.get("components") or {}
            rejects = "; ".join(f"{g['gate']}: {g['rule']}" for g in ev.get("gates") or [] if g["result"] == "REJECT")
            w.writerow([hid, ev["id"], item.get("vacancy_title", "")[:120], item.get("company_name", ""),
                        ev.get("decision"), ev.get("fit_score"), ev.get("confidence"), rejects,
                        *[(comps.get(k) or {}).get("points", "") for k in ("T", "R1", "R2", "L", "M", "D", "N")],
                        item.get("match_percent"), "", ""])
            rows += 1
    return rows


def calibration_report(labeled_csv: Path) -> str:
    """Matriz de confusión en el umbral actual a partir del CSV etiquetado."""
    rows = list(csv.DictReader(labeled_csv.open(encoding="utf-8")))
    rows = [r for r in rows if (r.get("label") or "").strip().lower() in {"si", "sí", "no"}]
    tp = fp = fn = tn = 0
    misses = []
    for r in rows:
        yes = r["label"].strip().lower() in {"si", "sí"}
        admitted = r["decision"] == "ADMITTED"
        tp += yes and admitted
        fn += yes and not admitted
        fp += (not yes) and admitted
        tn += (not yes) and not admitted
        if yes != admitted:
            misses.append(f"  {'FN' if yes else 'FP'} fit={r['fit_score']} {r['decision']} · {r['title'][:70]} · {r['reject_reasons']}")
    lines = [
        f"Etiquetadas: {len(rows)} (umbral > {THRESHOLD}, {SCORING_VERSION})",
        f"  Querías y admitió (VP): {tp}   Querías y no admitió (FN): {fn}",
        f"  No querías y admitió (FP): {fp}   No querías y no admitió (VN): {tn}",
        *misses,
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--all", action="store_true")
    p.add_argument("--pause", type=float, default=3.0, help="segundos entre llamadas al LLM")
    p.add_argument("--retry-errors", action="store_true")
    p.add_argument("--export-csv", type=Path)
    p.add_argument("--report", type=Path, help="CSV etiquetado → matriz de confusión")
    a = p.parse_args(argv)
    if a.report:
        print(calibration_report(a.report))
        return 0
    if a.export_csv:
        print(f"{export_csv(a.export_csv)} filas → {a.export_csv}")
        return 0
    run(0 if a.all else a.limit, a.offset, a.pause, a.retry_errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
