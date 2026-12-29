// Habla con la extensión de Chrome a través de window.postMessage (app_bridge.js la escucha en
// localhost:3000). Si la extensión no está instalada o es vieja, las funciones responden null.

type BridgeReply = { type: string; ok?: boolean; message?: string; version?: string; [k: string]: unknown };

function ask(type: string, timeoutMs = 1500, extra: Record<string, string> = {}): Promise<BridgeReply | null> {
  if (typeof window === "undefined") return Promise.resolve(null);
  const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return new Promise((resolve) => {
    const done = (value: BridgeReply | null) => {
      window.removeEventListener("message", onMessage);
      clearTimeout(timer);
      resolve(value);
    };
    const onMessage = (event: MessageEvent) => {
      const d = event.data;
      if (event.source === window && d && d.source === "cvgen-ext" && d.id === id) done(d as BridgeReply);
    };
    const timer = window.setTimeout(() => done(null), timeoutMs);
    window.addEventListener("message", onMessage);
    window.postMessage({ source: "cvgen-app", id, type, ...extra }, window.location.origin);
  });
}

/** Versión de la extensión, o null si no está (o no tiene el puente, < 0.9.0). */
export async function extensionVersion(): Promise<string | null> {
  const r = await ask("CVGEN_PING", 800);
  return r?.version ?? null;
}

/** Corre ya tus búsquedas guardadas de LinkedIn/Indeed/OCC en una pestaña de fondo (o solo una, con su id). */
export async function runSavedSearchesNow(group?: string): Promise<{ ok: boolean; message: string; searches?: number } | null> {
  const r = await ask("CVGEN_RUN_SAVED", 15000, group ? { group } : {});
  if (!r) return null;
  return { ok: Boolean(r.ok), message: String(r.message ?? ""), searches: typeof r.searches === "number" ? r.searches : undefined };
}

export type SweepStatus = {
  active: boolean;
  seen: number;
  sent: number;
  blocked: string;
  term: string;
  n: number;
  total: number;
  /** Avance detallado (extensión 0.9.4+). */
  progress: SweepProgress | null;
};

export type SweepGroupProgress = {
  id: string;
  label: string;
  site: string;
  total: number;
  done: number;
  running: boolean;
  pct: number;
};

export type SweepLane = {
  site: string;
  finished: boolean;
  /** Términos que quedaron sin revisar porque el sitio llegó a su tope de tiempo. */
  timedOut?: number;
  blocked: string;
  left: number;
  label: string;
  page: number;
  pages: number;
  job: number;
  jobs: number | null;
};

export type SweepProgress = {
  pct: number;
  doneTerms: number;
  totalTerms: number;
  groups: SweepGroupProgress[];
  current: { label: string; group: string; page: number; pages: number; job: number; jobs: number | null } | null;
  /** Un carril por sitio, en paralelo (extensión 0.9.5+). */
  lanes?: SweepLane[];
  elapsedMs: number;
};

export async function savedSweepStatus(): Promise<SweepStatus | null> {
  const r = await ask("CVGEN_BG_SWEEP_STATUS", 800);
  if (!r) return null;
  const stats = (r.stats ?? {}) as { seen?: number; sent?: number };
  const cur = (r.current ?? null) as { label?: string; n?: number; total?: number } | null;
  return {
    active: Boolean(r.active),
    seen: stats.seen ?? 0,
    sent: stats.sent ?? 0,
    blocked: String(r.blocked ?? ""),
    term: cur?.label ?? "",
    n: cur?.n ?? 0,
    total: cur?.total ?? 0,
    progress: (r.progress ?? null) as SweepProgress | null,
  };
}

/** Detiene la búsqueda en segundo plano (cierra su pestaña y guarda lo que llevaba). */
export async function stopSavedSweep(): Promise<boolean> {
  const r = await ask("CVGEN_BG_SWEEP_STOP", 5000);
  return Boolean(r);
}

/** Lleva a la pestaña de la búsqueda en segundo plano (p. ej. para resolver un captcha). */
export async function focusSweepTab(): Promise<boolean> {
  const r = await ask("CVGEN_FOCUS_SWEEP_TAB", 3000);
  return Boolean(r?.ok);
}

/** Si la pausa fue una falsa alarma: salta esa vacante y sigue. */
export async function skipSweepBlock(): Promise<boolean> {
  const r = await ask("CVGEN_BG_SWEEP_SKIP", 3000);
  return Boolean(r?.ok);
}

/** Un «ding» corto con WebAudio (el navegador lo permite porque ya interactuaste con la página). */
export function playAlertSound(): void {
  try {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new Ctx();
    [0, 0.25, 0.5].forEach((t) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + t);
      gain.gain.exponentialRampToValueAtTime(0.3, ctx.currentTime + t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + t + 0.2);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + t);
      osc.stop(ctx.currentTime + t + 0.22);
    });
  } catch {
    /* sin audio */
  }
}

/** Postulación asistida (Indeed): abre la vacante, adjunta el CV correcto y se detiene antes de enviar.
 *  null = la extensión no está o es anterior a 0.10.0. */
export async function applyWithAssistant(cvId: string, url: string): Promise<{ ok: boolean; message: string } | null> {
  const r = await ask("CVGEN_APPLY_START", 5000, { cvId, url });
  if (!r) return null;
  return { ok: Boolean(r.ok), message: String(r.message ?? "") };
}
