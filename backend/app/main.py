from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
import asyncio
import fcntl
import logging
import json
import os
from pathlib import Path

from pydantic import BaseModel
from typing import Any, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import (
    http_exception_handler as default_http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from .profile_store import ProfileValidationError, kb_dir as profile_kb_dir, write_profile
from .cv_history import get_generated_cv, list_generated_summaries, update_generated_cv_name
from .cv_queue import (
    BATCH_SIZE,
    QueueEnqueueOut,
    QueueFlushOut,
    QueueRegenerateOut,
    QueueRetryFailedOut,
    QueueStatusOut,
    STATUS_ERROR,
    enqueue_optimize,
    enqueue_regeneration,
    failed_count,
    flush_batch,
    generating_count,
    get_queue_job,
    list_pending_jobs,
    queue_position,
    queue_status,
    queued_count,
    retry_failed_batch,
    retry_queue_job,
    start_queue_worker,
    stop_queue_worker,
    wait_for_job,
)
from . import applications
from .discovery_routes import router as discovery_router
from .evaluation_routes import _mark_email_lead, router as evaluation_router, schedule_shadow_evaluation
from .extension_routes import router as extension_router
from .fetch_vacancy import text_from_url
from .llm import (
    GEMINI_QUOTA_USER_MESSAGE,
    LLM_UNAVAILABLE_USER_MESSAGE,
    get_cv_llm_backend,
    is_model_unavailable,
    is_quota_or_rate_limit,
    llm_user_message,
)
from .matcher import load_all_cvs
from .vacancy_pipeline import (
    vacancy_blob_from_text_and_url,
    run_match_for_blob,
)
from .compact_master import load_compact_profile
from .locale_util import language_lines, attach_percent_signs, percent_metric_values
from .career_kb import (
    EvidenceIn,
    ExperienceEditItem,
    ExperienceEditsIn,
    ProfileContentIn,
    UserValidationIn,
    apply_evidence,
    apply_experience_edits,
    evidence_gaps,
    apply_profile_content,
    apply_user_validation,
    sync_skill_aliases,
)
from .models import (
    CvDocument,
    HistoryDetailOut,
    HistoryListResponse,
    HistoryRegenerateIn,
    HistoryRenameIn,
    HistorySummaryOut,
    MasterSkills,
    MatchResponse,
    TailorRequest,
    TailorResponse,
    TechSkills,
    VacancyRequest,
)

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logging.basicConfig(level=logging.INFO, force=True)
logging.getLogger("app.llm.gemini_backend").setLevel(logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await start_queue_worker()
    yield
    await stop_queue_worker()


app = FastAPI(title="CV Generator API", version="0.1.0", lifespan=lifespan)


@app.exception_handler(HTTPException)
async def _log_http_exception(request: Request, exc: HTTPException):
    if exc.status_code >= 400:
        logger.warning(
            "HTTP %s %s — detail=%s",
            exc.status_code,
            request.url.path,
            exc.detail,
        )
    return await default_http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def _log_validation(request: Request, exc: RequestValidationError):
    logger.warning(
        "Validation error %s — body no coincide con el schema: %s",
        request.url.path,
        exc.errors(),
    )
    return await request_validation_exception_handler(request, exc)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
    # Next en LAN + MV3 chrome-extension:// + HTTPS de portales (Indeed, LinkedIn, etc.):
    # un content script que hace fetch() hereda el Origin de la página, no el de la extensión.
    allow_origin_regex=(
        r"^http://[^/]+:3000$"
        r"|^chrome-extension://.+$"
        r"|^https://.+$"
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(extension_router)
app.include_router(evaluation_router)
app.include_router(discovery_router)

def _kb_dir() -> Path:
    return profile_kb_dir()


def _kb_path_for(cv_id: str) -> Path:
    safe = cv_id.strip()
    if not safe or "/" in safe or "\\" in safe or ".." in safe:
        raise HTTPException(status_code=400, detail="cv_id inválido")
    return _kb_dir() / f"{safe}.json"


def _master_profile_path() -> Path:
    return _kb_dir() / "master_profile.json"


@contextmanager
def _locked_master():
    lock_path = _kb_dir() / ".master_profile.lock"
    with open(lock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _load_master_profile() -> dict:
    p = _master_profile_path()
    if not p.exists():
        raise HTTPException(status_code=404, detail="Perfil maestro no encontrado")
    return json.loads(p.read_text(encoding="utf-8"))


def _save_master_profile(raw: dict) -> None:
    """Valida, respalda el perfil anterior en knowledge_base/backups/ y escribe atómicamente."""
    try:
        write_profile(raw, _master_profile_path())
    except ProfileValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="El perfil tiene errores y no se guardó: " + "; ".join(exc.errors[:8]),
        ) from exc


def _skills_empty(skills: Optional[dict]) -> bool:
    if not skills:
        return True
    return all(not (skills.get(key) or []) for key in skills)


def _apply_skills(raw: dict, skills: MasterSkills) -> None:
    dumped = skills.model_dump()
    existing = raw.get("skills") or {}
    if _skills_empty(dumped) and not _skills_empty(existing):
        raise HTTPException(
            status_code=400,
            detail="Rechazado: el payload de skills está vacío y borraría el perfil.",
        )
    raw["skills"] = dumped
    sync_skill_aliases(raw, dumped)


class MasterProfilePatchIn(BaseModel):
    skills: Optional[MasterSkills] = None
    experience: Optional[List[ExperienceEditItem]] = None
    content: Optional[ProfileContentIn] = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/cvs", response_model=list[CvDocument])
def list_cvs() -> list[CvDocument]:
    return load_all_cvs()


@app.get("/v1/cvs/{cv_id}", response_model=CvDocument)
def get_cv(cv_id: str) -> CvDocument:
    p = _kb_path_for(cv_id)
    if not p.exists():
        for cv in load_all_cvs():
            if cv.id == cv_id:
                return cv
        raise HTTPException(status_code=404, detail="CV no encontrado")
    data = json.loads(p.read_text(encoding="utf-8"))
    return CvDocument.model_validate(data)


@app.put("/v1/cvs/{cv_id}/tech-skills", response_model=CvDocument)
def put_tech_skills(cv_id: str, skills: TechSkills) -> CvDocument:
    p = _kb_path_for(cv_id)
    if not p.exists():
        raise HTTPException(status_code=404, detail="CV no encontrado")

    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["tech_skills"] = skills.model_dump()
    p.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return CvDocument.model_validate(raw)


@app.get("/v1/master-profile")
def get_master_profile() -> dict:
    return _load_master_profile()


@app.get("/v1/master-profile/compact")
def get_compact_profile() -> dict:
    """Perfil compacto que recibe el modelo (para depurar qué ve Gemini/OpenAI)."""
    return load_compact_profile()


@app.put("/v1/master-profile/skills")
def put_master_skills(skills: MasterSkills) -> dict:
    with _locked_master():
        raw = _load_master_profile()
        _apply_skills(raw, skills)
        _save_master_profile(raw)
        return raw


@app.put("/v1/master-profile/validations")
def put_master_validation(body: UserValidationIn) -> dict:
    with _locked_master():
        raw = _load_master_profile()
        apply_user_validation(raw, body.field.strip(), body.resolvedValue.strip())
        _save_master_profile(raw)
        return raw


@app.get("/v1/master-profile/evidence-gaps")
def get_evidence_gaps() -> dict:
    """Cifras sin «cómo» y cargos sin alcance: lo que el CV todavía no puede argumentar."""
    return {"gaps": evidence_gaps(_load_master_profile())}


@app.put("/v1/master-profile/evidence")
def put_evidence(body: EvidenceIn) -> dict:
    with _locked_master():
        raw = _load_master_profile()
        apply_evidence(raw, body)
        _save_master_profile(raw)
        return {"gaps": evidence_gaps(raw)}


@app.put("/v1/master-profile/experience")
def put_master_experience(body: ExperienceEditsIn) -> dict:
    if not body.items:
        raise HTTPException(status_code=400, detail="items vacío")
    with _locked_master():
        raw = _load_master_profile()
        apply_experience_edits(raw, body.items)
        _save_master_profile(raw)
        return raw


@app.put("/v1/master-profile")
def put_master_profile_patch(body: MasterProfilePatchIn) -> dict:
    if body.skills is None and not body.experience and body.content is None:
        raise HTTPException(status_code=400, detail="Nada que guardar")
    with _locked_master():
        raw = _load_master_profile()
        if body.content is not None:
            apply_profile_content(raw, body.content)
        elif body.experience:
            apply_experience_edits(raw, body.experience)
        if body.skills is not None:
            _apply_skills(raw, body.skills)
        _save_master_profile(raw)
        return raw


class KnownSkillIn(BaseModel):
    name: str
    category: Optional[str] = None


class AddKnownSkillsIn(BaseModel):
    items: List[KnownSkillIn]
    evaluation_id: Optional[str] = None
    queue_if_admitted: bool = True


@app.post("/v1/master-profile/known-skills")
def add_known_skills(body: AddKnownSkillsIn) -> dict:
    """«Sí lo sé»: agrega al perfil maestro tecnologías que la vacante pedía y que sí dominas, y vuelve
    a puntuar esa vacante (sin LLM). Si ahora se aprueba, pasa a la cola de CVs."""
    from . import discovery, evaluation_store, profile_gaps

    items = [i.model_dump() for i in body.items if i.name.strip()]
    if not items:
        raise HTTPException(status_code=400, detail="No hay tecnologías que agregar")
    ev = None
    if body.evaluation_id:
        ev = evaluation_store.get_evaluation(body.evaluation_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Evaluación no encontrada")
    with _locked_master():
        raw = _load_master_profile()
        added, already = profile_gaps.add_skills(raw, items)
        if added:
            _apply_skills(raw, MasterSkills.model_validate(raw.get("skills") or {}))
            _save_master_profile(raw)
    out: dict[str, Any] = {"added": added, "already": already}
    if ev is not None:
        new = profile_gaps.rescore(ev, raw) or ev
        out["before"] = {"decision": ev.get("decision"), "fit_score": ev.get("fit_score")}
        out["evaluation"] = profile_gaps.summary(new)
        if (body.queue_if_admitted and new.get("decision") == "ADMITTED" and ev.get("decision") != "ADMITTED"
                and new.get("vacancy_url")):
            def post(path: str, payload: dict) -> dict:
                if path == "/v1/queue":
                    res = enqueue_optimize(payload["vacancy_text"], vacancy_url=payload.get("vacancy_url"),
                                           company_name=payload.get("company_name"))
                    return res.model_dump() if hasattr(res, "model_dump") else dict(res)
                res = flush_batch()
                return res.model_dump() if hasattr(res, "model_dump") else {}

            out["queued"] = discovery.auto_queue(
                [{"url": new["vacancy_url"], "title": new.get("title") or "", "company": new.get("company_name") or "",
                  "text": new.get("vacancy_text") or ""}], post)
    return out


def _with_profile_location(cv: Optional[CvDocument]) -> Optional[CvDocument]:
    """Los CVs ya guardados no traían ubicación ni idiomas. Se completan con el perfil maestro."""
    if cv is None:
        return cv
    updates: dict = {}
    try:
        master = load_compact_profile()
    except Exception:
        return cv
    if not (cv.location or "").strip():
        contact = master.get("contact") or {}
        location = str(contact.get("location") or "").strip()
        if location and not location.lower().startswith("omitido"):
            updates["location"] = location
    if not cv.languages:
        lines = language_lines(master, cv.locale or "es")
        if lines:
            updates["languages"] = lines
    percents = percent_metric_values(master)
    summary = attach_percent_signs(cv.summary or "", percents)
    if summary != (cv.summary or ""):
        updates["summary"] = summary
    jobs = []
    bullets_changed = False
    for job in cv.experience:
        bullets = [attach_percent_signs(item, percents) for item in job.bullets]
        if bullets != list(job.bullets):
            bullets_changed = True
            jobs.append(job.model_copy(update={"bullets": bullets}))
        else:
            jobs.append(job)
    if bullets_changed:
        updates["experience"] = jobs
    if not updates:
        return cv
    return cv.model_copy(update=updates)


def _tailor_from_history(item_id: str) -> TailorResponse:
    record = get_generated_cv(item_id)
    if record is None:
        raise HTTPException(status_code=500, detail="El CV se generó pero no quedó en el historial.")
    return TailorResponse(
        cv=_with_profile_location(record.cv),
        match_percent=record.match_percent,
        reason=record.reason,
        notes_to_verify=record.notes_to_verify,
        raw_meta={"review": record.review} if record.review else {},
        saved_id=record.id,
        cv_name=record.cv_name or None,
        company_name=record.company_name or None,
        vacancy_url=record.vacancy_url,
    )


def _history_from_generated(item) -> HistorySummaryOut:
    data = item.model_dump()
    data["status"] = "ready"
    return HistorySummaryOut.model_validate(data)


def _history_from_queue(job) -> HistorySummaryOut:
    pos = queue_position(job.id) or None
    return HistorySummaryOut(
        id=job.id,
        vacancy_title=job.vacancy_title,
        created_at=job.created_at,
        match_percent=job.match_percent,
        target_role="",
        cv_name=job.cv_name or job.vacancy_title,
        company_name=job.company_name or "",
        vacancy_url=job.vacancy_url,
        status=job.status,
        error=job.error or "",
        queue_position=pos,
        regenerated_from=job.regenerated_from,
    )


@app.post("/v1/queue", response_model=QueueEnqueueOut)
async def enqueue_cv(body: VacancyRequest) -> QueueEnqueueOut:
    """Encola la vacante en el lote (auto a 5, o flush manual)."""
    try:
        out = enqueue_optimize(
            body.vacancy_text or "",
            vacancy_url=body.vacancy_url,
            company_name=body.company_name,
        )
        # Modo sombra (CV_EVALUATOR_SHADOW=1): evalúa en segundo plano; no cambia la respuesta.
        schedule_shadow_evaluation(
            body.vacancy_text or "", vacancy_url=body.vacancy_url, company_name=body.company_name
        )
        _mark_email_lead(body.vacancy_url, "done")
        return out
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e


@app.get("/v1/queue/status", response_model=QueueStatusOut)
async def get_queue_status() -> QueueStatusOut:
    return queue_status()


@app.post("/v1/queue/flush", response_model=QueueFlushOut)
async def flush_queued_cvs() -> QueueFlushOut:
    try:
        return flush_batch()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/v1/queue/retry-failed", response_model=QueueRetryFailedOut)
async def retry_failed_queued_cvs() -> QueueRetryFailedOut:
    return retry_failed_batch()


@app.post("/v1/queue/{job_id}/retry", response_model=QueueEnqueueOut)
async def retry_queued_cv(job_id: str) -> QueueEnqueueOut:
    try:
        return retry_queue_job(job_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e


@app.post("/v1/optimize", response_model=TailorResponse)
async def optimize_cv(body: VacancyRequest) -> TailorResponse:
    text = (body.vacancy_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Pega el texto de la vacante.")
    try:
        queued = enqueue_optimize(
            text,
            vacancy_url=body.vacancy_url,
            company_name=body.company_name,
        )
        finished = await wait_for_job(queued.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except asyncio.TimeoutError as e:
        raise HTTPException(
            status_code=504,
            detail="La cola tardó demasiado. Revisa el historial: el CV puede seguir generándose.",
        ) from e
    if finished.status == STATUS_ERROR:
        err = finished.error or "No se pudo generar el CV"
        if GEMINI_QUOTA_USER_MESSAGE in err:
            raise HTTPException(status_code=429, detail=err)
        if LLM_UNAVAILABLE_USER_MESSAGE in err:
            raise HTTPException(status_code=503, detail=err)
        raise HTTPException(status_code=400, detail=err)
    return _tailor_from_history(finished.saved_id or finished.id)


@app.post("/v1/match", response_model=MatchResponse)
async def match_vacancy(body: VacancyRequest) -> MatchResponse:
    try:
        vacancy_blob = await vacancy_blob_from_text_and_url(
            body.vacancy_text or "",
            body.vacancy_url,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo leer la URL: {e!s}") from e
    return await run_match_for_blob(vacancy_blob)


@app.get("/v1/history", response_model=HistoryListResponse)
async def list_cv_history() -> HistoryListResponse:
    generated = [_history_from_generated(i) for i in list_generated_summaries()]
    marks = applications.state()
    for item in generated:
        st = applications.status_for(item.id, item.vacancy_url, marks)
        if st:
            item.application_status, item.application_at = st["status"], st["at"]
            item.application_reason, item.application_note = st.get("reason") or None, st.get("note") or None
            if st["status"] == "applied":
                item.applied_at, item.applied_via = st["at"], st.get("via")
    seen = {item.id for item in generated}
    pending = [_history_from_queue(job) for job in list_pending_jobs() if job.id not in seen]
    items = pending + generated
    items.sort(key=lambda item: item.created_at, reverse=True)
    return HistoryListResponse(
        items=items,
        batch_size=BATCH_SIZE,
        queued_count=queued_count(),
        generating_count=generating_count(),
        failed_count=failed_count(),
    )


@app.get("/v1/history/{item_id}", response_model=HistoryDetailOut)
async def get_cv_history_item(item_id: str) -> HistoryDetailOut:
    record = get_generated_cv(item_id)
    if record is not None:
        return HistoryDetailOut(
            id=record.id,
            vacancy_title=record.vacancy_title,
            vacancy_text=record.vacancy_text,
            created_at=record.created_at,
            match_percent=record.match_percent,
            reason=record.reason,
            cv=_with_profile_location(record.cv),
            cv_name=record.cv_name or "",
            company_name=record.company_name or "",
            vacancy_url=record.vacancy_url,
            status="ready",
            notes_to_verify=record.notes_to_verify,
            regenerated_from=record.regenerated_from,
            review=record.review,
        )
    job = get_queue_job(item_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No hay un CV guardado con ese id.")
    return HistoryDetailOut(
        id=job.id,
        vacancy_title=job.vacancy_title,
        vacancy_text=job.vacancy_text,
        created_at=job.created_at,
        match_percent=job.match_percent,
        reason=job.error or "",
        cv=None,
        cv_name=job.cv_name or job.vacancy_title,
        company_name=job.company_name or "",
        vacancy_url=job.vacancy_url,
        status=job.status,
        error=job.error or "",
        queue_position=queue_position(job.id) or None,
        regenerated_from=job.regenerated_from,
    )


@app.patch("/v1/history/{item_id}", response_model=HistoryDetailOut)
async def rename_cv_history_item(item_id: str, body: HistoryRenameIn) -> HistoryDetailOut:
    record = update_generated_cv_name(item_id, body.cv_name)
    if record is None:
        raise HTTPException(status_code=404, detail="No hay un CV guardado con ese id.")
    return HistoryDetailOut(
        id=record.id,
        vacancy_title=record.vacancy_title,
        vacancy_text=record.vacancy_text,
        created_at=record.created_at,
        match_percent=record.match_percent,
        reason=record.reason,
        cv=_with_profile_location(record.cv),
        cv_name=record.cv_name or "",
        company_name=record.company_name or "",
        vacancy_url=record.vacancy_url,
        notes_to_verify=record.notes_to_verify,
        regenerated_from=record.regenerated_from,
        review=record.review,
    )


class AppliedIn(BaseModel):
    applied: bool = True
    via: str = "link"  # «link»: abriste el enlace de la vacante; «manual»: lo marcaste tú


@app.post("/v1/history/{item_id}/applied")
async def mark_cv_applied(item_id: str, body: AppliedIn) -> dict:
    """Compatibilidad: abrir el enlace → «por confirmar»; a mano → postulada; applied=false → pendiente."""
    record = get_generated_cv(item_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No hay un CV guardado con ese id.")
    if body.applied and applications.applied_for(record.id, record.vacancy_url):
        return {"ok": True, "already": True}
    ev = applications.mark(record.id, vacancy_url=record.vacancy_url, via=body.via, applied=body.applied)
    return {"ok": True, "status": ev["status"], "applied_at": ev["at"] if ev["status"] == "applied" else None}


class ApplicationStatusIn(BaseModel):
    status: str
    reason: str = ""
    note: str = ""
    via: str = "manual"


@app.post("/v1/history/{item_id}/application")
async def set_cv_application(item_id: str, body: ApplicationStatusIn) -> dict:
    """Qué pasó con la vacante de este CV: abierta, postulada, no pude (motivo) o descartada."""
    record = get_generated_cv(item_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No hay un CV guardado con ese id.")
    cur = applications.status_for(record.id, record.vacancy_url)
    if body.status == "opened" and cur and cur["status"] in ("applied", "declined"):
        return {"ok": True, "already": True, "status": cur["status"], "at": cur["at"]}  # abrirla otra vez no cambia nada
    try:
        ev = applications.set_status(record.id, vacancy_url=record.vacancy_url, status=body.status,
                                     reason=body.reason, note=body.note, via=body.via)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "status": ev["status"], "reason": ev["reason"] or None, "note": ev["note"] or None,
            "at": ev["at"]}


@app.post("/v1/history/regenerate", response_model=QueueRegenerateOut)
async def regenerate_cv_history_items(body: HistoryRegenerateIn) -> QueueRegenerateOut:
    """Regenera CVs del historial (uno o varios) con la vacante guardada, en lotes de 5."""
    try:
        return enqueue_regeneration(body.ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e


@app.post("/v1/tailor", response_model=TailorResponse)
async def tailor_cv(body: TailorRequest) -> TailorResponse:
    vacancy_parts: list[str] = []
    if body.vacancy_text and body.vacancy_text.strip():
        vacancy_parts.append(body.vacancy_text.strip())

    if body.vacancy_url and body.vacancy_url.strip():
        try:
            fetched = await text_from_url(body.vacancy_url.strip())
            vacancy_parts.append(fetched)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"No se pudo leer la URL: {e!s}") from e

    instr = (body.custom_instructions or "").strip()
    if instr:
        vacancy_parts.append("INSTRUCCIONES DEL USUARIO (aplica sobre el CV base):\n" + instr)

    vacancy_blob = "\n\n".join(vacancy_parts).strip()
    if not vacancy_blob:
        raise HTTPException(
            status_code=400,
            detail="Indica texto de vacante, una URL, o instrucciones para modificar el CV.",
        )

    try:
        llm = get_cv_llm_backend()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not llm.is_configured():
        raise HTTPException(
            status_code=400,
            detail="Configura credenciales LLM (p. ej. GEMINI_API_KEY si LLM_PROVIDER=gemini).",
        )

    try:
        cv_out, match_percent, reason, notes_to_verify, gaps, reinforcement_plan, meta = (
            await llm.tailor_cv(vacancy_blob, body.cv)
        )
    except Exception as e:
        if is_quota_or_rate_limit(e):
            logger.warning("[/v1/tailor] Cuota Gemini (429): %s", str(e)[:400])
            raise HTTPException(status_code=429, detail=llm_user_message(e)) from e
        if is_model_unavailable(e):
            logger.warning("[/v1/tailor] Gemini 503: %s", str(e)[:400])
            raise HTTPException(status_code=503, detail=llm_user_message(e)) from e
        raise
    meta.update({"vacancy_chars": len(vacancy_blob), "flow": "tailor"})

    return TailorResponse(
        cv=cv_out,
        match_percent=match_percent,
        reason=reason,
        notes_to_verify=notes_to_verify,
        gaps=gaps,
        reinforcement_plan=reinforcement_plan,
        raw_meta=meta,
    )
