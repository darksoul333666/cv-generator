import { z } from "zod";
import { MASTER_SKILL_KINDS, type MasterProfile } from "./master-profile";

export const evidenceLevelSchema = z.enum([
  "verified",
  "documented",
  "claimed",
  "mentioned",
  "inferred",
  "conflicted",
]);

export const conflictImpactSchema = z.enum([
  "critical",
  "high",
  "medium",
  "low",
]);

const isoYearOrMonth = z
  .string()
  .regex(/^\d{4}(-\d{2})?$/, "Fecha debe ser YYYY o YYYY-MM")
  .or(z.literal(""));

const optionalDate = z.union([isoYearOrMonth, z.null()]).optional();

const contactCandidateSchema = z.object({
  value: z.string().min(1),
  evidenceLevel: evidenceLevelSchema,
  sourceRefs: z.array(z.string()),
  userValidated: z.boolean(),
});

const contactFieldSchema = z.object({
  value: z.string().nullable(),
  status: z.string().min(1),
  evidenceLevel: evidenceLevelSchema.optional(),
  sourceCount: z.number().int().nonnegative().nullable().optional(),
  userValidated: z.boolean(),
  candidates: z.array(contactCandidateSchema),
});

const masterSkillsSchema = z.object({
  languages: z.array(z.string()),
  frontend: z.array(z.string()),
  backend: z.array(z.string()),
  mobile: z.array(z.string()),
  databases: z.array(z.string()),
  cloud: z.array(z.string()),
  devops: z.array(z.string()),
  testing: z.array(z.string()),
  architecture: z.array(z.string()),
  payments: z.array(z.string()),
  security: z.array(z.string()),
  ai: z.array(z.string()),
  softSkills: z.array(z.string()),
});

const skillSchema = z.object({
  id: z.string().min(1),
  canonical: z.string().min(1),
  aliases: z.array(z.string()),
  categories: z.array(z.string()),
  evidenceLevel: evidenceLevelSchema,
  sourceCount: z.number().nullable().optional(),
  userValidated: z.boolean(),
});

const achievementSchema = z.object({
  description: z.string(),
  metric: z.object({
    value: z.number().nullable(),
    unit: z.string(),
    type: z.string(),
  }),
  status: z.string(),
  evidenceLevel: evidenceLevelSchema.optional(),
  safeForCV: z.boolean().optional(),
  requiresUserValidation: z.boolean().optional(),
  /** Cómo se logró y cómo se midió la cifra (pantalla Evidencia). */
  evidenceDetail: z.record(z.string(), z.unknown()).optional(),
  project: z.string().optional(),
});

const periodSchema = z.object({
  startDate: isoYearOrMonth,
  endDate: z.union([isoYearOrMonth, z.null()]).optional(),
  current: z.boolean().optional(),
  note: z.string().optional(),
});

const experienceSchema = z.object({
  // Lo que falta saber (va al modelo como «no lo afirmes») y aclaraciones del usuario.
  openQuestions: z.array(z.string()).optional(),
  notes: z.array(z.string()).optional(),
  id: z.string().min(1),
  company: z.string().min(1),
  roles: z.array(z.string()),
  titleQualifiers: z.array(z.string()).optional(),
  /** false: se queda en el perfil (línea de tiempo) pero no sale en CVs. */
  showInCv: z.boolean().optional(),
  showInCvNote: z.string().optional(),
  /** Etapas anteriores en la misma empresa (p. ej. UffPay 2024 y 2026–hoy). */
  additionalPeriods: z.array(periodSchema).optional(),
  /** Tamaño del equipo y lo que demuestra el cargo (pantalla Evidencia). */
  roleScope: z
    .object({
      teamSize: z.union([z.number(), z.string()]).optional(),
      highlights: z.array(z.string()).optional(),
      source: z.string().optional(),
    })
    .optional(),
  employmentType: z.string().nullable(),
  startDate: z.union([isoYearOrMonth, z.null()]),
  endDate: z.union([isoYearOrMonth, z.null()]),
  current: z.boolean().optional(),
  sortOrder: z.number().int().nonnegative().optional(),
  dateStatus: z.string(),
  sourceValues: z.record(z.string(), z.unknown()).optional(),
  originalValues: z.record(z.string(), z.unknown()).optional(),
  userValidated: z.boolean(),
  conflicts: z.array(z.string()),
  domain: z.array(z.string()),
  responsibilities: z.array(z.string()),
  technologies: z.array(z.string()),
  achievements: z.array(achievementSchema),
  cvContext: z.string().optional(),
  clients: z.array(z.string()).optional(),
  evidence: z.array(z.string()).optional(),
  sourceRefs: z.array(z.string()),
  evidenceLevel: evidenceLevelSchema,
  sourceCount: z.number().int().nonnegative().optional(),
}).superRefine((ex, ctx) => {
  // Un empleo oculto en CVs puede no tener cargo confirmado todavía.
  if (ex.roles.length === 0 && ex.showInCv !== false) {
    ctx.addIssue({ code: "custom", path: ["roles"], message: "Agrega al menos un rol" });
  }
});

const projectSchema = z.object({
  // Lo que falta saber (va al modelo como «no lo afirmes») y aclaraciones del usuario.
  openQuestions: z.array(z.string()).optional(),
  notes: z.array(z.string()).optional(),
  id: z.string().min(1),
  name: z.string().min(1),
  type: z.string(),
  description: z.string(),
  domain: z.array(z.string()),
  platforms: z.array(z.string()),
  features: z.array(z.string()),
  technologies: z.array(z.string()),
  scale: z.string().nullable(),
  status: z.string(),
  evidenceLevel: evidenceLevelSchema,
  sourceCount: z.number().int().nonnegative().optional(),
  userValidated: z.boolean(),
  evidence: z.array(z.string()).optional(),
  sourceRefs: z.array(z.string()),
  isEmployment: z.boolean(),
  /** Tu parte en el proyecto. Vacío = sin definir. */
  contribution: z.enum(["", "full", "frontend", "backend", "lead"]).optional(),
  /** Empleo al que pertenece (id de experience). Vacío = proyecto propio. */
  experienceId: z.string().nullable().optional(),
  /** employment = hecho dentro de un empleo; freelance = para un cliente sin relación laboral. */
  engagement: z.enum(["", "employment", "freelance", "personal"]).optional(),
  cvLine: z.string().optional(),
  relevantForRoles: z.array(z.string()).optional(),
  relevantWhenVacancyNeeds: z.array(z.string()).optional(),
});

const metricSchema = z.object({
  id: z.string().min(1),
  value: z.number().nullable(),
  unit: z.string().min(1),
  type: z.string().min(1),
  description: z.string(),
  company: z.string(),
  project: z.string(),
  status: z.string(),
  confidence: z.string(),
  evidenceLevel: evidenceLevelSchema,
  sourceCount: z.number().int().nonnegative().optional(),
  userValidated: z.boolean(),
  safeForCV: z.boolean(),
  requiresUserValidation: z.boolean(),
  experienceId: z.string().nullable().optional(),
  projectId: z.string().nullable().optional(),
  sourceRefs: z.array(z.string()).optional(),
});

const conflictSchema = z.object({
  id: z.string().min(1),
  field: z.string().min(1),
  values: z.array(z.string()).min(1),
  preferredValue: z.string().nullable(),
  resolution: z.string().min(1),
  userValidated: z.boolean(),
  impact: conflictImpactSchema,
  evidenceLevel: evidenceLevelSchema,
});

export const masterProfileSchema = z
  .object({
    schemaVersion: z.string().min(1),
    profile: z.object({
      fullName: z.string().min(1),
      professionalTitles: z.array(z.string()),
      contact: z.object({
        email: contactFieldSchema,
        phone: contactFieldSchema,
        linkedin: contactFieldSchema,
        location: contactFieldSchema,
      }),
      summary: z.string(),
    }),
    skills: masterSkillsSchema,
    // Formato viejo: las mismas skills repetidas. Ya no se guarda; los alias viven en skillAliases.
    skillCatalog: z.array(skillSchema).optional(),
    experience: z.array(experienceSchema),
    projects: z.array(projectSchema),
    // Textos del perfil ya escritos en otro idioma: { en: { "texto en español": "text in English" } }.
    // Los usa el backend (fact_i18n) para no traducir en el momento. Clave: el texto en español exacto.
    translations: z.record(z.string(), z.record(z.string(), z.string())).optional(),
    education: z.array(
      z.object({
        id: z.string(),
        degree: z.string(),
        degreeEn: z.string().optional(),
        institution: z.string(),
        startDate: optionalDate,
        endDate: optionalDate,
        graduationYear: z.number().int().nullable(),
        status: z.string(),
        evidenceLevel: evidenceLevelSchema,
        sourceCount: z.number().optional(),
        userValidated: z.boolean(),
        sourceRefs: z.array(z.string()),
        evidence: z.array(z.string()).optional(),
        openQuestions: z.array(z.string()).optional(),
        notes: z.array(z.string()).optional(),
        showInCv: z.boolean().optional(),
        showInCvNote: z.string().optional(),
      }),
    ),
    certifications: z.array(
      z.object({
        id: z.string(),
        name: z.string(),
        issuer: z.string(),
        year: z.number().int().nullable(),
        issuedOn: z.string().optional(),
        expires: z.string().nullable().optional(),
        credentialId: z.string().optional(),
        url: z.string().optional(),
        status: z.string(),
        evidenceLevel: evidenceLevelSchema,
        sourceCount: z.number().optional(),
        userValidated: z.boolean(),
        sourceRefs: z.array(z.string()),
      }),
    ),
    languages: z.array(
      z.object({
        id: z.string(),
        language: z.string(),
        level: z.string().nullable(),
        status: z.string(),
        evidenceLevel: evidenceLevelSchema,
        sourceCount: z.number().optional(),
        userValidated: z.boolean(),
        conflicts: z.array(z.string()),
        sourceValues: z.array(z.string()).optional(),
        originalValues: z.record(z.string(), z.unknown()).optional(),
        sourceRefs: z.array(z.string()),
      }),
    ),
    // Ya no se guarda: el backend las calcula de experience. Se acepta en perfiles viejos.
    metrics: z.array(metricSchema).optional(),
    // Skill → otras formas de escribirla («Node.js»: ["NodeJS", "Node JS"]). Las usa el
    // generador para reconocerla en la vacante y escribirla como la escribe la vacante.
    skillAliases: z.record(
      z.string(),
      z.union([
        z.array(z.string()),
        // Formato viejo.
        z.object({
          id: z.string(),
          canonical: z.string(),
          aliases: z.array(z.string()),
        }),
      ]),
    ).optional(),
    positioningProfiles: z.record(
      z.string(),
      z.object({
        id: z.string(),
        preferredTitle: z.string(),
        prioritySkills: z.array(z.string()),
        priorityExperience: z.array(z.string()),
        priorityExperienceLabels: z.array(z.string()).optional(),
        priorityProjects: z.array(z.string()),
        priorityProjectLabels: z.array(z.string()).optional(),
        secondarySkills: z.array(z.string()),
        sellingPoints: z.array(z.string()),
        avoidUnlessRelevant: z.array(z.string()),
        summaryFocus: z.array(z.string()),
        keywordStrategy: z.array(z.string()),
      }),
    ),
    conflicts: z.array(conflictSchema),
    // Ya no se guarda: se calcula de experience. Se acepta en perfiles viejos.
    careerTimeline: z.array(
      z.object({
        id: z.string(),
        experienceId: z.string(),
        company: z.string(),
        role: z.string(),
        roles: z.array(z.string()),
        startDate: z.union([isoYearOrMonth, z.null()]),
        endDate: z.union([isoYearOrMonth, z.null()]),
        dateStatus: z.string(),
        sourceValues: z.record(z.string(), z.unknown()).optional(),
        userValidated: z.boolean(),
        kind: z.string(),
        current: z.boolean().optional(),
      }),
    ).optional(),
    yearsOfExperience: z.object({
      value: z.number().nullable(),
      source: z.string().nullable(),
      status: z.string(),
      evidenceLevel: evidenceLevelSchema.optional(),
      sourceValues: z.array(z.string()).optional(),
      userValidated: z.boolean().optional(),
      note: z.string().optional(),
    }),
    userValidation: z.object({
      pending: z.array(z.string()),
      // Formato viejo: el historial vive en profile_history.json.
      resolved: z.array(
        z.object({
          field: z.string(),
          previousValues: z.array(z.string()),
          resolvedValue: z.string(),
          resolvedAt: z.string(),
          source: z.literal("user"),
        }),
      ).optional(),
      lastUpdated: z.string().nullable().optional(),
    }),
    cvGenerationRules: z.object({
      neverInvent: z.boolean(),
      neverResolveConflictsAutomatically: z.boolean(),
      neverUseInferredAsFact: z.boolean(),
      preferUserValidated: z.boolean(),
      preferDocumentedEvidence: z.boolean(),
      adaptToJobDescription: z.boolean(),
      suppressIrrelevantSkills: z.boolean(),
      preserveCareerHistory: z.boolean(),
      omitContactFields: z.array(z.string()).optional(),
      omitContactFieldsNote: z.string().optional(),
      overlappingEmploymentNote: z.string().optional(),
    }),
    sources: z.array(
      z.object({
        id: z.string(),
        name: z.string(),
        type: z.string(),
        language: z.string(),
        scope: z.array(z.string()),
        status: z.string().optional(),
        note: z.string().optional(),
      }),
    ),
  })
  .superRefine((data, ctx) => {
    const collect = (items: Array<{ id: string }>, label: string) => {
      const seen = new Set<string>();
      for (const item of items) {
        if (seen.has(item.id)) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            message: `ID duplicado en ${label}: ${item.id}`,
          });
        }
        seen.add(item.id);
      }
    };

    collect(data.experience, "experience");
    collect(data.projects, "projects");
    collect(data.education, "education");
    collect(data.certifications, "certifications");
    collect(data.languages, "languages");
    collect(data.metrics ?? [], "metrics");
    collect(data.conflicts, "conflicts");
    collect(data.skillCatalog ?? [], "skillCatalog");
    collect(data.sources, "sources");
    collect(data.careerTimeline ?? [], "careerTimeline");

    for (const kind of MASTER_SKILL_KINDS) {
      const names = data.skills[kind] ?? [];
      const seen = new Set<string>();
      for (const name of names) {
        const key = name.trim().toLowerCase();
        if (!key) continue;
        if (seen.has(key)) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            message: `Skill duplicada en ${kind}: ${name}`,
          });
        }
        seen.add(key);
      }
    }
  });

export type MasterProfileValidation =
  | { ok: true; data: MasterProfile }
  | { ok: false; errors: string[] };

export function validateMasterProfile(input: unknown): MasterProfileValidation {
  const parsed = masterProfileSchema.safeParse(input);
  if (parsed.success) return { ok: true, data: parsed.data as MasterProfile };
  return {
    ok: false,
    errors: parsed.error.issues.map((i) => {
      const path = i.path.length ? i.path.join(".") : "(root)";
      return `${path}: ${i.message}`;
    }),
  };
}
