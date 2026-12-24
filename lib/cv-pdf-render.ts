// Render del CV a PDF con Puppeteer (lo usan «Descargar PDF» y la postulación asistida).
import { cvTemplateToBodyHtml } from "@/lib/cv-template-html";
import { cvLocale } from "@/lib/cv-copy";
import { clearSandboxPuppeteerCache, resolveChromeExecutable } from "@/lib/launch-chrome";
import {
  emptyStack,
  emptyTechSkills,
  pickCvData,
  type CVStack,
  type CvProfile,
  type TechSkills,
} from "@/lib/cv-types";

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

function normalizeStack(raw: unknown): CVStack {
  const d = emptyStack();
  if (!isRecord(raw)) return d;
  for (const k of Object.keys(d) as (keyof CVStack)[]) {
    const v = raw[k as string];
    if (typeof v === "string") d[k] = v;
  }
  return d;
}

function normalizeTechSkills(raw: unknown): TechSkills {
  const d = emptyTechSkills();
  if (!isRecord(raw)) return d;
  for (const k of Object.keys(d) as (keyof TechSkills)[]) {
    const v = raw[k as string];
    if (Array.isArray(v)) {
      d[k] = v.filter((s): s is string => typeof s === "string");
    }
  }
  return d;
}

export function normalizeCvProfile(raw: unknown): CvProfile | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.name !== "string" || typeof raw.email !== "string") return null;
  if (typeof raw.id !== "string") return null;

  const experience = Array.isArray(raw.experience)
    ? raw.experience
        .filter(isRecord)
        .map((e) => ({
          company: typeof e.company === "string" ? e.company : "",
          role: typeof e.role === "string" ? e.role : "",
          period: typeof e.period === "string" ? e.period : "",
          context: typeof e.context === "string" ? e.context : "",
          bullets: Array.isArray(e.bullets)
            ? e.bullets.filter((b): b is string => typeof b === "string")
            : [],
        }))
    : [];

  const projects = Array.isArray(raw.projects)
    ? raw.projects
        .filter(isRecord)
        .map((p) => ({
          name: typeof p.name === "string" ? p.name : "",
          line: typeof p.line === "string" ? p.line : "",
          stack: typeof p.stack === "string" ? p.stack : "",
        }))
        .filter((p) => p.name && p.line)
    : [];

  const certifications = Array.isArray(raw.certifications)
    ? raw.certifications.filter((c): c is string => typeof c === "string")
    : [];

  const keywords = Array.isArray(raw.keywords)
    ? raw.keywords.filter((k): k is string => typeof k === "string")
    : [];

  const profile: CvProfile = {
    id: raw.id,
    label: typeof raw.label === "string" ? raw.label : "",
    keywords,
    name: raw.name,
    title: typeof raw.title === "string" ? raw.title : "",
    email: raw.email,
    phone: typeof raw.phone === "string" ? raw.phone : "",
    linkedin: typeof raw.linkedin === "string" ? raw.linkedin : "",
    location: typeof raw.location === "string" ? raw.location : "",
    summary: typeof raw.summary === "string" ? raw.summary : "",
    experience,
    projects,
    stack: normalizeStack(raw.stack),
    tech_skills: normalizeTechSkills(raw.tech_skills),
    education: typeof raw.education === "string" ? raw.education : "",
    certifications,
    languages: Array.isArray(raw.languages)
      ? raw.languages.filter((item): item is string => typeof item === "string")
      : [],
    locale: raw.locale === "en" || raw.locale === "es" ? raw.locale : undefined,
  };
  return profile;
}

function buildHtml(markup: string, locale: "en" | "es" = "es"): string {
  return `<!DOCTYPE html>
<html lang="${locale}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; background: #fff; }
    @page { size: letter; margin: 0.7in; }
    .cv-sheet { padding: 0 !important; max-width: none !important; }
    .cv-h2 { break-after: avoid; page-break-after: avoid; }
    .cv-h2 + * { break-before: avoid; page-break-before: avoid; }
    .cv-job, li { break-inside: avoid; page-break-inside: avoid; }
    .cv-sheet ul, .cv-sheet .cv-list { list-style: disc outside; padding-left: 18px; }
    .cv-sheet li { display: list-item; list-style: disc outside; }
  </style>
</head>
<body>${markup}</body>
</html>`;
}


export async function renderCvPdf(profile: CvProfile): Promise<Buffer> {
  const data = pickCvData(profile);
  const markup = cvTemplateToBodyHtml(data);
  return htmlToPdf(buildHtml(markup, cvLocale(data)));
}

/** La vista previa del perfil maestro (pestaña Skills) tal cual se ve, con los estilos de la página. */
export function buildMarkupHtml(markup: string, css: string, locale: "en" | "es" = "es"): string {
  return `<!DOCTYPE html>
<html lang="${locale}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>${css}</style>
  <style>
    html, body { margin: 0; padding: 0; background: #fff; }
    @page { size: letter; margin: 0.6in; }
    [data-pdf-root] { max-width: none !important; margin: 0 !important; padding: 0 !important; box-shadow: none !important; --tw-ring-shadow: 0 0 #0000 !important; --tw-shadow: 0 0 #0000 !important; }
    h1, h2, h3 { break-after: avoid; page-break-after: avoid; }
    h2 + *, h3 + * { break-before: avoid; page-break-before: avoid; }
    li, p { break-inside: avoid; page-break-inside: avoid; }
  </style>
</head>
<body>${markup}</body>
</html>`;
}

export async function htmlToPdf(html: string): Promise<Buffer> {
  clearSandboxPuppeteerCache();
  const executablePath = resolveChromeExecutable();
  const puppeteer = await import("puppeteer");
  const browser = await puppeteer.default.launch({
    headless: true,
    ...(executablePath ? { executablePath } : { channel: "chrome" as const }),
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage();
    await page.setContent(html, { waitUntil: "networkidle0", timeout: 30_000 });
    const pdf = await page.pdf({
      format: "Letter",
      printBackground: true,
      preferCSSPageSize: true,
      margin: { top: "0.7in", right: "0.7in", bottom: "0.7in", left: "0.7in" },
    });
    return Buffer.from(pdf);
  } finally {
    await browser.close();
  }
}
