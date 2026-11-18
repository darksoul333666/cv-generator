"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { savedSweepStatus, type SweepProgress, type SweepStatus } from "@/lib/extension-bridge";

const SITE: Record<string, string> = { linkedin: "LinkedIn", indeed: "Indeed", occ: "OCC" };

/** Estado de la búsqueda en segundo plano (la extensión), consultado cada `everyMs`. */
export function useSweepStatus(everyMs = 3000): SweepStatus | null {
  const [s, setS] = useState<SweepStatus | null>(null);
  useEffect(() => {
    let alive = true;
    const tick = () =>
      void savedSweepStatus().then((r) => {
        if (alive) setS(r);
      });
    tick();
    const t = window.setInterval(tick, everyMs);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [everyMs]);
  return s;
}

export function ProgressBar({ pct, tone = "blue", label }: { pct: number; tone?: "blue" | "teal" | "amber" | "zinc"; label: string }) {
  const color = { blue: "bg-blue-600", teal: "bg-teal-600", amber: "bg-amber-500", zinc: "bg-zinc-300" }[tone];
  const v = Math.max(0, Math.min(100, Math.round(pct)));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={v}
      className="h-2 w-full overflow-hidden rounded-full bg-zinc-200"
    >
      <div className={`h-full rounded-full ${color} transition-[width] duration-700`} style={{ width: `${v}%` }} />
    </div>
  );
}

function elapsed(ms: number): string {
  const m = Math.floor(ms / 60000);
  return m < 1 ? "menos de 1 min" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

function remaining(p: SweepProgress): string {
  if (p.pct < 3 || p.elapsedMs < 60000) return "";
  const left = (p.elapsedMs / p.pct) * (100 - p.pct);
  return ` · faltan ~${elapsed(left)}`;
}

/** Avance general + una barra por búsqueda guardada. */
export function SweepProgressPanel({ status }: { status: SweepStatus }) {
  const p = status.progress;
  if (!p) {
    // Extensión anterior a 0.9.4: solo sabe «búsqueda N de M».
    const pct = status.total ? Math.round(((status.n - 1) / status.total) * 100) : 0;
    return (
      <div className="mt-3 space-y-1.5 rounded-lg border border-blue-200 bg-blue-50/60 p-3 text-xs text-blue-950">
        <div className="flex justify-between font-semibold">
          <span>Progreso general</span>
          <span>{pct}%</span>
        </div>
        <ProgressBar pct={pct} label="Progreso general de la búsqueda" />
        <p>
          Término {status.n} de {status.total}: {status.term}. Actualiza la extensión a 0.9.4 para ver el avance de cada
          búsqueda guardada.
        </p>
      </div>
    );
  }
  const c = p.current;
  const blocked = Boolean(status.blocked);
  return (
    <div
      className={`mt-3 space-y-3 rounded-lg border p-3 text-xs ${
        blocked ? "border-amber-300 bg-amber-50/60 text-amber-950" : "border-blue-200 bg-blue-50/60 text-blue-950"
      }`}
    >
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="text-sm font-semibold">
            {blocked ? "En pausa (captcha)" : "Progreso general"} · {p.pct}%
          </span>
          <span className="text-zinc-600">
            {p.doneTerms} de {p.totalTerms} términos · lleva {elapsed(p.elapsedMs)}
            {blocked ? "" : remaining(p)}
          </span>
        </div>
        <ProgressBar pct={p.pct} tone={blocked ? "amber" : "blue"} label="Progreso general de la búsqueda" />
        {p.lanes?.length ? (
          <ul className="space-y-0.5 text-zinc-700" aria-label="Qué está haciendo cada sitio">
            {p.lanes.map((l) => (
              <li key={l.site}>
                <span className="font-semibold">{SITE[l.site] || l.site}:</span>{" "}
                {l.finished ? (
                  l.timedOut ? (
                    <span className="text-amber-800">⏱ se cortó por tiempo; {l.timedOut} términos quedan para la próxima</span>
                  ) : (
                    <span className="text-teal-800">✓ terminó</span>
                  )
                ) : l.blocked ? (
                  <span className="font-semibold text-amber-800">⚠ {l.blocked} (los demás sitios siguen)</span>
                ) : l.label ? (
                  <>
                    {l.label.replace(/^[^·]*·\s*/, "")}
                    {l.pages > 1 ? ` · página ${l.page} de ${l.pages}` : ""}
                    {l.jobs === null ? " · leyendo resultados…" : l.jobs ? ` · vacante ${l.job} de ${l.jobs} nuevas` : " · sin vacantes nuevas"}
                    <span className="text-zinc-500"> · faltan {l.left} términos</span>
                  </>
                ) : (
                  "preparando…"
                )}
              </li>
            ))}
          </ul>
        ) : c ? (
          <p className="text-zinc-700">
            Ahora: <span className="font-medium">{c.label}</span>
            {c.pages > 1 ? ` · página ${c.page} de ${c.pages}` : ""}
            {c.jobs === null ? " · leyendo resultados…" : c.jobs ? ` · vacante ${c.job} de ${c.jobs} nuevas` : " · sin vacantes nuevas"}
          </p>
        ) : null}
        <p className="text-zinc-600">
          {status.seen} vacantes abiertas · {status.sent} nuevas a evaluar
        </p>
      </div>
      {p.groups.length ? (
        <ul className="space-y-2" aria-label="Avance por búsqueda guardada">
          {p.groups.map((g) => {
            const done = g.done >= g.total;
            return (
              <li key={g.id} className="space-y-1">
                <div className="flex items-baseline justify-between gap-2">
                  <span className={`min-w-0 truncate ${g.running ? "font-semibold" : ""}`}>
                    {done ? "✓ " : g.running ? "▸ " : ""}
                    {g.label || SITE[g.site] || "Búsqueda"}
                  </span>
                  <span className="shrink-0 tabular-nums text-zinc-600">
                    {g.done}/{g.total} · {g.pct}%
                  </span>
                </div>
                <ProgressBar
                  pct={g.pct}
                  tone={done ? "teal" : g.running ? (blocked ? "amber" : "blue") : "zinc"}
                  label={`Avance de ${g.label}`}
                />
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

/** Indicador compacto en el menú: visible desde cualquier página mientras corre la búsqueda. */
export function SweepNavBadge() {
  const s = useSweepStatus(4000);
  if (!s?.active) return null;
  const pct = s.progress?.pct ?? (s.total ? Math.round(((s.n - 1) / s.total) * 100) : 0);
  const blocked = Boolean(s.blocked);
  return (
    <Link
      href="/busquedas"
      title={blocked ? `En pausa: ${s.blocked}` : `Buscando vacantes en segundo plano: ${pct}%`}
      className={`flex items-center gap-2 rounded-lg px-2.5 py-1 text-xs font-semibold ${
        blocked ? "animate-pulse bg-amber-100 text-amber-950" : "bg-blue-50 text-blue-900"
      }`}
    >
      <span>{blocked ? "⚠ Captcha" : "Buscando"}</span>
      <span className="h-1.5 w-16 overflow-hidden rounded-full bg-white/80">
        <span
          className={`block h-full rounded-full ${blocked ? "bg-amber-500" : "bg-blue-600"}`}
          style={{ width: `${pct}%` }}
        />
      </span>
      <span className="tabular-nums">{pct}%</span>
    </Link>
  );
}
