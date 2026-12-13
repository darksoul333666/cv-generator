"use client";

import { useCallback, useEffect, useState } from "react";
import {
  discoveryPageUrl,
  getDiscoveryStatus,
  listDiscoveryRuns,
  runDiscovery,
  retryDiscoveryErrors,
  listEmailLeads,
  listSavedSearches,
  deleteSavedSearch,
  getSweepKeywords,
  putSweepKeywords,
  type SavedSearch,
  setEmailLeadStatus,
  addKnownSkills,
  type SkillGap,
  type DiscoveryItem,
  type EmailLead,
  type DiscoverySummary,
} from "@/lib/api";
import {
  extensionVersion,
  focusSweepTab,
  playAlertSound,
  runSavedSearchesNow,
  savedSweepStatus,
  skipSweepBlock,
  stopSavedSweep,
  type SweepStatus,
} from "@/lib/extension-bridge";
import { ProgressBar, SweepProgressPanel } from "@/components/sweep-progress";

const DECISION: Record<string, { label: string; cls: string }> = {
  ADMITTED: { label: "Aprobada", cls: "bg-teal-100 text-teal-900" },
  REVIEW: { label: "Revisar", cls: "bg-amber-100 text-amber-900" },
  REJECTED_GATE: { label: "Rechazada (filtro)", cls: "bg-zinc-200 text-zinc-700" },
  REJECTED_SCORE: { label: "Rechazada (puntaje)", cls: "bg-zinc-200 text-zinc-700" },
  INSUFFICIENT: { label: "Texto insuficiente", cls: "bg-zinc-200 text-zinc-700" },
  ERROR: { label: "Error", cls: "bg-red-100 text-red-800" },
};

// Para búsquedas viejas que no guardaron el detalle.
const SOURCE_NAMES: Record<string, string> = {
  getonbrd: "Get on Board",
  remotive: "Remotive",
  remoteok: "RemoteOK",
  wwr: "We Work Remotely",
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  jobicy: "Jobicy",
  himalayas: "Himalayas",
  talenteca: "Talenteca",
};

const TRIGGER: Record<string, string> = {
  manual: "Botón",
  programada: "Programada",
  terminal: "Terminal",
  extension: "Extensión (segundo plano)",
};

const FUNNEL: { key: string; label: (days: number) => string }[] = [
  { key: "titulo_fuera_de_perfil", label: () => "Puesto fuera de tu perfil (Java, .NET, datos, ventas…)" },
  { key: "ubicacion_sin_mexico", label: () => "Ubicación que no incluye México (USA Only, Chile…)" },
  { key: "vieja", label: (d) => `Publicadas hace más de ${d} días (Himalayas y Talenteca: 30, sin las expiradas)` },
  { key: "empresa_bloqueada", label: () => "Empresas bloqueadas (BairesDev): se descartan sin abrir" },
  { key: "repetida", label: () => "Repetidas: mismo puesto y empresa con otro enlace (no se abrieron)" },
  { key: "ya_vista", label: () => "Ya vistas en búsquedas anteriores" },
  { key: "texto_corto", label: () => "Descripción demasiado corta" },
];

function when(iso?: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" });
}

function duration(a?: string, b?: string): string {
  if (!a || !b) return "";
  const s = Math.round((Date.parse(b) - Date.parse(a)) / 1000);
  if (!Number.isFinite(s) || s < 0) return "";
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

function totalFetched(run: DiscoverySummary): number {
  return Object.values(run.fetched || {}).reduce<number>((n, v) => n + (typeof v === "number" ? v : 0), 0);
}

function decisionLine(run: DiscoverySummary): string {
  const d = run.decisions || {};
  const rejected = (d.REJECTED_GATE || 0) + (d.REJECTED_SCORE || 0);
  const parts = [
    d.ADMITTED ? `${d.ADMITTED} aprobada${d.ADMITTED === 1 ? "" : "s"}` : "",
    d.REVIEW ? `${d.REVIEW} a revisar` : "",
    rejected ? `${rejected} rechazada${rejected === 1 ? "" : "s"}` : "",
    d.ERROR ? `${d.ERROR} con error` : "",
  ].filter(Boolean);
  const queued = (run.items || []).filter((i) => i.queue === "queued").length;
  if (queued) parts.push(`${queued} CV${queued === 1 ? "" : "s"} a la cola`);
  return parts.length ? parts.join(" · ") : "sin vacantes nuevas";
}

function SourceResult({ value }: { value: number | string }) {
  if (typeof value === "number") return <span>{value}</span>;
  const omitted = value.startsWith("omitida");
  return <span className={omitted ? "text-zinc-500" : "text-red-700"}>{value}</span>;
}

const CATEGORY_LABEL: Record<string, string> = {
  languages: "Lenguajes", frontend: "Frontend", backend: "Backend", mobile: "Móvil", databases: "Bases de datos",
  cloud: "Nube", devops: "DevOps", testing: "Pruebas", architecture: "Arquitectura", payments: "Pagos",
  security: "Seguridad", ai: "IA", softSkills: "Habilidades blandas",
};

const GAP_KIND: Record<SkillGap["kind"], { label: string; cls: string }> = {
  required: { label: "Te falta", cls: "border-red-200 bg-red-50 text-red-900" },
  partial: { label: "Parcial", cls: "border-amber-200 bg-amber-50 text-amber-900" },
  nice: { label: "Deseable", cls: "border-zinc-200 bg-white text-zinc-800" },
};

/** «Sí lo sé»: marca las tecnologías que sí dominas aunque tu CV no las diga; se agregan a tu perfil
 *  maestro y la vacante se vuelve a puntuar al momento (sin volver a llamar al LLM). */
function KnownSkills({ item, onUpdate }: { item: DiscoveryItem; onUpdate: (patch: Partial<DiscoveryItem>) => void }) {
  const gaps = item.gaps || [];
  const [picked, setPicked] = useState<Record<string, string>>({}); // nombre → categoría
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  if (!gaps.length && !msg) return null;

  const toggle = (g: SkillGap) =>
    setPicked((p) => {
      const next = { ...p };
      if (next[g.name]) delete next[g.name];
      else next[g.name] = g.category;
      return next;
    });
  const names = Object.keys(picked);

  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await addKnownSkills(item.evaluation_id, names.map((name) => ({ name, category: picked[name] })));
      const parts: string[] = [];
      if (r.added.length)
        parts.push(`Agregué a tu perfil: ${r.added.map((a) => `${a.name} (${CATEGORY_LABEL[a.category] || a.category})`).join(", ")}.`);
      if (r.already.length) parts.push(`Ya estaban: ${r.already.join(", ")}.`);
      if (r.evaluation) {
        const b = r.before?.fit_score;
        const a = r.evaluation.fit_score;
        if (typeof b === "number" && typeof a === "number")
          parts.push(`Esta vacante pasó de ${b.toFixed(1)} a ${a.toFixed(1)}${r.evaluation.decision !== r.before?.decision ? ` y ahora es «${(DECISION[r.evaluation.decision] || { label: r.evaluation.decision }).label}»` : ""}.`);
        const q = r.queued?.find((x) => x.status === "queued");
        onUpdate({
          decision: r.evaluation.decision,
          fit_score: r.evaluation.fit_score,
          why: r.evaluation.why,
          gaps: r.evaluation.gaps,
          evaluation_id: r.evaluation.evaluation_id,
          rescored: true,
          original_fit_score: item.original_fit_score ?? r.before?.fit_score ?? null,
          original_decision: item.original_decision ?? r.before?.decision,
          ...(q ? { queue: "queued" as const } : {}),
        });
        if (q) parts.push("Ya la mandé a la cola de CVs.");
      }
      setPicked({});
      setMsg({ ok: true, text: parts.join(" ") });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 rounded-md border border-dashed border-teal-300 bg-teal-50/40 px-2.5 py-2">
      {gaps.length ? (
        <>
          <p className="font-semibold text-teal-900">¿Sí las sabes? Agrégalas a tu perfil</p>
          <p className="mt-0.5 text-[11px] text-zinc-600">
            Marca solo lo que de verdad dominas: se guarda en tu perfil maestro, sirve para todas las vacantes y
            vuelvo a puntuar esta al momento.
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {gaps.map((g) => {
              const on = !!picked[g.name];
              const k = GAP_KIND[g.kind];
              return (
                <button
                  key={g.name}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(g)}
                  title={g.via && g.kind === "partial" ? `Hoy cuenta a medias por: ${g.via}` : undefined}
                  className={`rounded-full border px-2.5 py-1 text-[11px] transition ${
                    on ? "border-teal-700 bg-teal-700 text-white" : k.cls + " hover:border-teal-500"
                  }`}
                >
                  {on ? "✓ " : "+ "}
                  {g.name}
                  <span className={`ml-1 ${on ? "text-teal-100" : "text-zinc-500"}`}>· {k.label}</span>
                </button>
              );
            })}
          </div>
          {names.length ? (
            <div className="mt-2 space-y-1.5">
              {names.map((n) => (
                <label key={n} className="flex items-center gap-2 text-[11px] text-zinc-700">
                  <span className="min-w-0 flex-1 truncate font-medium">{n}</span>
                  <span className="text-zinc-500">en</span>
                  <select
                    value={picked[n]}
                    onChange={(e) => setPicked((p) => ({ ...p, [n]: e.target.value }))}
                    className="rounded border border-zinc-300 bg-white px-1.5 py-0.5 text-[11px]"
                  >
                    {Object.entries(CATEGORY_LABEL).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              <button
                type="button"
                disabled={busy}
                onClick={() => void save()}
                className="rounded-md bg-teal-700 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
              >
                {busy ? "Guardando…" : `Agregar ${names.length} a mi perfil y re-evaluar`}
              </button>
            </div>
          ) : null}
        </>
      ) : null}
      {msg ? (
        <p className={`mt-2 text-[11px] ${msg.ok ? "text-teal-900" : "text-red-700"}`} role="status">
          {msg.text}
        </p>
      ) : null}
    </div>
  );
}

function ItemRow({ item: initial }: { item: DiscoveryItem }) {
  const [item, setItem] = useState(initial);
  useEffect(() => setItem(initial), [initial]);
  const d = DECISION[item.decision] || { label: item.decision, cls: "bg-zinc-200 text-zinc-700" };
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 border-b border-zinc-100 py-2 last:border-0">
      <div className="min-w-0 flex-1">
        <a href={item.url} target="_blank" rel="noreferrer" className="font-medium text-zinc-900 underline-offset-2 hover:underline">
          {item.title}
        </a>
        <p className="text-xs text-zinc-600">
          {[item.company, item.location, item.source].filter(Boolean).join(" · ")}
          {item.queue === "queued" ? (
            <a href="/historial" className="ml-2 rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] font-semibold text-white">
              CV en cola
            </a>
          ) : item.queue === "pending" ? (
            <span
              title="El backend no respondía; se vuelve a intentar en la siguiente búsqueda."
              className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900"
            >
              Pendiente de encolar
            </span>
          ) : null}
          {item.rescued ? (
            <span className="ml-2 rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold text-teal-800">
              Rescatada por LLM
            </span>
          ) : null}
        </p>
      </div>
      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${d.cls}`}>
        {d.label}
        {typeof item.fit_score === "number" ? ` · ${item.fit_score.toFixed(1)}` : ""}
      </span>
      {item.why ? (
        <details className="w-full text-xs text-zinc-700">
          <summary className="cursor-pointer select-none text-zinc-500 hover:text-zinc-800">
            ¿Por qué {item.decision === "ADMITTED" ? "se aprobó" : item.decision === "REVIEW" ? "quedó a revisar" : "se rechazó"}?
            {item.gaps?.length ? (
              <span className="ml-1.5 rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold text-teal-800">
                {item.gaps.length} que podrías agregar a tu perfil
              </span>
            ) : null}
          </summary>
          {item.retried ? (
            <p className="mt-1 text-[11px] text-zinc-500">Reintentada: la primera evaluación falló.</p>
          ) : item.rescored && typeof item.original_fit_score === "number" ? (
            <p className="mt-1 text-[11px] text-zinc-500">
              Re-evaluada con tu perfil actualizado (antes: {item.original_fit_score.toFixed(1)}).
            </p>
          ) : null}
          <p className="mt-1 rounded-md bg-zinc-50 px-2 py-1.5 leading-relaxed">{item.why}</p>
          <KnownSkills item={item} onUpdate={(patch) => setItem((it) => ({ ...it, ...patch }))} />
        </details>
      ) : null}
    </li>
  );
}

const LEAD_SOURCE: Record<string, string> = { linkedin: "LinkedIn", indeed: "Indeed", occ: "OCC" };

function SweepKeywords({ onCount }: { onCount: (n: number) => void }) {
  const [text, setText] = useState("");
  const [defaults, setDefaults] = useState<string[]>([]);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    void getSweepKeywords()
      .then((r) => {
        setText(r.keywords.join("\n"));
        setDefaults(r.default);
        onCount(r.keywords.length);
      })
      .catch(() => undefined);
  }, [onCount]);

  const save = useCallback(async (lines: string[]) => {
    try {
      const out = await putSweepKeywords(lines);
      setText(out.join("\n"));
      onCount(out.length);
      setSaved(`Guardados ${out.length} términos.`);
    } catch (e) {
      setSaved(e instanceof Error ? e.message : "No se pudo guardar");
    }
  }, [onCount]);

  return (
    <details className="mt-3 rounded-lg border border-zinc-200 p-3">
      <summary className="cursor-pointer text-sm font-medium">Términos de búsqueda (uno por línea)</summary>
      <p className="mt-1 text-xs text-zinc-500">
        Cada búsqueda guardada se corre una vez por término, conservando tus filtros (lugar, remoto, fecha).
        Las vacantes repetidas entre términos no se vuelven a abrir.
      </p>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={10}
        className="mt-2 w-full rounded-md border border-zinc-300 p-2 font-mono text-xs text-zinc-900"
        aria-label="Términos de búsqueda, uno por línea"
      />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => void save(text.split("\n"))}
          className="rounded-md bg-zinc-900 px-3 py-1 text-xs font-medium text-white hover:bg-zinc-800"
        >
          Guardar términos
        </button>
        <button
          type="button"
          onClick={() => void save(defaults)}
          className="rounded-md border border-zinc-300 px-3 py-1 text-xs text-zinc-800 hover:bg-zinc-100"
        >
          Restaurar los de fábrica
        </button>
        {saved ? <span className="text-xs text-zinc-600">{saved}</span> : null}
      </div>
    </details>
  );
}

function SavedSearches() {
  const [items, setItems] = useState<SavedSearch[] | null>(null);
  const [terms, setTerms] = useState(0);
  const [ext, setExt] = useState<string | null | undefined>(undefined);
  const [status, setStatus] = useState<string | null>(null);
  const [active, setActive] = useState(false);
  const [blocked, setBlocked] = useState("");
  const [sweep, setSweep] = useState<SweepStatus | null>(null);

  useEffect(() => {
    void extensionVersion().then(setExt);
  }, []);

  useEffect(() => {
    const t = window.setInterval(() => {
      void savedSweepStatus().then((s) => {
        if (!s) return;
        setSweep(s);
        setActive(s.active);
        setBlocked((prev) => {
          const now = s.active ? s.blocked : "";
          if (now && !prev) playAlertSound(); // suena una vez al pausarse
          return now;
        });
        if (s.active) {
          const where = s.term ? ` Búsqueda ${s.n} de ${s.total}: ${s.term}.` : "";
          setStatus(
            s.blocked
              ? `En pausa: ${s.blocked}. Ve a la pestaña de LinkedIn/Indeed/OCC que se abrió.`
              : `Revisando en una pestaña de fondo…${where} ${s.seen} vacantes abiertas · ${s.sent} nuevas a evaluar.`,
          );
        }
      });
    }, 3000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    if (!blocked) return;
    const original = document.title;
    let on = false;
    const t = window.setInterval(() => {
      on = !on;
      document.title = on ? "⚠ Resuelve el captcha" : original;
    }, 1000);
    return () => {
      window.clearInterval(t);
      document.title = original;
    };
  }, [blocked]);

  const runNow = useCallback(async (group?: string) => {
    setStatus("Iniciando…");
    const r = await runSavedSearchesNow(group);
    if (!r) setStatus("No encontré la extensión. Actualízala (0.9.0 o más) y recarga esta página.");
    else setStatus(r.ok ? `Corriendo ${r.searches ?? ""} búsquedas en una pestaña de fondo. Te avisa si hay captcha.` : r.message);
    if (r?.ok) setActive(true);
  }, []);

  const load = useCallback(
    () =>
      listSavedSearches()
        .then(setItems)
        .catch(() => setItems([])),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);
  if (items === null) return null;
  return (
    <section className="rounded-xl border border-zinc-200 bg-white p-4 text-zinc-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">
          Búsquedas guardadas en LinkedIn, Indeed y OCC{" "}
          <span className="text-sm font-normal text-zinc-500">· {items.length}</span>
        </h2>
        {active ? (
          <button
            type="button"
            onClick={() =>
              void stopSavedSweep().then(() => {
                setActive(false);
                setStatus("Detenida. Lo que alcanzó a revisar quedó guardado.");
              })
            }
            className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-800 hover:bg-red-50"
          >
            Detener
          </button>
        ) : null}
        <button
          type="button"
          onClick={() => void runNow()}
          disabled={!items.length || active || !ext}
          title={ext ? "Las corre ya en una pestaña de fondo" : "Necesitas la extensión 0.9.0 o más"}
          className="rounded-lg bg-blue-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-600 disabled:opacity-50"
        >
          {active ? "Corriendo…" : "Correr ahora"}
        </button>
      </div>
      {ext === null ? (
        <p className="mt-1 text-xs text-amber-800">
          No detecto la extensión (o es anterior a 0.9.0): actualízala en chrome://extensions y recarga esta página.
        </p>
      ) : null}
      {blocked ? (
        <div role="alert" className="mt-3 rounded-xl border-2 border-amber-500 bg-amber-50 p-4 text-amber-950">
          <p className="text-base font-semibold">⚠ La búsqueda te necesita: {blocked}</p>
          <p className="mt-1 text-sm">
            Abre la pestaña de la búsqueda y resuélvelo; en cuanto lo hagas sigue sola. Si no ves ningún captcha, fue
            una falsa alarma: dale «Saltar y continuar».
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void focusSweepTab()}
              className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-500"
            >
              Ir a la pestaña
            </button>
            <button
              type="button"
              onClick={() => void skipSweepBlock().then(() => setBlocked(""))}
              className="rounded-lg border border-amber-600 bg-white px-4 py-2 text-sm font-semibold text-amber-900 hover:bg-amber-100"
            >
              Saltar y continuar
            </button>
          </div>
        </div>
      ) : status && !(active && sweep?.active) ? (
        <p className="mt-2 rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-900">{status}</p>
      ) : null}
      {active && sweep?.active ? <SweepProgressPanel status={sweep} /> : null}
      <p className="mt-1 text-xs text-zinc-500">
        La extensión las corre sola en una pestaña de fondo de lunes a viernes a las 8:05, 10:05, 12:05, 15:05 y 17:05 (con Chrome
        abierto), una vez por cada término de tu lista. Solo te avisa si aparece un captcha. Para agregar una: abre
        la búsqueda en el sitio con tus filtros (México, remoto, últimas 24 h…) y pulsa «Guardar búsqueda» en el
        panel de la extensión.
      </p>
      <SweepKeywords onCount={setTerms} />
      {items.length === 0 ? (
        <p className="mt-3 text-sm text-zinc-500">Aún no hay búsquedas guardadas.</p>
      ) : (
        <ul className="mt-2">
          {items.map((it) => (
            <li key={it.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 py-2 last:border-0">
              <a href={it.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-sm font-medium hover:underline">
                {it.label}
              </a>
              <span className="text-xs text-zinc-500">
                {it.expand !== false ? `× ${terms} términos · ` : "solo esta · "}
                {it.pages} página{it.pages === 1 ? "" : "s"}
              </span>
              {(() => {
                const g = active ? sweep?.progress?.groups.find((x) => x.id === it.id) : undefined;
                if (!g) return null;
                return (
                  <span className="flex w-full items-center gap-2 text-[11px] text-zinc-600 sm:w-48">
                    <ProgressBar pct={g.pct} tone={g.done >= g.total ? "teal" : g.running ? "blue" : "zinc"} label={`Avance de ${it.label}`} />
                    <span className="shrink-0 tabular-nums">{g.done >= g.total ? "✓" : `${g.pct}%`}</span>
                  </span>
                );
              })()}
              <button
                type="button"
                onClick={() => void runNow(it.id)}
                disabled={!ext}
                title={active ? "Se agrega a la búsqueda que ya está corriendo" : "Corre solo esta búsqueda (con todos sus términos)"}
                className="rounded-md border border-blue-300 px-2 py-0.5 text-xs text-blue-800 hover:bg-blue-50 disabled:opacity-50"
              >
                Correr
              </button>
              <button
                type="button"
                onClick={() =>
                  void deleteSavedSearch(it.id)
                    .then(load)
                    .catch(() => undefined)
                }
                className="rounded-md border border-zinc-300 px-2 py-0.5 text-xs text-zinc-800 hover:bg-zinc-100"
              >
                Quitar
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function EmailLeads() {
  const [items, setItems] = useState<EmailLead[]>([]);
  const [configured, setConfigured] = useState(true);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(
    () =>
      listEmailLeads()
        .then((r) => {
          setItems(r.items);
          setConfigured(r.configured);
        })
        .catch(() => undefined)
        .finally(() => setLoaded(true)),
    [],
  );

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 15000); // la extensión las marca al generar/descartar
    return () => window.clearInterval(t);
  }, [load]);

  const mark = useCallback(async (url: string, status: EmailLead["status"]) => {
    setItems((prev) => prev.filter((x) => x.url !== url));
    try {
      await setEmailLeadStatus(url, status);
    } catch {
      void load();
    }
  }, [load]);

  if (!loaded) return null;
  if (!configured) {
    return (
      <section className="rounded-xl border border-dashed border-zinc-300 bg-white p-4 text-sm text-zinc-600">
        <h2 className="font-semibold text-zinc-900">Alertas de LinkedIn, Indeed y OCC</h2>
        <p className="mt-1">
          Sin configurar: agrega EMAIL_ALERTS_USER y EMAIL_ALERTS_APP_PASSWORD en backend/.env para leer tus
          correos de alertas (solo lectura).
        </p>
      </section>
    );
  }
  return (
    <section className="rounded-xl border border-zinc-200 bg-white p-4 text-zinc-900">
      <h2 className="font-semibold">
        Alertas de LinkedIn, Indeed y OCC{" "}
        <span className="text-sm font-normal text-zinc-500">· {items.length} pendiente{items.length === 1 ? "" : "s"}</span>
      </h2>
      <p className="mt-1 text-xs text-zinc-500">
        Vienen de tus correos de alertas y no traen la descripción completa. Ábrelas y usa la extensión
        («Generar CV» o «No me interesa»): se quitan solas de aquí.
      </p>
      {items.length === 0 ? (
        <p className="mt-3 text-sm text-zinc-500">No hay pendientes.</p>
      ) : (
        <ul className="mt-2 max-h-[420px] overflow-auto">
          {items.map((lead) => (
            <li key={lead.url} className="flex flex-wrap items-start justify-between gap-2 border-b border-zinc-100 py-2 last:border-0">
              <div className="min-w-0 flex-1">
                <a href={lead.url} target="_blank" rel="noreferrer" className="font-medium hover:underline">
                  {lead.title}
                </a>
                <p className="text-xs text-zinc-600">
                  {[lead.company, lead.location, LEAD_SOURCE[lead.source]].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="flex shrink-0 gap-1">
                <button
                  type="button"
                  onClick={() => void mark(lead.url, "done")}
                  className="rounded-md border border-zinc-300 px-2 py-0.5 text-xs text-zinc-800 hover:bg-zinc-100"
                >
                  Ya la vi
                </button>
                <button
                  type="button"
                  onClick={() => void mark(lead.url, "discarded")}
                  className="rounded-md border border-zinc-300 px-2 py-0.5 text-xs text-zinc-800 hover:bg-zinc-100"
                >
                  No me interesa
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RetryErrors({ run, onDone }: { run: DiscoverySummary; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const failed = (run.items || []).filter((it) => it.decision === "ERROR").length;
  if (!failed && !msg) return null;
  const retry = async () => {
    if (!run.started) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await retryDiscoveryErrors(run.started);
      const parts = Object.entries(r.decisions)
        .filter(([d]) => d !== "ERROR")
        .map(([d, n]) => `${n} ${(DECISION[d] || { label: d }).label.toLowerCase()}`);
      let text = r.retried ? `Reintenté ${r.retried}.` : "No quedaba nada que reintentar.";
      if (parts.length) text += ` Resultado: ${parts.join(", ")}.`;
      if (r.queued) text += ` ${r.queued} pasaron a la cola de CVs.`;
      if (r.still_failing) text += ` ${r.still_failing} siguen fallando: revisa la API key del LLM o tus créditos.`;
      setMsg({ ok: !r.still_failing, text });
      onDone();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      {failed ? (
        <button
          type="button"
          onClick={() => void retry()}
          disabled={busy}
          className="rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-800 hover:bg-red-100 disabled:opacity-60"
        >
          {busy
            ? `Reevaluando ${failed}… (~${Math.max(1, Math.ceil(failed / 4))} min)`
            : `Reintentar ${failed} con error`}
        </button>
      ) : null}
      {msg ? (
        <span className={`text-xs ${msg.ok ? "text-teal-800" : "text-red-800"}`} role="status">
          {msg.text}
        </span>
      ) : null}
    </div>
  );
}

function RunCard({ run, open, onChanged }: { run: DiscoverySummary; open: boolean; onChanged: () => void }) {
  const fetched = totalFetched(run);
  const days = run.max_age_days ?? 14;
  const detailed = Boolean(run.searched);
  return (
    <details open={open} className="group rounded-xl border border-zinc-200 bg-white p-4 text-zinc-900">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-semibold text-zinc-900">{when(run.started)}</span>
        {run.trigger ? (
          <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-700">
            {TRIGGER[run.trigger] || run.trigger}
          </span>
        ) : null}
        <span className="text-sm text-zinc-600">
          {fetched} revisadas → {run.evaluated} nueva{run.evaluated === 1 ? "" : "s"} · {decisionLine(run)}
        </span>
        <span className="ml-auto text-xs text-zinc-500 group-open:hidden">Ver detalle</span>
      </summary>

      <div className="mt-4 space-y-5 text-sm">
        {!detailed ? (
          <p className="text-xs text-zinc-500">
            Búsqueda anterior a este cambio: solo se guardaron los totales por sitio.
          </p>
        ) : null}

        <section>
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-500">Sitios y búsquedas</h3>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-sm">
              <thead className="text-xs text-zinc-500">
                <tr>
                  <th className="py-1 pr-3 font-medium">Sitio</th>
                  <th className="py-1 pr-3 font-medium">Qué se buscó</th>
                  <th className="py-1 pr-3 text-right font-medium">Traídas</th>
                  <th className="py-1 text-right font-medium">A evaluar</th>
                </tr>
              </thead>
              <tbody>
                {(run.searched ||
                  Object.entries(run.fetched || {}).map(([source, result]) => ({
                    source, name: SOURCE_NAMES[source] || source, keys: [] as string[], result, to_evaluate: NaN, site: undefined, kind: undefined,
                  }))
                ).map((s, si) => (
                  <tr key={`${s.source}-${si}-${s.site ?? ""}`} className="border-t border-zinc-100 align-top">
                    <td className="py-2 pr-3">
                      {s.site ? (
                        <a href={s.site} target="_blank" rel="noreferrer" className="font-medium text-zinc-900 hover:underline">
                          {s.name}
                        </a>
                      ) : (
                        <span className="font-medium text-zinc-900">{s.name}</span>
                      )}
                      {s.kind ? <p className="text-[11px] text-zinc-500">{s.kind}</p> : null}
                    </td>
                    <td className="py-2 pr-3">
                      {s.keys.length ? (
                        <div className="flex flex-wrap gap-1">
                          {s.keys.map((k) => (
                            <span key={k} className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] text-zinc-800">
                              {k}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="text-xs text-zinc-400">{detailed ? "sin configurar" : "—"}</span>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      <SourceResult value={s.result} />
                      {"new_leads" in s && typeof s.new_leads === "number" ? (
                        <p className="text-[11px] text-zinc-500">{s.new_leads} nuevas pendientes</p>
                      ) : null}
                    </td>
                    <td className="py-2 text-right tabular-nums">{Number.isNaN(s.to_evaluate) ? "—" : s.to_evaluate}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {run.filter ? (
          <section>
            <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-500">
              Filtros antes del evaluador
            </h3>
            <ul className="space-y-1">
              <li className="flex justify-between gap-3">
                <span>Vacantes traídas de todos los sitios</span>
                <span className="tabular-nums font-medium">{fetched}</span>
              </li>
              {FUNNEL.map((f) => (
                <li key={f.key} className="flex justify-between gap-3 text-zinc-600">
                  <span>− {f.label(days)}</span>
                  <span className="tabular-nums">{run.filter?.[f.key] ?? 0}</span>
                </li>
              ))}
              {run.filter.rescatadas_por_llm !== undefined ? (
                <li className="flex justify-between gap-3 text-teal-800">
                  <span>+ Rescatadas por el LLM (títulos descartados que sí podrían ser tu stack)</span>
                  <span className="tabular-nums">{run.filter.rescatadas_por_llm}</span>
                </li>
              ) : null}
              <li className="flex justify-between gap-3 border-t border-zinc-100 pt-1 font-medium">
                <span>= Nuevas que pasaron al evaluador</span>
                <span className="tabular-nums">{run.filter.nuevas ?? run.evaluated}</span>
              </li>
              {run.pending_for_next_run ? (
                <li className="text-xs text-zinc-500">
                  {run.pending_for_next_run} quedaron para la siguiente búsqueda (límite por corrida).
                </li>
              ) : null}
            </ul>
          </section>
        ) : null}

        <section>
          <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-zinc-500">
            Vacantes evaluadas ({run.evaluated})
          </h3>
          <RetryErrors run={run} onDone={onChanged} />
          {run.items?.length ? (
            <ul>
              {[...run.items]
                .sort((a, b) => (b.fit_score ?? -1) - (a.fit_score ?? -1))
                .map((item, ii) => (
                  <ItemRow key={`${item.url}-${ii}`} item={item} />
                ))}
            </ul>
          ) : (
            <p className="text-xs text-zinc-500">
              {run.evaluated ? "Esta búsqueda no guardó la lista de vacantes." : "No hubo vacantes nuevas."}
            </p>
          )}
        </section>
        {run.finished ? (
          <p className="text-[11px] text-zinc-400">Duró {duration(run.started, run.finished)}</p>
        ) : null}
      </div>
    </details>
  );
}

const PAGE_SIZE = 10;

export function DiscoveryRuns() {
  const [runs, setRuns] = useState<DiscoverySummary[]>([]);
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(
    () =>
      listDiscoveryRuns(PAGE_SIZE, page * PAGE_SIZE)
        .then((res) => {
          setRuns(res.runs);
          setTotal(res.total);
          setRunning(res.running);
          setError(null);
        })
        .catch((e) => setError(e instanceof Error ? e.message : "No se pudieron cargar las búsquedas"))
        .finally(() => setLoading(false)),
    [page],
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      void getDiscoveryStatus()
        .then((s) => {
          if (!s.running) {
            if (s.error) setError(s.error);
            void refresh();
          }
        })
        .catch(() => undefined);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [running, refresh]);

  const onSearch = useCallback(async () => {
    setError(null);
    try {
      const res = await runDiscovery();
      if (res.running) setRunning(true);
      else if (res.error) setError(res.error);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo lanzar la búsqueda");
    }
  }, []);

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-10">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">Búsquedas</h1>
          <p className="max-w-2xl text-sm leading-relaxed text-zinc-600">
            Tus búsquedas guardadas corren solas de lunes a viernes (8, 10, 12, 15 y 17 h) en la extensión; las de APIs (Talenteca,
            Jobicy, Get on Board…) solo con «Buscar en APIs». Cada botón lanza solo lo suyo. Cada búsqueda: qué sitios consultó, con qué términos,
            cuántas vacantes descartó antes del evaluador y cómo evaluó las nuevas. Las aprobadas pasan solas a
            la cola de CVs (las ves en Historial); las de «Revisar» las decides tú. Nunca aplica por ti.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a
            href={discoveryPageUrl()}
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-900 hover:bg-zinc-100"
          >
            Etiquetar encontradas
          </a>
          <button
            type="button"
            onClick={() => void onSearch()}
            disabled={running}
            className="rounded-lg bg-teal-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-teal-600 disabled:opacity-60"
          >
            {running ? "Buscando en APIs…" : "Buscar en APIs"}
          </button>
        </div>
      </header>

      {running ? (
        <p className="rounded-md bg-teal-50 px-3 py-2 text-sm text-teal-900" role="status">
          Buscando vacantes… tarda 1–3 minutos. La lista se actualiza sola al terminar.
        </p>
      ) : null}
      {error ? (
        <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          {error}
        </p>
      ) : null}

      <SavedSearches />
      <EmailLeads />

      {loading ? (
        <p className="text-sm text-zinc-500">Cargando búsquedas…</p>
      ) : runs.length === 0 ? (
        <p className="text-sm text-zinc-600">Aún no hay búsquedas.</p>
      ) : (
        <div className="space-y-3">
          {runs.map((run, i) => (
            <RunCard key={`${run.started}-${i}`} run={run} open={page === 0 && i === 0} onChanged={() => void refresh()} />
          ))}
          {total > PAGE_SIZE ? (
            <nav className="flex items-center justify-between gap-3 pt-2 text-sm" aria-label="Páginas de búsquedas">
              <button
                type="button"
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                disabled={page === 0}
                className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-zinc-900 hover:bg-zinc-100 disabled:opacity-40"
              >
                ← Más recientes
              </button>
              <span className="text-zinc-600">
                Página {page + 1} de {Math.ceil(total / PAGE_SIZE)} · {total} búsquedas
              </span>
              <button
                type="button"
                onClick={() => setPage((p) => p + 1)}
                disabled={(page + 1) * PAGE_SIZE >= total}
                className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-zinc-900 hover:bg-zinc-100 disabled:opacity-40"
              >
                Anteriores →
              </button>
            </nav>
          ) : null}
        </div>
      )}
    </div>
  );
}
