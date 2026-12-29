"""Armado del CV a partir de la respuesta del modelo (Gemini u OpenAI) y del perfil maestro.

Aquí vive todo lo que no depende del proveedor. ``_build_cv`` orquesta los pasos, que viven en:

- ``cv_roles``: empresas, cargos y familias de rol según la vacante.
- ``cv_facts``: hechos del maestro y bullets de respaldo.
- ``cv_claims``: verificación de cifras, proyectos, tecnologías y el «cómo».
- ``cv_years``: años de experiencia visibles y la frase del resumen.
- ``cv_bullets``: bullets finales de cada empleo.
- ``cv_projects``: proyectos freelance según la vacante.
- ``cv_passes``: contacto, idioma, notas de verificación y revisión de redacción.
"""

from __future__ import annotations


from typing import Optional

from ..compact_master import protected_terms
from ..fact_i18n import curated_or_same
from ..language_guard import Translator, detect_language
from ..locale_util import (
    attach_percent_signs,
    cert_names,
    education_line,
    format_period,
    language_lines,
    localize_cv_wording,
    percent_metric_values,
    polish_experience_title,
)
from ..models import CvDocument, ExperienceItem
from ..skill_stack import (
    _clean_overlay_name,
    build_stack_from_master,
    missing_vacancy_skills,
    stack_to_tech_skills,
    vacancy_skill_keywords,
)
from .cv_roles import _company_index, _norm, _ordered_keys, _pick_position, role_families, target_family
from .cv_facts import vacancy_heading as _vacancy_heading, vacancy_lane_for, visible_companies
from .cv_claims import (
    _drop_terms,
    _labels,
    _looks_like_tech,
    _metric_values,
    _strip_equivalence,
    _strip_methodology,
    _trim_unbacked_how,
    _unbacked_tokens,
    _vacancy_only_terms,
    repeated_before_after,
)
from .fact_rank import budget_for, bullet_budgets
from .cv_years import _title_case_level, _years_phrase, shown_years
from ..title_policy import cv_title, fix_summary_role, lane_title, vacancy_lane
from .cv_bullets import _all_tools, _bullets_for_job, refill_job
from .cv_projects import _freelance_projects
from .fact_ids import split_fact_ids, strip_ids_except_bullets
from .cv_passes import (
    Proofreader,
    _apply_language,
    _contact,
    _quality_pass,
    _stack_labels,
    _summary_problems,
    _verification_notes,
)


def _gate_fixer(proofreader: Optional[Proofreader], locale: str, protected: list[str]):
    """El editor, para la compuerta: solo los textos con error y el problema concreto.

    Se valida igual que la pasada normal (mismas cifras, nombres protegidos), salvo los empleos que
    no salen en el CV: esos sí se pueden quitar del resumen.
    """
    if proofreader is None:
        return None
    from .cv_passes import _proofread_problem

    def fix(texts: list[str], hints: list[list[str]], parts: list[str], removable: list[str]) -> list[str]:
        contexts = ["summary" if part == "summary" else "bullet" for part in parts]
        drop = {r.lower() for r in removable} | {r.lower().replace(" inc", "") for r in removable}
        allowed = [t for t in protected if str(t).lower() not in drop]
        revised = proofreader(texts, locale, hints, contexts)
        out = []
        for before, after in zip(texts, revised):
            after = localize_cv_wording(str(after or "").strip(), locale) if locale == "es" else str(after or "").strip()
            out.append(before if _proofread_problem(before, after, allowed) else after)
        return out

    return fix


def _confirmed_distinct(master: dict) -> set[str]:
    """Mejoras «8 s → 3 s» que el usuario confirmó como mediciones distintas en cada empleo."""
    from ..compact_master import metric_text

    out: set[str] = set()
    for job in master.get("experience") or []:
        for ach in job.get("achievements") or []:
            detail = ach.get("detail") or {}
            if detail.get("distinct") and detail.get("before") and detail.get("after"):
                out.add(f"{metric_text(detail['before'])} → {metric_text(detail['after'])}".lower())
    return out


def _summary_stray_metrics(summary: str, experience: list[ExperienceItem]) -> list[str]:
    """El resumen cuenta la misma historia que las viñetas: una cifra del resumen tiene que estar en una."""
    in_bullets: set[str] = set()
    for job in experience:
        for bullet in job.bullets:
            in_bullets |= _metric_values(bullet)
    stray = _metric_values(summary) - in_bullets
    if not stray:
        return []
    return [f"summary: la cifra {_labels(stray)} no está en ninguna viñeta del CV"]


def _pushed_starts(companies: dict, ordered_visible: list[str]) -> dict[str, str]:
    """Inicio mostrado de cada empleo visible (clave normalizada), del más reciente al más viejo.

    Si un empleo empieza antes de que termine el siguiente más viejo que sale en el CV, se muestra
    desde que ese termina: dos empleos a la vez confunden al reclutador y el usuario prefiere la
    línea continua. Los fines no cambian; las fechas reales siguen en el perfil.
    """
    out: dict[str, str] = {}
    for newer, older in zip(ordered_visible, ordered_visible[1:]):
        start = str(companies.get(newer, {}).get("start_date") or "")
        end = str(companies.get(older, {}).get("end_date") or "")
        if start and end and start < end:
            out[newer] = end
    return out


def _lane_position(source: dict, lane: str) -> str:
    """El puesto de este empleo para el carril de la vacante («Full Stack Developer (React Native)»), si existe."""
    variant = (source.get("lane_variants") or {}).get(lane) or {}
    return str(variant.get("position") or "").strip()


_PRODUCT_SKILL_CATEGORIES = ("languages", "frontend", "backend", "mobile", "databases", "cloud", "devops", "testing")


def _summary_without_unbacked_tech(cv: CvDocument, master: dict) -> tuple[CvDocument, list[dict]]:
    """Quita del resumen las tecnologías que ninguna viñeta, línea de descripción ni proyecto respalda.

    El prompt pide que resumen y viñetas cuenten la misma historia; medido (21–23 dic 2026), 13 de 28
    CVs decían en el resumen Docker, Jest, GitHub Actions o PostgreSQL sin una sola viñeta que lo
    mostrara. Solo las skills de categorías de producto (lenguajes, frontend, backend, móvil, bases
    de datos, nube, devops, pruebas): un concepto («payments», «Clean Architecture», «Liderazgo») puede
    estar dicho de otra forma. Se corre con las viñetas ya finales (tras la compuerta y la reposición).
    """
    from ..cv_review import _experience_text
    from ..skill_stack import _alias_index, _in_vacancy, _norm as _norm_text

    summary = cv.summary or ""
    if not summary.strip():
        return cv, []
    aliases = _alias_index(master)
    backing = _experience_text(cv)
    in_summary = _norm_text(summary)
    skills = master.get("skills") or {}
    products: list[str] = []
    if isinstance(skills, dict):
        for category in _PRODUCT_SKILL_CATEGORIES:
            products.extend(str(t) for t in skills.get(category) or [])
    else:
        products = [str(t) for t in (master.get("skill_inventory") or []) if _looks_like_tech(str(t))]
    from .fact_rank import _IMPLIES

    def backed(term: str) -> bool:
        # «TypeScript» lo respalda una viñeta de Angular; «Node.js», una de NestJS (misma tabla del ranking).
        return _in_vacancy(term, backing, aliases) or any(tok in backing for tok in _IMPLIES.get(term.lower(), ()))

    stray = [term for term in dict.fromkeys(products) if _in_vacancy(term, in_summary, aliases) and not backed(term)]
    if not stray:
        return cv, []
    new_summary, dropped = _drop_terms(summary, stray)
    if not dropped or new_summary == summary:
        return cv, []
    fixed = [{
        "part": "summary",
        "action": f"se quitó {', '.join(dropped)} del resumen: ninguna viñeta lo respalda",
        "before": summary,
        "after": new_summary,
    }]
    return cv.model_copy(update={"summary": new_summary}), fixed


def _context_line(source: dict, locale: str, master: Optional[dict] = None) -> str:
    """La línea de descripción del empleo (``cvContext`` del perfil), bajo el cargo.

    Sin ella, el hecho que describe el puesto entero («Diseñé, desarrollé y desplegué la app X con
    Ionic, Angular, Capacitor y TypeScript») ganaba una viñeta en cualquier vacante por nombrar
    cuatro tecnologías, y Nano Degree salía con la misma línea en 15 de 17 CVs (23 dic 2026).
    """
    text = " ".join(str(source.get("cv_context") or "").split()).strip()
    if not text:
        return ""
    if master is not None:
        text = curated_or_same(master, text, locale)  # la versión revisada en el idioma del CV, si existe
    return localize_cv_wording(text.rstrip(".") + ".", locale)


def _refill_after_gate(
    cv: CvDocument,
    master: dict,
    companies: dict,
    budgets: dict,
    vacancy_text: str,
    locale: str,
    translator: Optional[Translator],
    protected: list[str],
) -> tuple[CvDocument, list[dict]]:
    """Empleos que quedaron por debajo de su presupuesto tras la compuerta: se completan con hechos del perfil."""
    if not budgets:
        return cv, []
    fixed: list[dict] = []
    experience = list(cv.experience)
    for i, job in enumerate(experience):
        budget = budget_for(budgets, job.company, 0)
        if not budget or len(job.bullets) >= budget:
            continue
        source = companies.get(_norm(job.company))
        if not source:
            continue
        elsewhere = [b for k, other in enumerate(experience) if k != i for b in other.bullets]
        new = refill_job(source, list(job.bullets), budget, vacancy_text, job.role, locale, master, elsewhere)
        if not new:
            continue
        if locale != "es":
            fields = {f"experience[{i}].bullets[{len(job.bullets) + j}]": text for j, text in enumerate(new)}
            translated, language = _apply_language(fields, locale, protected, translator)
            # Sin traducción no entra: una viñeta en español en un CV en inglés es peor que una de menos.
            unresolved = {str(item.get("path") or "") for item in language.get("unresolved") or []}
            new = [translated[key] for key in fields if key not in unresolved]
        new = [localize_cv_wording(text, locale) for text in new]
        for text in new:
            fixed.append({"part": f"experience[{i}]", "action": "se repuso con un hecho del perfil", "after": text})
        experience[i] = job.model_copy(update={"bullets": list(job.bullets) + new})
    if not fixed:
        return cv, []
    return cv.model_copy(update={"experience": experience}), fixed


def _build_cv(
    data: dict,
    base: CvDocument,
    master: dict,
    locale: str = "es",
    vacancy_text: str = "",
    translator: Optional[Translator] = None,
    proofreader: Optional[Proofreader] = None,
) -> tuple[CvDocument, dict]:
    """JSON del optimizer → CvDocument + reporte de verificación (fechas, hechos, idioma, redacción)."""
    data = strip_ids_except_bullets(data)
    companies = _company_index(master)
    allowed = {_norm(c) for c in (master.get("allowed_companies") or companies.keys())}
    personal = {_norm(n) for n in (master.get("personal_products_not_employment") or [])}
    overlay = [
        str(s).strip()
        for s in list(data.get("skills") or []) + list(data.get("keywords") or [])
        if str(s).strip()
    ]
    from ..tech_equivalence import equivalents_for_vacancy

    vacancy_only = _vacancy_only_terms(overlay, master)
    for row in equivalents_for_vacancy(vacancy_text, master):
        for term in row["vacancy_tech"]:
            if term not in vacancy_only:
                vacancy_only.append(term)
    # Skills: solo las del perfil. Lo que la vacante pide y el perfil no tiene no entra al
    # bloque de skills ni a las keywords. Se avisa (y se quita del resumen) solo cuando ni
    # siquiera aparece en el texto del perfil, para no marcar «CloudWatch» o «Debugging».
    not_in_inventory = missing_vacancy_skills(master, overlay + vacancy_only)
    blocked = {_norm(n) for n in not_in_inventory}
    backed_overlay = [t for t in overlay if _norm(_clean_overlay_name(t)) not in blocked]
    unknown = {_norm(t) for t in _vacancy_only_terms(not_in_inventory, master)}
    missing_skills = [t for t in not_in_inventory if _norm(t) in unknown]
    rejected: list[dict] = []
    weak: list[dict] = []
    unverified_dates: list[dict] = []
    target_role = str(data.get("target_role") or base.title or "").strip()
    # Carril de la vacante: elige la variante de cada empleo (puesto y hechos de ese tipo de trabajo).
    lane = vacancy_lane(_vacancy_heading(vacancy_text) or target_role, vacancy_text)
    # Viñetas por empleo según recencia: las mismas que pidió el prompt (fact_rank.bullet_budgets).
    budgets = bullet_budgets(master, vacancy_text) if vacancy_text else {}
    taken: list[str] = []  # viñetas ya puestas en empleos anteriores (más recientes): no se repiten
    # Empleos traslapados: el más reciente se muestra desde que termina el anterior visible. UffPay
    # (ago 2024 – hoy) sale desde jun 2025 cuando el CV muestra Lumston (may 2023 – jun 2025) y desde
    # abr 2026 cuando muestra Grainchain (jun 2025 – abr 2026). Decisión del usuario, 15 dic 2026.
    visible_now = visible_companies(master, vacancy_text, vacancy_lane_for(vacancy_text)) if vacancy_text else set(companies)
    pushed_start = _pushed_starts(companies, [k for k in _ordered_keys(list(companies), companies) if k in visible_now])

    def shown_start(source: dict) -> str:
        lane_start = ((source.get("lane_dates") or {}).get(lane) or {}).get("startDate")
        return lane_start or pushed_start.get(_norm(source.get("company") or "")) or ""

    def period_for(source: dict) -> str:
        if source.get("dates_verified") is False:
            unverified_dates.append(
                {"company": source.get("company"), "candidates": source.get("date_candidates") or []}
            )
            return ""
        # Solo fechas del maestro. Las «dates» que escriba el modelo nunca se usan.
        main = format_period(
            shown_start(source) or source.get("start_date"),
            source.get("end_date"),
            bool(source.get("current")),
            locale,
        ) or str(source.get("dates") or "").strip()
        # Una sola etapa por empresa: la principal (la más reciente). Las etapas anteriores
        # (``extra_periods``) siguen en el perfil, pero dos rangos en una línea confunden.
        return main

    built: dict[str, ExperienceItem] = {}
    for raw in data.get("experience") or []:
        if not isinstance(raw, dict):
            continue
        company = str(raw.get("company") or "").strip()
        key = _norm(company)
        if not company or key not in allowed or key in personal or key in built:
            continue
        source = companies.get(key) or {}
        period = period_for(source)
        position = str(
            raw.get("position")
            or raw.get("role")
            or raw.get("title")
            or ""
        ).strip()
        if not position:
            positions = raw.get("positions") or raw.get("roles") or []
            if isinstance(positions, list) and positions:
                position = str(positions[0] or "").strip()
            elif isinstance(positions, str):
                position = positions.strip()
        known = [str(role).strip() for role in (source.get("positions") or []) if str(role).strip()]
        known_norms = [_norm(role) for role in known]
        if position and known_norms and _norm(position) not in known_norms:
            known_blob = " ".join(known_norms)
            if not any(tok in known_blob for tok in _norm(position).split() if len(tok) > 3):
                position = known[0] if known else position
        position = _pick_position(known, position, vacancy_text, target_role)
        position = polish_experience_title(
            source.get("company") or company,
            position or (known[0] if known else ""),
            vacancy_text,
            source.get("title_qualifiers"),
        )
        position = _lane_position(source, lane) or position
        # Cada bullet trae al final los ids de los hechos que usa («… [uffpay.r2]»): se quitan del texto.
        tagged = [
            split_fact_ids(str(b).strip())
            for b in (raw.get("bullets") or raw.get("achievements") or raw.get("responsibilities") or [])
            if not isinstance(b, dict) and str(b).strip()
        ]
        tagged = [(text, ids) for text, ids in tagged if text]
        bullets = [localize_cv_wording(text, locale) for text, _ids in tagged]
        bullet_ids = [ids for _text, ids in tagged]
        role = localize_cv_wording(position, locale)
        built[key] = ExperienceItem(
            company=source.get("company") or company,
            role=role,
            period=period,
            context=_context_line(source, locale, master),
            bullets=_bullets_for_job(
                source,
                bullets,
                vacancy_text,
                role,
                locale,
                master=master,
                vacancy_only=vacancy_only,
                rejected=rejected,
                weak=weak,
                model_ids=bullet_ids,
                budget=budget_for(budgets, source.get("company") or company, 0),
                taken=taken,
            ),
        )

    # Los mismos empleos que vio el modelo (visible_companies): ni más ni menos.
    # Carril solo con el título de la vacante (sin el del modelo): así lo calculó el prompt.
    visible = visible_companies(master, vacancy_text, vacancy_lane_for(vacancy_text))
    for key, source in companies.items():
        if key in built or key not in visible:
            continue
        known = [str(role).strip() for role in (source.get("positions") or []) if str(role).strip()]
        position = polish_experience_title(
            source.get("company") or key,
            _pick_position(known, known[0] if known else "", vacancy_text, target_role),
            vacancy_text,
            source.get("title_qualifiers"),
        )
        position = _lane_position(source, lane) or position
        role = localize_cv_wording(position, locale)
        built[key] = ExperienceItem(
            company=source.get("company") or key,
            role=role,
            period=period_for(source),
            context=_context_line(source, locale, master),
            bullets=_bullets_for_job(
                source, [], vacancy_text, role, locale, master=master, rejected=rejected, weak=weak,
                budget=budget_for(budgets, source.get("company") or key, 0), taken=taken,
            ),
        )

    for key in list(built):
        if key not in visible:
            del built[key]
    experience = [built[key] for key in _ordered_keys(list(built), companies)]

    # Cargos sin variante validada de la familia del titular: se dejan los reales y se avisa.
    family = target_family(target_role, vacancy_text)
    off_family = [
        job.company
        for job in experience
        if family and family not in role_families(job.role)
    ]

    contact = _contact(master)
    # Titular: el título de la vacante si tu experiencia lo respalda; si no, el de tu carril.
    # Lo decide el código, no el modelo (el modelo copiaba «Head de Ingeniería…»).
    model_title = str(data.get("target_role") or base.title or "").strip()
    title_decision = cv_title(_vacancy_heading(vacancy_text) or model_title, vacancy_text, master)
    if title_decision.action == "reject" or not title_decision.title:
        title_decision.title = lane_title(title_decision.original, vacancy_text)[1]
    title = title_decision.title
    summary = localize_cv_wording(str(data.get("summary") or "").strip(), locale) or base.summary
    summary = _strip_methodology(summary, _all_tools(master))
    def _visible_dates(job_source: dict) -> dict:
        start = shown_start(job_source)
        return {**job_source, "start_date": start} if start else job_source

    shown = shown_years([_visible_dates(companies.get(_norm(job.company)) or {}) for job in experience])
    summary = _years_phrase(summary, master, locale, shown)
    # «7+ años como Head de Ingeniería…»: el resumen solo dice puestos que tuviste.
    real_role = next((str((job.get("positions") or [""])[0]) for job in master.get("experience") or []
                      if job.get("positions")), "")
    summary, summary_role_fixed = fix_summary_role(summary, real_role)
    all_unbacked: set[str] = set()
    for source in companies.values():
        all_unbacked |= _unbacked_tokens(source)
    trimmed_summary, summary_trimmed = _trim_unbacked_how(summary, all_unbacked, _all_tools(master))
    if summary_trimmed:
        weak.append({"company": "Resumen", "bullet": summary, "how": "", "trimmed": trimmed_summary})
        summary = trimmed_summary
    summary, summary_dropped = _drop_terms(summary, [t for t in missing_skills if _looks_like_tech(t)])
    summary, equivalence_removed = _strip_equivalence(summary)
    projects = _freelance_projects(master, vacancy_text, locale)
    # Habilidades: solo lo que pide la vacante o lo que aparece en los empleos y proyectos del CV.
    shown_parts: list[str] = []
    for job in experience:
        source = companies.get(_norm(job.company)) or {}
        shown_parts += list(source.get("technologies") or [])
        shown_parts += list(((source.get("lane_variants") or {}).get(lane) or {}).get("technologies") or [])
        shown_parts += list(job.bullets)
    for project in projects:
        shown_parts += [project.stack, project.line]
    stack = build_stack_from_master(master, vacancy_text, overlay=backed_overlay, shown_text=" | ".join(shown_parts))
    stack_labels = _stack_labels(stack, locale)
    keywords = [
        str(item)
        for item in (vacancy_skill_keywords(master, vacancy_text, backed_overlay) or base.keywords)
        if str(item).strip()
    ]

    # Un solo paso de idioma para todo lo visible: título, summary, cargos, bullets, skills.
    # El titular no pasa por traducción ni corrector: tiene que coincidir con la vacante para el ATS.
    fields: dict[str, str] = {"summary": summary}
    for i, job in enumerate(experience):
        fields[f"experience[{i}].role"] = job.role
        if job.context:
            fields[f"experience[{i}].context"] = job.context
        for j, bullet in enumerate(job.bullets):
            fields[f"experience[{i}].bullets[{j}]"] = bullet
    for i, project in enumerate(projects):
        fields[f"projects[{i}].line"] = project.line
    for name, labels in stack_labels.items():
        for k, label in enumerate(labels):
            fields[f"stack.{name}[{k}]"] = label
    for k, word in enumerate(keywords):
        fields[f"keywords[{k}]"] = word
    protected = protected_terms(master)
    # Bullets a los que se les puso el «cómo» del perfil en otro idioma: se traducen completos.
    mixed = {
        str(item["fixed"])
        for item in weak
        if item.get("fixed") and detect_language(str(item.get("how") or ""), protected) not in {locale, "unknown"}
    }
    fixed, language_report = _apply_language(fields, locale, protected, translator, mixed)

    experience = [
        job.model_copy(
            update={
                "role": _title_case_level(fixed[f"experience[{i}].role"]),
                "context": fixed.get(f"experience[{i}].context", job.context),
                "bullets": [
                    localize_cv_wording(fixed[f"experience[{i}].bullets[{j}]"], locale)
                    for j in range(len(job.bullets))
                ],
            }
        )
        for i, job in enumerate(experience)
    ]
    stack = stack.model_copy(
        update={
            name: ", ".join(fixed[f"stack.{name}[{k}]"] for k in range(len(labels)))
            for name, labels in stack_labels.items()
        }
    )
    keywords = [fixed[f"keywords[{k}]"] for k in range(len(keywords))]
    projects = [p.model_copy(update={"line": fixed[f"projects[{i}].line"]}) for i, p in enumerate(projects)]
    title = _title_case_level(title)
    percents = percent_metric_values(master)
    summary = attach_percent_signs(localize_cv_wording(fixed["summary"], locale), percents)
    experience = [
        job.model_copy(
            update={
                "bullets": [attach_percent_signs(bullet, percents) for bullet in job.bullets]
            }
        )
        for job in experience
    ]

    # Redacción: lo último antes de armar el CV, sobre el texto final ya traducido.
    polish: dict[str, str] = {"summary": summary}
    for i, job in enumerate(experience):
        for j, bullet in enumerate(job.bullets):
            polish[f"experience[{i}].bullets[{j}]"] = bullet
    for i, project in enumerate(projects):
        polish[f"projects[{i}].line"] = project.line
    labels = {"summary": "summary"}
    for i, job in enumerate(experience):
        for j in range(len(job.bullets)):
            labels[f"experience[{i}].bullets[{j}]"] = f"bullet {j + 1} · {job.company} ({job.role})"
    for i, project in enumerate(projects):
        labels[f"projects[{i}].line"] = f"project · {project.name}"
    polished, quality = _quality_pass(polish, locale, protected, proofreader, labels)
    # El corrector (LLM) a veces regresa faltas que ya se habían arreglado («Automatizé»).
    polished = {key: localize_cv_wording(text, locale) if locale == "es" else text for key, text in polished.items()}
    summary = polished["summary"]
    experience = [
        job.model_copy(
            update={"bullets": [polished[f"experience[{i}].bullets[{j}]"] for j in range(len(job.bullets))]}
        )
        for i, job in enumerate(experience)
    ]
    projects = [p.model_copy(update={"line": polished[f"projects[{i}].line"]}) for i, p in enumerate(projects)]

    report = {
        "title_family": family,
        "summary_role_fixed": summary_role_fixed,
        "title_decision": {"vacancy": title_decision.original, "title": title, "action": title_decision.action,
                           "changes": [c for c in title_decision.changes if c != "ruido"],
                           "reason": title_decision.reason},
        "off_family_titles": off_family,
        "unverified_dates": unverified_dates,
        "rejected_claims": rejected,
        "weak_bullets": weak,
        "summary_claims": _summary_problems(summary, master) + _summary_stray_metrics(summary, experience),
        "language": language_report,
        "quality": quality,
        "missing_skills": missing_skills,
        "summary_dropped": summary_dropped,
        "summary_equivalence_removed": equivalence_removed,
        "repeated_metrics": [
            item
            for item in repeated_before_after([(job.company, job.bullets) for job in experience])
            if item[0] not in _confirmed_distinct(master)
        ],
    }
    report["notes"] = _verification_notes(report)

    cv = CvDocument(
        id=base.id,
        label=base.label,
        keywords=keywords,
        name=str(master.get("name") or base.name),
        title=title or base.title,
        email=contact["email"] or base.email,
        phone=contact["phone"] or base.phone,
        linkedin=contact["linkedin"] or base.linkedin,
        location=contact["location"] or base.location,
        summary=summary,
        experience=experience or base.experience,
        projects=projects,
        stack=stack,
        tech_skills=stack_to_tech_skills(stack),
        education=education_line(master, locale) or base.education,
        certifications=cert_names(master, locale) or base.certifications,
        languages=language_lines(master, locale) or base.languages,
        locale=locale,
    )
    # Compuerta: errores que un reclutador nota. Se arregla una vez solo la parte mala; si sigue
    # mal, el CV queda bloqueado y la cola explica por qué (no llega al historial).
    from ..cv_gate import GateResult, run_gate

    cv, gate = run_gate(
        cv,
        master,
        _gate_fixer(proofreader, locale, protected),
        repeated_metrics=report["repeated_metrics"],
        # Sin traductor (pruebas, modo sin red) el idioma no se puede arreglar: solo se avisa.
        language_unresolved=((language_report or {}).get("unresolved") or []) if translator else [],
    )
    if gate.fixed and not gate.blocked:
        # Lo que la compuerta quitó se repone con el siguiente hecho del perfil, y se vuelve a revisar.
        cv, refilled = _refill_after_gate(cv, master, companies, budgets, vacancy_text, locale, translator, protected)
        if refilled:
            from ..cv_gate import run_gate as _run_gate_again

            cv, again = _run_gate_again(
                cv, master, None, repeated_metrics=report["repeated_metrics"], language_unresolved=[]
            )
            gate = GateResult(blocked=again.blocked, problems=again.problems, fixed=gate.fixed + refilled + again.fixed)
    if not gate.blocked:
        cv, summary_fixed = _summary_without_unbacked_tech(cv, master)
        if summary_fixed:
            gate = GateResult(blocked=gate.blocked, problems=gate.problems, fixed=gate.fixed + summary_fixed)
    report["gate"] = gate.as_dict()
    if gate.blocked:
        report["notes"].append(f"CV bloqueado por la compuerta: {gate.reason()}")

    # Revisión para la app: nota de redacción y palabras clave de la vacante que quedaron (o no).
    from ..cv_review import build_review, keyword_coverage

    report["coverage"] = keyword_coverage(cv, master, vacancy_text, data.get("keywords") or [])
    report["review"] = build_review(report)
    return cv, report


