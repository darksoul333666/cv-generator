// Habla con la extensión de Chrome a través de window.postMessage (app_bridge.js la escucha en
// localhost:3000). Si la extensión no está instalada o es vieja, las funciones responden null.

type BridgeReply = { type: string; ok?: boolean; message?: string; version?: string; [k: string]: unknown };

function ask(type: string, timeoutMs = 1500): Promise<BridgeReply | null> {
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
    window.postMessage({ source: "cvgen-app", id, type }, window.location.origin);
  });
}

/** Versión de la extensión, o null si no está (o no tiene el puente, < 0.9.0). */
export async function extensionVersion(): Promise<string | null> {
  const r = await ask("CVGEN_PING", 800);
  return r?.version ?? null;
}

/** Corre ya tus búsquedas guardadas de LinkedIn/Indeed/OCC en una pestaña de fondo. */
export async function runSavedSearchesNow(): Promise<{ ok: boolean; message: string; searches?: number } | null> {
  const r = await ask("CVGEN_RUN_SAVED", 15000);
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
  };
}

/** Detiene la búsqueda en segundo plano (cierra su pestaña y guarda lo que llevaba). */
export async function stopSavedSweep(): Promise<boolean> {
  const r = await ask("CVGEN_BG_SWEEP_STOP", 5000);
  return Boolean(r);
}
