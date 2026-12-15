"""Compuerta del CV: los errores que un reclutador nota y que el código puede comprobar sin adivinar.

Decisión del usuario (2026-12-10): si un CV trae un error, se arregla una vez solo la parte mala;
si sigue mal, el CV no sale y la app dice por qué. Antes el calificador interno ponía 10/10 a CVs
con viñetas repetidas o un resumen en 3.ª persona.

``gate_problems`` busca los errores. ``fix_once`` los arregla una vez: las viñetas repetidas y las
métricas duplicadas se quitan (código, sin modelo); el resumen y las viñetas con errores de redacción
vuelven al editor solo con esos textos y el problema concreto.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .llm.fact_owner import foreign_reason, same_topic
from .models import CvDocument
from .text_quality import ERROR, find_issues


@dataclass
class Problem:
    part: str  # summary | experience[i].bullets[j]
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"part": self.part, "code": self.code, "message": self.message}


@dataclass
class GateResult:
    blocked: bool = False
    problems: list[Problem] = field(default_factory=list)
    fixed: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "blocked": self.blocked,
            "problems": [p.as_dict() for p in self.problems],
            "fixed": self.fixed,
        }

    def reason(self) -> str:
        return "; ".join(p.message for p in self.problems)


def _mentions_company(company: str, text: str) -> bool:
    name = re.sub(r"\s+(inc|s\.?a\.?|llc|ltd)\.?$", "", company.strip(), flags=re.I)
    return len(name) > 2 and bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I))


def _hidden_companies(cv: CvDocument, master: dict) -> list[str]:
    shown = {job.company.strip().lower() for job in cv.experience}
    return [
        str(job.get("company") or "")
        for job in master.get("experience") or []
        if str(job.get("company") or "").strip() and str(job["company"]).strip().lower() not in shown
    ]


def _same_fact(a: str, b: str) -> bool:
    """Dos viñetas que cuentan lo mismo: comparten ≥60 % de sus palabras y no traen cifras distintas.

    Más estricta que ``_near_duplicate`` del relleno: «Reduje la carga de vuelos de 10 s a 3 s» y
    «Reduje la carga del carrusel de 28 s a 2 s» empiezan igual pero son dos logros.
    """
    from .llm.cv_bullets import _content_words

    nums_a = set(re.findall(r"\d+(?:[.,]\d+)?", a))
    nums_b = set(re.findall(r"\d+(?:[.,]\d+)?", b))
    if nums_a and nums_b and nums_a != nums_b:
        return False
    wa, wb = _content_words(a), _content_words(b)
    small = min(len(wa), len(wb))
    shared = len(wa & wb)
    # «Lideré X en un equipo de 4 personas» comparte «lideré, equipo, personas» con cualquier viñeta de alcance.
    return small >= 4 and shared >= 4 and shared / small >= 0.6


def _bullet_paths(cv: CvDocument) -> list[tuple[str, str]]:
    return [
        (f"experience[{i}].bullets[{j}]", bullet)
        for i, job in enumerate(cv.experience)
        for j, bullet in enumerate(job.bullets)
    ]


def gate_problems(
    cv: CvDocument,
    master: dict,
    *,
    repeated_metrics: Optional[list] = None,
    language_unresolved: Optional[list[dict]] = None,
) -> list[Problem]:
    locale = cv.locale or "es"
    problems: list[Problem] = []
    summary = cv.summary or ""
    if re.match(r"^\s*\[\s*['\"]", summary):
        problems.append(Problem("summary", "summary_list", "el resumen salió como lista con corchetes"))
    for issue in find_issues("summary", summary, "summary", locale):
        if issue.severity == ERROR:
            problems.append(Problem("summary", issue.code, f"resumen: {issue.message}"))
    for company in _hidden_companies(cv, master):
        if _mentions_company(company, summary):
            problems.append(
                Problem("summary", "hidden_company", f"el resumen habla de {company}, que no sale en el CV")
            )
    seen: list[tuple[int, str, str]] = []
    for path, bullet in _bullet_paths(cv):
        for issue in find_issues(path, bullet, "bullet", locale):
            if issue.severity == ERROR:
                problems.append(Problem(path, issue.code, f"viñeta: {issue.message} («{bullet[:80]}»)"))
        company = cv.experience[int(re.findall(r"\d+", path)[0])].company
        alien = foreign_reason(bullet, company, master)
        if alien:
            problems.append(Problem(path, "foreign_fact", f"viñeta de {company} que {alien}: «{bullet[:80]}»"))
        job_index = int(re.findall(r"\d+", path)[0])
        twin = next(
            (
                (other_path, other)
                for i, other_path, other in seen
                if _same_fact(bullet, other) or (i == job_index and same_topic(bullet, other))
            ),
            None,
        )
        if twin:
            # Se quita la que no trae cifra; si las dos traen (o ninguna), la segunda.
            drop_path, drop_text = path, bullet
            if re.search(r"\d", bullet) and not re.search(r"\d", twin[1]):
                drop_path, drop_text = twin
            problems.append(Problem(drop_path, "duplicate_bullet", f"viñeta repetida: «{drop_text[:80]}»"))
        seen.append((job_index, path, bullet))
    for pair, companies in repeated_metrics or []:
        problems.append(
            Problem("experience", "repeated_metric", f"la misma mejora ({pair}) aparece en {' y '.join(companies)}")
        )
    for item in language_unresolved or []:
        # «mixed» no bloquea: una viñeta en inglés que nombra «Doña Tota» o «Tec de Monterrey» sale
        # mezclada y está bien. Solo bloquea un texto que quedó entero en el otro idioma.
        if str(item.get("detected") or "") in {"", "mixed", locale}:
            continue
        problems.append(
            Problem(str(item.get("path") or ""), "language", f"{item.get('path')} quedó en otro idioma")
        )
    return problems


# (textos, problemas por texto, qué es cada texto, nombres que sí se pueden quitar) → textos corregidos.
Fixer = Callable[[list[str], list[list[str]], list[str], list[str]], list[str]]


def _drop_bullet(cv: CvDocument, path: str) -> Optional[CvDocument]:
    match = re.match(r"experience\[(\d+)\]\.bullets\[(\d+)\]", path)
    if not match:
        return None
    i, j = int(match.group(1)), int(match.group(2))
    job = cv.experience[i]
    if len(job.bullets) <= 1:
        return None
    bullets = [b for k, b in enumerate(job.bullets) if k != j]
    experience = list(cv.experience)
    experience[i] = job.model_copy(update={"bullets": bullets})
    return cv.model_copy(update={"experience": experience})


def _drop_repeated_metric(cv: CvDocument, pair: str, companies: list[str]) -> Optional[tuple[CvDocument, str]]:
    """Quita la viñeta con la mejora repetida en el empleo más viejo que la tenga (el último del CV)."""
    numbers = re.findall(r"\d+(?:[.,]\d+)?", pair)
    for i in range(len(cv.experience) - 1, -1, -1):
        job = cv.experience[i]
        if job.company not in companies:
            continue
        for j, bullet in enumerate(job.bullets):
            if numbers and all(re.search(rf"(?<![\d.,]){re.escape(n)}(?![\d.,]?\d)", bullet) for n in numbers):
                dropped = _drop_bullet(cv, f"experience[{i}].bullets[{j}]")
                if dropped is not None:
                    return dropped, f"{job.company}: «{bullet[:80]}»"
        break
    return None


def fix_once(
    cv: CvDocument,
    master: dict,
    problems: list[Problem],
    fixer: Optional[Fixer],
    *,
    repeated_metrics: Optional[list] = None,
) -> tuple[CvDocument, list[dict]]:
    """Un solo intento de arreglo por parte mala. Devuelve el CV y lo que se cambió."""
    fixed: list[dict] = []
    # 1) Viñetas repetidas o de otra empresa: se quitan (de atrás hacia adelante para no mover índices).
    dup_paths = sorted(
        {p.part for p in problems if p.code in {"duplicate_bullet", "foreign_fact"}},
        key=lambda s: [int(n) for n in re.findall(r"\d+", s)],
        reverse=True,
    )
    for path in dup_paths:
        dropped = _drop_bullet(cv, path)
        if dropped is not None:
            fixed.append({"part": path, "action": "se quitó la viñeta repetida o de otra empresa"})
            cv = dropped
    # 2) Misma mejora en dos empleos: se deja en el más reciente.
    for pair, companies in repeated_metrics or []:
        result = _drop_repeated_metric(cv, pair, list(companies))
        if result:
            cv, what = result
            fixed.append({"part": "experience", "action": f"se quitó la mejora repetida ({pair}) de {what}"})
    # 3) Redacción: el resumen y las viñetas con error vuelven al editor, solo esos textos.
    if fixer is None:
        return cv, fixed
    # El idioma ya lo reintentó el traductor; aquí no se vuelve a intentar.
    by_part: dict[str, list[str]] = {}
    for p in problems:
        if p.code in {"duplicate_bullet", "foreign_fact", "repeated_metric", "language"}:
            continue
        if p.part == "summary" or p.part.startswith("experience["):
            by_part.setdefault(p.part, []).append(p.message)
    current = {"summary": cv.summary}
    current.update(dict(_bullet_paths(cv)))
    parts = [part for part in by_part if part in current]
    if not parts:
        return cv, fixed
    removable = _hidden_companies(cv, master)
    try:
        revised = fixer([current[p] for p in parts], [by_part[p] for p in parts], parts, removable)
    except Exception as exc:  # noqa: BLE001 - el arreglo es opcional; si falla, decide la compuerta
        fixed.append({"part": "editor", "action": f"el editor falló: {str(exc)[:200]}"})
        return cv, fixed
    experience = [job.model_copy() for job in cv.experience]
    summary = cv.summary
    for part, new in zip(parts, revised):
        new = str(new or "").strip()
        if not new or new == current[part]:
            continue
        fixed.append({"part": part, "action": "reescrito por el editor", "before": current[part], "after": new})
        if part == "summary":
            summary = new
            continue
        match = re.match(r"experience\[(\d+)\]\.bullets\[(\d+)\]", part)
        if match:
            i, j = int(match.group(1)), int(match.group(2))
            bullets = list(experience[i].bullets)
            bullets[j] = new
            experience[i] = experience[i].model_copy(update={"bullets": bullets})
    return cv.model_copy(update={"summary": summary, "experience": experience}), fixed


def run_gate(
    cv: CvDocument,
    master: dict,
    fixer: Optional[Fixer] = None,
    *,
    repeated_metrics: Optional[list] = None,
    language_unresolved: Optional[list[dict]] = None,
) -> tuple[CvDocument, GateResult]:
    problems = gate_problems(
        cv, master, repeated_metrics=repeated_metrics, language_unresolved=language_unresolved
    )
    if not problems:
        return cv, GateResult()
    cv, fixed = fix_once(cv, master, problems, fixer, repeated_metrics=repeated_metrics)
    # Las métricas repetidas y el idioma se recalculan sobre el CV arreglado.
    from .llm.cv_claims import repeated_before_after

    still_repeated = [
        item
        for item in repeated_before_after([(job.company, job.bullets) for job in cv.experience])
        if any(item[0] == pair for pair, _ in repeated_metrics or [])
    ]
    remaining = gate_problems(
        cv, master, repeated_metrics=still_repeated, language_unresolved=language_unresolved
    )
    return cv, GateResult(blocked=bool(remaining), problems=remaining, fixed=fixed)
