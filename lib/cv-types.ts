export type Experience = {
  company: string;
  role: string;
  period: string;
  bullets: string[];
};

/** Proyecto freelance (cliente sin relación laboral): nombre, una línea con su cifra y el stack. */
export type FreelanceProject = {
  name: string;
  line: string;
  stack: string;
};

export type TechSkills = {
  front: string[];
  back: string[];
  ux: string[];
  test: string[];
};

export type {
  Conflict as MasterConflict,
  Experience as MasterExperience,
  MasterProfile,
  MasterSkillKind,
  MasterSkills,
} from "./master-profile";

export {
  emptyMasterSkills,
  MASTER_SKILL_KINDS,
} from "./master-profile";

export type CVStack = {
  frontend: string;
  styling: string;
  backend: string;
  /** IA (LLMs, RAG, agentes) y bases de datos. Los CVs viejos no las traen. */
  ai?: string;
  databases?: string;
  state: string;
  cloud: string;
  mobile: string;
  architecture: string;
  testing: string;
  quality: string;
};

export type CVData = {
  name: string;
  title: string;
  email: string;
  phone: string;
  linkedin: string;
  location?: string;
  summary: string;
  experience: Experience[];
  /** Hasta 3, elegidos por la vacante. Vacío = la sección no se muestra. */
  projects?: FreelanceProject[];
  stack: CVStack;
  tech_skills: TechSkills;
  education: string;
  certifications: string;
  languages?: string[];
  locale?: "en" | "es";
};

/** Perfil en knowledge base: datos del template + metadatos para el matcher. */
export type CvProfile = CVData & {
  id: string;
  label: string;
  keywords: string[];
};

export type MatchResponse = {
  chosen_cv_id: string;
  match_score: number;
  match_reason: string;
  cv: CvProfile;
  vacancy_excerpt: string;
  raw_meta?: Record<string, unknown>;
};

export type TailorResponse = {
  cv: CvProfile;
  match_percent: number;
  reason: string;
  notes_to_verify: string[];
  gaps: string[];
  reinforcement_plan: string[];
  raw_meta?: Record<string, unknown>;
  saved_id?: string | null;
  cv_name?: string | null;
  company_name?: string | null;
  vacancy_url?: string | null;
};

export type HistoryJobStatus = "queued" | "generating" | "ready" | "error";

export type HistorySummary = {
  id: string;
  vacancy_title: string;
  created_at: string;
  match_percent: number;
  target_role: string;
  cv_name?: string;
  company_name?: string;
  vacancy_url?: string | null;
  status?: HistoryJobStatus;
  error?: string;
  queue_position?: number | null;
  /** Id del CV original cuando esta entrada es una regeneración. */
  regenerated_from?: string | null;
  /** Cuándo se abrió el enlace de la vacante desde este CV (= postulada). */
  applied_at?: string | null;
  applied_via?: string | null;
  /** pending | opened (abriste el enlace, falta confirmar) | applied | blocked (no pudiste) | declined */
  application_status?: ApplicationStatus;
  application_reason?: ApplicationReason | null;
  application_note?: string | null;
  application_at?: string | null;
};

export type HistoryDetail = {
  id: string;
  vacancy_title: string;
  vacancy_text: string;
  created_at: string;
  match_percent: number;
  reason: string;
  cv?: CvProfile | null;
  cv_name?: string;
  company_name?: string;
  vacancy_url?: string | null;
  status?: HistoryJobStatus;
  error?: string;
  queue_position?: number | null;
  regenerated_from?: string | null;
  /** Fechas omitidas, bullets descartados y textos sin traducir (verificación del backend). */
  notes_to_verify?: string[];
  /** Nota de redacción y palabras clave de la vacante. Ausente en CVs generados antes. */
  review?: CvReview | null;
};

/** Revisión que el backend calcula al generar el CV (app/cv_review.py). */
export type CvReview = {
  quality_score: number | null;
  quality_errors: number;
  quality_warnings: number;
  quality_issues: string[];
  coverage: {
    matched: string[];
    missing: string[];
    percent: number | null;
    /** Palabras clave que respalda un bullet o proyecto, no solo la lista de skills. */
    in_experience?: string[];
    experience_percent?: number | null;
  };
};

export function pickCvData(profile: CvProfile): CVData {
  const { id: _i, label: _l, keywords: _k, ...data } = profile;
  void _i;
  void _l;
  void _k;
  return data;
}

export const emptyStack = (): CVStack => ({
  frontend: "",
  styling: "",
  backend: "",
  ai: "",
  databases: "",
  state: "",
  cloud: "",
  mobile: "",
  architecture: "",
  testing: "",
  quality: "",
});

export const emptyTechSkills = (): TechSkills => ({
  front: [],
  back: [],
  ux: [],
  test: [],
});

/** Lista en `/extension-jobs` y respuesta de `POST /v1/extension/optimize`. */
export type ExtensionJobSummary = {
  id: string;
  vacancy_title: string;
  source_site: string;
  created_at: string;
  chosen_cv_id: string;
  match_score: number;
  tailor_match_percent: number;
};

/** Respuesta completa de POST/GET `/v1/extension/...` (incluye CV generado). */
export type ExtensionOptimizeJob = {
  id: string;
  vacancy_title: string;
  source_site: string;
  created_at: string;
  match: MatchResponse;
  tailor: TailorResponse;
};

export type ApplicationStatus = "pending" | "opened" | "applied" | "blocked" | "declined";
export type ApplicationReason = "link_down" | "needs_signup" | "closed" | "not_interested" | "bad_fit" | "other";
