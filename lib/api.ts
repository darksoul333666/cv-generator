import type { ProfileContentPayload } from "./profile-draft";
import type {
  ApplicationReason,
  ApplicationStatus,
  CvProfile,
  ExtensionJobSummary,
  ExtensionOptimizeJob,
  HistoryDetail,
  HistorySummary,
  MasterProfile,
  MasterSkills,
  MatchResponse,
  TailorResponse,
  TechSkills,
} from "./cv-types";
import { splitVacancyMeta } from "./vacancy-meta";

export type ExperiencePatchItem = {
  id: string;
  startDate: string | null;
  endDate: string | null;
  current: boolean;
  employmentType: string | null;
};

const DEFAULT_API = "http://127.0.0.1:8000";

export function apiBase(): string {
  return process.env.NEXT_PUBLIC_PY_API_URL ?? DEFAULT_API;
}

export async function optimizeCv(vacancyText: string): Promise<TailorResponse> {
  const meta = splitVacancyMeta(vacancyText);
  const res = await fetch(`${apiBase()}/v1/optimize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      vacancy_text: meta.text,
      company_name: meta.companyName,
      vacancy_url: meta.vacancyUrl,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    let detail = res.statusText;
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d))
        detail = d.map((x) => JSON.stringify(x)).join("; ");
      else if (d != null) detail = String(d);
    }
    throw new Error(detail || `Error ${res.status}`);
  }
  return res.json() as Promise<TailorResponse>;
}

export async function matchVacancy(input: {
  vacancy_text: string;
  vacancy_url?: string | null;
}): Promise<MatchResponse> {
  const res = await fetch(`${apiBase()}/v1/match`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      vacancy_text: input.vacancy_text,
      vacancy_url: input.vacancy_url || null,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    let detail = res.statusText;
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d))
        detail = d.map((x) => JSON.stringify(x)).join("; ");
      else if (d != null) detail = String(d);
    }
    throw new Error(detail || `Error ${res.status}`);
  }
  return res.json() as Promise<MatchResponse>;
}

export async function tailorCv(input: {
  vacancy_text: string;
  vacancy_url?: string | null;
  custom_instructions?: string;
  cv: CvProfile;
}): Promise<TailorResponse> {
  const res = await fetch(`${apiBase()}/v1/tailor`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      vacancy_text: input.vacancy_text,
      vacancy_url: input.vacancy_url || null,
      custom_instructions: input.custom_instructions?.trim() || "",
      cv: input.cv,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    let detail = res.statusText;
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d))
        detail = d.map((x) => JSON.stringify(x)).join("; ");
      else if (d != null) detail = String(d);
    }
    throw new Error(detail || `Error ${res.status}`);
  }
  return res.json() as Promise<TailorResponse>;
}

export async function listCvs(): Promise<CvProfile[]> {
  const res = await fetch(`${apiBase()}/v1/cvs`, { method: "GET" });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<CvProfile[]>;
}

export async function getCv(cvId: string): Promise<CvProfile> {
  const res = await fetch(`${apiBase()}/v1/cvs/${encodeURIComponent(cvId)}`, {
    method: "GET",
  });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<CvProfile>;
}

export async function getMasterProfile(): Promise<MasterProfile> {
  const res = await fetch(`${apiBase()}/v1/master-profile`, { method: "GET" });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<MasterProfile>;
}

export type EvidenceGap = {
  experienceId: string;
  company: string;
  kind: "achievement" | "scope" | "hidden";
  achievementIndex?: number;
  description?: string;
  metric?: string;
  missing: string[];
  current?: Record<string, unknown>;
  question: string;
};

export type EvidenceInput = {
  experienceId: string;
  achievementIndex?: number | null;
  context?: string;
  action?: string;
  measurement?: string;
  technologies?: string[];
  before?: string;
  after?: string;
  teamSize?: string;
  highlights?: string[];
  roles?: string[];
  responsibilities?: string[];
  showInCv?: boolean;
};

/** Cifras sin «cómo» y cargos sin alcance declarado. */
export async function getEvidenceGaps(): Promise<EvidenceGap[]> {
  const res = await fetch(`${apiBase()}/v1/master-profile/evidence-gaps`, { method: "GET" });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  const body = (await res.json()) as { gaps: EvidenceGap[] };
  return body.gaps;
}

export async function putEvidence(input: EvidenceInput): Promise<EvidenceGap[]> {
  const res = await fetch(`${apiBase()}/v1/master-profile/evidence`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  const body = (await res.json()) as { gaps: EvidenceGap[] };
  return body.gaps;
}

export async function putMasterPatch(input: {
  skills?: MasterSkills;
  experience?: ExperiencePatchItem[];
  content?: ProfileContentPayload;
}): Promise<MasterProfile> {
  const res = await fetch(`${apiBase()}/v1/master-profile`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") throw new Error(d);
      if (Array.isArray(d)) {
        throw new Error(
          d
            .map((item) => {
              if (typeof item === "string") return item;
              if (item && typeof item === "object" && "msg" in item) {
                return String((item as { msg: unknown }).msg);
              }
              return JSON.stringify(item);
            })
            .join("; "),
        );
      }
    }
    throw new Error(res.statusText || `Error ${res.status}`);
  }
  return res.json() as Promise<MasterProfile>;
}

export async function putMasterExperience(
  items: ExperiencePatchItem[],
): Promise<MasterProfile> {
  const res = await fetch(`${apiBase()}/v1/master-profile/experience`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") throw new Error(d);
    }
    throw new Error(res.statusText || `Error ${res.status}`);
  }
  return res.json() as Promise<MasterProfile>;
}

export async function putMasterValidation(input: {
  field: string;
  resolvedValue: string;
}): Promise<MasterProfile> {
  const res = await fetch(`${apiBase()}/v1/master-profile/validations`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") throw new Error(d);
    }
    throw new Error(res.statusText || `Error ${res.status}`);
  }
  return res.json() as Promise<MasterProfile>;
}

export async function putTechSkills(
  cvId: string,
  skills: TechSkills,
): Promise<CvProfile> {
  const res = await fetch(
    `${apiBase()}/v1/cvs/${encodeURIComponent(cvId)}/tech-skills`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(skills),
    },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") throw new Error(d);
    }
    throw new Error(res.statusText || `Error ${res.status}`);
  }
  return res.json() as Promise<CvProfile>;
}

export async function extensionOptimize(input: {
  vacancy_text: string;
  vacancy_title?: string | null;
  source_site?: string | null;
}): Promise<ExtensionOptimizeJob> {
  const res = await fetch(`${apiBase()}/v1/extension/optimize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      vacancy_text: input.vacancy_text ?? "",
      vacancy_title: input.vacancy_title?.trim() || null,
      source_site: input.source_site?.trim() || null,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    let detail = res.statusText;
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d))
        detail = d.map((x) => JSON.stringify(x)).join("; ");
      else if (d != null) detail = String(d);
    }
    throw new Error(detail || `Error ${res.status}`);
  }
  return res.json() as Promise<ExtensionOptimizeJob>;
}

export async function listExtensionJobs(): Promise<{ jobs: ExtensionJobSummary[] }> {
  const res = await fetch(`${apiBase()}/v1/extension/jobs`, { method: "GET" });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<{ jobs: ExtensionJobSummary[] }>;
}

export async function getExtensionJob(jobId: string): Promise<ExtensionOptimizeJob> {
  const res = await fetch(
    `${apiBase()}/v1/extension/jobs/${encodeURIComponent(jobId)}`,
    { method: "GET" },
  );
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<ExtensionOptimizeJob>;
}

export async function listCvHistory(): Promise<{
  items: HistorySummary[];
  batch_size?: number;
  queued_count?: number;
  generating_count?: number;
  failed_count?: number;
}> {
  const res = await fetch(`${apiBase()}/v1/history`, { method: "GET" });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<{ items: HistorySummary[] }>;
}

export async function getCvHistoryItem(id: string): Promise<HistoryDetail> {
  const res = await fetch(
    `${apiBase()}/v1/history/${encodeURIComponent(id)}`,
    { method: "GET" },
  );
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<HistoryDetail>;
}

export type QueueEnqueueResult = {
  id: string;
  status: string;
  vacancy_title: string;
  position: number;
  pending: number;
  message: string;
  batch_size?: number;
  queued?: number;
  generating?: number;
};

export type QueueStatus = {
  batch_size: number;
  queued: number;
  generating: number;
  failed?: number;
  can_flush: boolean;
  can_retry_failed?: boolean;
  message: string;
};

export type QueueFlushResult = {
  started: number;
  queued: number;
  generating: number;
  batch_size: number;
  message: string;
};

export type QueueRetryFailedResult = {
  retried: number;
  started: number;
  queued: number;
  generating: number;
  failed: number;
  batch_size: number;
  can_retry_failed: boolean;
  message: string;
};

export type QueueRegenerateResult = {
  job_ids: string[];
  skipped: { id: string; reason: string }[];
  started: number;
  queued: number;
  generating: number;
  batch_size: number;
  message: string;
};

async function readApiError(res: Response, fallback: string): Promise<string> {
  const err = await res.json().catch(() => ({}));
  if (typeof err === "object" && err && "detail" in err) {
    const d = (err as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => JSON.stringify(x)).join("; ");
    if (d != null) return String(d);
  }
  return fallback || `Error ${res.status}`;
}

export async function enqueueCv(vacancyText: string): Promise<QueueEnqueueResult> {
  const meta = splitVacancyMeta(vacancyText);
  const res = await fetch(`${apiBase()}/v1/queue`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      vacancy_text: meta.text,
      company_name: meta.companyName,
      vacancy_url: meta.vacancyUrl,
    }),
  });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  return res.json() as Promise<QueueEnqueueResult>;
}

export async function getQueueStatus(): Promise<QueueStatus> {
  const res = await fetch(`${apiBase()}/v1/queue/status`, { method: "GET" });
  if (!res.ok) throw new Error(res.statusText || `Error ${res.status}`);
  return res.json() as Promise<QueueStatus>;
}

export async function flushQueueBatch(): Promise<QueueFlushResult> {
  const res = await fetch(`${apiBase()}/v1/queue/flush`, { method: "POST" });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  return res.json() as Promise<QueueFlushResult>;
}

export async function retryQueuedCv(id: string): Promise<QueueEnqueueResult> {
  const res = await fetch(
    `${apiBase()}/v1/queue/${encodeURIComponent(id)}/retry`,
    { method: "POST" },
  );
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  return res.json() as Promise<QueueEnqueueResult>;
}

export async function retryFailedQueueBatch(): Promise<QueueRetryFailedResult> {
  const res = await fetch(`${apiBase()}/v1/queue/retry-failed`, { method: "POST" });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  return res.json() as Promise<QueueRetryFailedResult>;
}

/** Regenera CVs del historial con la vacante guardada (lotes de 5 por petición). */
export async function regenerateCvHistory(ids: string[]): Promise<QueueRegenerateResult> {
  const res = await fetch(`${apiBase()}/v1/history/regenerate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  });
  if (!res.ok) throw new Error(await readApiError(res, res.statusText));
  return res.json() as Promise<QueueRegenerateResult>;
}

export async function renameCvHistoryItem(
  id: string,
  cvName: string,
): Promise<HistoryDetail> {
  const res = await fetch(
    `${apiBase()}/v1/history/${encodeURIComponent(id)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cv_name: cvName.trim() }),
    },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    let detail = res.statusText;
    if (typeof err === "object" && err && "detail" in err) {
      const d = (err as { detail: unknown }).detail;
      if (typeof d === "string") detail = d;
    }
    throw new Error(detail || `Error ${res.status}`);
  }
  return res.json() as Promise<HistoryDetail>;
}

export type DiscoverySearched = {
  source: string;
  name: string;
  site?: string | null;
  new_leads?: number;
  kind?: string;
  keys: string[];
  result: number | string;
  to_evaluate: number;
};

export type DiscoveryItem = {
  title: string;
  company: string;
  location: string;
  source: string;
  url: string;
  published: string;
  decision: string;
  fit_score: number | null;
  evaluation_id?: string | null;
  rescued?: boolean;
  queue?: "queued" | "pending";
  /** Por qué se aprobó o rechazó, en lenguaje claro. */
  why?: string;
  /** Tecnologías que pide y tu perfil no acredita (para «Sí lo sé»). */
  gaps?: SkillGap[];
  /** Se volvió a puntuar después (p. ej. agregaste tecnologías a tu perfil). */
  rescored?: boolean;
  /** Falló la primera evaluación (p. ej. el LLM no respondió) y se reintentó. */
  retried?: boolean;
  original_decision?: string;
  original_fit_score?: number | null;
};

export type SkillGap = {
  name: string;
  options: string[];
  /** required: la pide y no la tienes · partial: tienes algo parecido · nice: deseable */
  kind: "required" | "partial" | "nice";
  via?: string;
  category: string;
};

export type KnownSkillsResult = {
  added: { name: string; category: string }[];
  already: string[];
  before?: { decision: string; fit_score: number | null };
  evaluation?: { evaluation_id: string; decision: string; fit_score: number | null; why: string; gaps: SkillGap[] };
  queued?: { url: string; status: "queued" | "pending" }[];
};

/** «Sí lo sé»: agrega al perfil maestro tecnologías que sí dominas y vuelve a puntuar la vacante. */
export async function addKnownSkills(
  evaluationId: string | null | undefined,
  items: { name: string; category?: string }[],
): Promise<KnownSkillsResult> {
  const res = await fetch(`${apiBase()}/v1/master-profile/known-skills`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ evaluation_id: evaluationId || null, items }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "No se pudo actualizar tu perfil");
  return body as KnownSkillsResult;
}

export type DiscoverySummary = {
  started?: string;
  finished?: string;
  trigger?: string;
  evaluated: number;
  decisions: Record<string, number>;
  fetched?: Record<string, number | string>;
  searched?: DiscoverySearched[];
  filter?: Record<string, number>;
  max_age_days?: number;
  items?: DiscoveryItem[];
  pending_for_next_run?: number;
};

export type DiscoveryStatus = {
  running: boolean;
  started_at: string | null;
  error: string | null;
  summary: DiscoverySummary | null;
  last_run: DiscoverySummary | null;
};

export async function runDiscovery(): Promise<DiscoveryStatus & { started: boolean }> {
  const res = await fetch(`${apiBase()}/v1/discovery/run`, { method: "POST" });
  if (!res.ok) throw new Error("No se pudo lanzar la búsqueda");
  return res.json();
}

export async function getDiscoveryStatus(): Promise<DiscoveryStatus> {
  const res = await fetch(`${apiBase()}/v1/discovery/status`, { method: "GET" });
  if (!res.ok) throw new Error("No se pudo consultar la búsqueda");
  return res.json();
}

export function discoveryPageUrl(): string {
  return `${apiBase()}/v1/discovery/page`;
}

export async function listDiscoveryRuns(
  limit = 10,
  offset = 0,
): Promise<{ running: boolean; runs: DiscoverySummary[]; total: number }> {
  const res = await fetch(`${apiBase()}/v1/discovery/runs?limit=${limit}&offset=${offset}`, { method: "GET" });
  if (!res.ok) throw new Error("No se pudieron cargar las búsquedas");
  return res.json();
}

export type RetryErrorsResult = {
  retried: number;
  decisions: Record<string, number>;
  still_failing: number;
  queued: number;
};

/** Vuelve a evaluar las vacantes de una búsqueda que quedaron en «Error». Tarda ~1 minuto por cada 4. */
export async function retryDiscoveryErrors(started: string): Promise<RetryErrorsResult> {
  const res = await fetch(`${apiBase()}/v1/discovery/runs/retry-errors`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ started }),
  });
  if (!res.ok) throw new Error("No se pudo reintentar la evaluación");
  return res.json();
}

export type EmailLead = {
  source: "linkedin" | "indeed" | "occ";
  job_id: string;
  url: string;
  title: string;
  company: string;
  location: string;
  received_at: string;
  alert_subject?: string;
  status: "new" | "done" | "discarded";
};

export async function listEmailLeads(): Promise<{ configured: boolean; items: EmailLead[] }> {
  const res = await fetch(`${apiBase()}/v1/discovery/leads?status=new`, { method: "GET" });
  if (!res.ok) throw new Error("No se pudieron cargar las alertas por correo");
  return res.json();
}

export async function setEmailLeadStatus(url: string, status: EmailLead["status"]): Promise<void> {
  const res = await fetch(`${apiBase()}/v1/discovery/leads/status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, status }),
  });
  if (!res.ok) throw new Error("No se pudo actualizar la vacante");
}

export type SavedSearch = {
  id: string;
  site: "linkedin" | "indeed" | "occ";
  url: string;
  keys: string[];
  label: string;
  pages: number;
  enabled: boolean;
  expand?: boolean;
  created: string;
};

export async function getSweepKeywords(): Promise<{ keywords: string[]; default: string[] }> {
  const res = await fetch(`${apiBase()}/v1/discovery/sweep-keywords`, { method: "GET" });
  if (!res.ok) throw new Error("No se pudieron cargar los términos");
  return res.json();
}

export async function putSweepKeywords(keywords: string[]): Promise<string[]> {
  const res = await fetch(`${apiBase()}/v1/discovery/sweep-keywords`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ keywords }),
  });
  if (!res.ok) throw new Error("Pon al menos un término");
  return (await res.json()).keywords;
}

export async function listSavedSearches(): Promise<SavedSearch[]> {
  const res = await fetch(`${apiBase()}/v1/discovery/saved-searches`, { method: "GET" });
  if (!res.ok) throw new Error("No se pudieron cargar las búsquedas guardadas");
  return (await res.json()).items;
}

export async function deleteSavedSearch(id: string): Promise<void> {
  const res = await fetch(`${apiBase()}/v1/discovery/saved-searches/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!res.ok) throw new Error("No se pudo borrar");
}

/** Registra (o quita) la postulación de un CV. Abrir el enlace de la vacante desde Historial la marca. */
/** Qué pasó con la vacante de un CV: abierta, postulada, no pude (motivo) o descartada. */
export async function setCvApplication(
  id: string,
  status: ApplicationStatus,
  opts: { reason?: ApplicationReason; note?: string; via?: "link" | "manual" | "prompt" } = {},
): Promise<{ status: ApplicationStatus; at: string; already?: boolean }> {
  const res = await fetch(`${apiBase()}/v1/history/${encodeURIComponent(id)}/application`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, reason: opts.reason ?? "", note: opts.note ?? "", via: opts.via ?? "manual" }),
    keepalive: true, // que llegue aunque se abra otra pestaña
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "No se pudo registrar la postulación");
  return body;
}

export async function markCvApplied(id: string, applied = true, via: "link" | "manual" = "link"): Promise<string | null> {
  const res = await fetch(`${apiBase()}/v1/history/${encodeURIComponent(id)}/applied`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ applied, via }),
    keepalive: true, // que llegue aunque se abra otra pestaña
  });
  if (!res.ok) throw new Error("No se pudo registrar la postulación");
  const body = await res.json();
  return body.applied_at ?? (applied ? new Date().toISOString() : null);
}
