"""Revisa los CVs estructurados que guarda ``baseline.py`` con la lista fija de errores.

Uso (desde backend/):
    .venv/bin/python scripts/cv_audit/audit_json.py .cache/baseline/v0
Escribe ``<dir>/audit.json`` y muestra el resumen por error.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sim import norm, similar  # noqa: E402

from app.compact_master import load_compact_profile  # noqa: E402

# Términos que delatan una empresa aunque no se nombre.
SIGNATURES = {
    "Grainchain": [r"grainchain", r"safra", r"cr[eé]dito agr[ií]cola", r"agricultural", r"pr[eé]stamos", r"loan"],
    "Steren": [r"steren", r"stebot"],
    "Lumston": [r"volaris", r"manifest", r"acolyte", r"drizline"],
    "Monkey Cave": [r"hoppi"],
}
METRIC = re.compile(r"(\d+(?:[.,]\d+)?)\s*s\s*(?:to|a|→)\s*(\d+(?:[.,]\d+)?)\s*s", re.I)
ODD_SUMMARY = [
    (r"^\s*accumulated\b", "«Accumulated N years»"),
    (r"^\s*acumul[eé]", "«Acumulé N años»"),
    (r"^\s*desarroll[eé] \d+", "«Desarrollé N años»"),
    (r"\bexperiencia real\b", "«Experiencia real»"),
    (r"\b(ha modernizado|ha construido|ha liderado|ha desarrollado|entreg[oó]|redujo|lider[oó]|desarroll[oó]|construy[oó]|implement[oó])\b",
     "resumen en 3.ª persona"),
]
BAD_SPANISH = re.compile(r"\b(reduc[ií]|introduc[ií]|produc[ií]|traduc[ií]|conduc[ií])\b", re.I)
EN_WORDS = re.compile(r"\b(the|with|and|for|using|built|led|developed|reduced|improved)\b", re.I)
ES_WORDS = re.compile(r"\b(el|la|los|las|con|para|mediante|desarroll[eé]|reduje|lider[eé]|implement[eé]|de la|en el)\b", re.I)


def wrong_language(text: str, locale: str) -> bool:
    en, es = len(EN_WORDS.findall(text)), len(ES_WORDS.findall(text))
    return (es >= 2 and es >= en) if locale == "en" else (en >= 2 and en >= es)


def mentions(term: str, text: str) -> bool:
    t = norm(term).strip()
    if len(t) < 2:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", norm(text)) is not None


def audit(record: dict, master: dict) -> dict:
    cv = record["result"]["cv"]
    vacancy_text = ""
    vac_file = Path(".cache/baseline/vacancies.json")
    if vac_file.exists():
        by_id = {v["id"]: v for v in json.loads(vac_file.read_text(encoding="utf-8"))}
        vacancy_text = (by_id.get(record["vacancy"]["id"]) or {}).get("vacancy_text", "")
    locale = cv.get("locale") or record["vacancy"]["locale"]
    jobs = cv.get("experience") or []
    shown = {j["company"].replace(" Inc", "") for j in jobs}
    summary = cv.get("summary") or ""
    problems: list[str] = []

    for job in jobs:
        bullets = job.get("bullets") or []
        for i in range(len(bullets)):
            for k in range(i + 1, len(bullets)):
                if similar(bullets[i], bullets[k]):
                    problems.append(f"viñeta repetida · {job['company']}: «{bullets[i][:60]}» ≈ «{bullets[k][:60]}»")
    for company, pats in SIGNATURES.items():
        if company not in shown and any(re.search(p, summary, re.I) for p in pats):
            problems.append(f"resumen habla de {company}, que no sale en el CV")
    where = collections.defaultdict(set)
    for job in jobs:
        for a, b in METRIC.findall(" ".join(job.get("bullets") or [])):
            where[(a, b)].add(job["company"])
    for (a, b), companies in where.items():
        if len(companies) > 1:
            problems.append(f"misma métrica {a}→{b} s en {', '.join(sorted(companies))}")
    if re.match(r"^\s*\[\s*['\"]", summary):
        problems.append("resumen: sale como lista con corchetes")
    for pat, label in ODD_SUMMARY:
        if re.search(pat, summary, re.I):
            problems.append(f"resumen: {label}")
    texts = [("resumen", summary)] + [(j["company"], b) for j in jobs for b in j.get("bullets") or []]
    for where_, text in texts:
        if locale == "es" and BAD_SPANISH.search(text):
            problems.append(f"conjugación · {where_}: «{BAD_SPANISH.search(text).group(0)}»")
        if wrong_language(text, locale):
            problems.append(f"idioma mezclado · {where_}: «{text[:70]}»")
    if "Steren" in shown:
        problems.append("Steren como empleo")

    # Habilidades: lo que pide la vacante o lo que usaste en los empleos que salen (decisión 2026-12-10).
    def key(s: str) -> str:
        return re.sub(r"[^a-z0-9+#]", "", norm(s))

    alias_of: dict[str, set[str]] = collections.defaultdict(set)
    for name, aliases in (master.get("skill_aliases") or {}).items():
        group = {key(name), key(re.sub(r"\s*\(.*?\)", "", name))} | {key(a) for a in aliases}
        for k in group:
            alias_of[k] |= group

    def forms(s: str) -> set[str]:
        k = key(s)
        out = {k, key(re.sub(r"\s*\(.*?\)", "", s))} | alias_of.get(k, set())
        if k.startswith("aws"):
            out.add("aws")
            # «AWS (S3, Cognito)»: cada servicio cuenta por separado.
            for inner in re.findall(r"\(([^)]*)\)", s)[:1]:
                out |= {"aws" + key(x) for x in inner.split(",")} | {key(x) for x in inner.split(",")}
        return out

    inventory = {key(s) for s in master.get("skill_inventory") or []}
    for names in (master.get("skills") or {}).values():
        if isinstance(names, list):
            inventory |= {key(s) for s in names}
    used: set[str] = set()
    for source in master.get("experience") or []:
        if source.get("company", "").replace(" Inc", "") in shown:
            used |= {key(t) for t in source.get("technologies") or []}
            for variant in (source.get("lane_variants") or {}).values():
                used |= {key(t) for t in variant.get("technologies") or []}
    # Comas dentro de paréntesis no separan: «AWS (S3, EC2)» es una sola habilidad.
    skills = [s.strip() for row in (cv.get("stack") or {}).values()
              for s in re.split(r",(?![^()]*\))", str(row or "")) if s.strip()]
    if any(k.startswith("aws") for k in inventory):
        inventory.add("aws")
    base = lambda s: norm(re.sub(r"\s*\(.*?\)", "", s)).strip()  # noqa: E731

    def asked(s: str) -> bool:
        names = {base(s)} | {a for a in alias_of.get(key(s), set())}
        vac = key(vacancy_text)
        inner = re.findall(r"\(([^)]*)\)", s)
        # «REST APIs» la pide una vacante que dice «RESTful», «APIs REST» o «REST».
        if key(base(s)) in {"restapis", "apisrest", "restfulapis"} and re.search(r"(?i)\brest(ful)?\b", vacancy_text):
            return True
        return (mentions(base(s), vacancy_text) or any(mentions(i, vacancy_text) for i in inner)
                or any(len(n) > 3 and n in vac for n in names))

    # Lo que aparece en las viñetas y proyectos del CV también cuenta como usado.
    shown_text = " ".join(b for j in jobs for b in j.get("bullets") or [])
    shown_text += " " + " ".join(f"{p.get('stack', '')} {p.get('line', '')}" for p in cv.get("projects") or [])

    def in_shown(s: str) -> bool:
        # «Creé … una API REST» respalda «REST APIs» (el código usa el mismo alias).
        if key(base(s)) in {"restapis", "apisrest", "restfulapis"} and re.search(r"(?i)\bapis? rest(ful)?\b|\brest(ful)? apis?\b", shown_text):
            return True
        return mentions(base(s), shown_text) or any(len(n) > 3 and n in key(shown_text) for n in forms(s))

    padding = [s for s in skills if not (forms(s) & used) and not asked(s) and not in_shown(s)]
    unknown = [s for s in skills if not (forms(s) & (inventory | used))]
    if padding:
        problems.append(f"relleno de habilidades ({len(padding)}): {' | '.join(padding[:8])}")
    # «Habilidad que no está en tu perfil» daba falsos positivos por traducción («SAP ecosystem» =
    # «Ecosistema SAP»); queda fuera hasta comparar contra el perfil traducido.
    del unknown
    dups = [s for s, n in collections.Counter(key(base(s)) for s in skills).items() if n > 1]
    if dups:
        problems.append(f"habilidad duplicada: {', '.join(dups)}")

    kinds = collections.Counter(p.split(" ·")[0].split(":")[0].split(" (")[0] for p in problems)
    review = (record["result"].get("raw_meta") or {}).get("quality_score")
    return {
        "id": record["vacancy"]["id"],
        "lane": record["vacancy"]["lane"],
        "locale": locale,
        "title": record["vacancy"]["title"][:50],
        "n_skills": len(skills),
        "n_padding": len(padding),
        "internal_score": review,
        "gate": ((record["result"].get("raw_meta") or {}).get("verification") or {}).get("gate") or {},
        "tokens_in": record.get("tokens_in"),
        "tokens_out": record.get("tokens_out"),
        "calls": len(record.get("calls") or []),
        "kinds": dict(kinds),
        "problems": problems,
    }


def main() -> None:
    folder = Path(sys.argv[1])
    master = load_compact_profile()
    rows = [audit(json.loads(p.read_text(encoding="utf-8")), master)
            for p in sorted(folder.glob("*.json")) if p.name != "audit.json"]
    (folder / "audit.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    n = len(rows)
    print(f"{n} CVs · sin ningún error: {sum(1 for r in rows if not r['problems'])}")
    totals = collections.Counter(k for r in rows for k in r["kinds"])
    for kind, count in totals.most_common():
        print(f"  {kind}: {count} CVs ({round(100 * count / n)}%)")
    print(f"  habilidades por CV: {round(sum(r['n_skills'] for r in rows) / n, 1)}, "
          f"de relleno: {round(sum(r['n_padding'] for r in rows) / n, 1)}")
    gated = [r for r in rows if (r.get("gate") or {}).get("blocked")]
    fixed = [r for r in rows if (r.get("gate") or {}).get("fixed")]
    print(f"  compuerta: {len(gated)} bloqueados, {len(fixed)} arreglados en el reintento")
    for r in gated:
        print(f"    bloqueado {r['id']}: " + "; ".join(p["message"] for p in r["gate"].get("problems") or [])[:200])
    print(f"  calificación interna promedio: {round(sum(r['internal_score'] or 0 for r in rows) / n, 2)}")
    print(f"  tokens por CV: in={round(sum(r['tokens_in'] or 0 for r in rows) / n)} "
          f"out={round(sum(r['tokens_out'] or 0 for r in rows) / n)} · llamadas={round(sum(r['calls'] for r in rows) / n, 1)}")


if __name__ == "__main__":
    main()
