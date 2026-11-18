"use client";

import { useEffect, useRef, useState } from "react";
import type { ApplicationReason, ApplicationStatus, HistorySummary } from "@/lib/cv-types";

export type ApplicationChoice = { status: ApplicationStatus; reason?: ApplicationReason; note?: string };

export const STATUS_LABEL: Record<ApplicationStatus, string> = {
  pending: "Pendiente",
  opened: "Por confirmar",
  applied: "Postulada",
  blocked: "No pude postular",
  declined: "Descartada",
};

export const REASON_LABEL: Record<ApplicationReason, string> = {
  link_down: "el enlace para postular está caído",
  needs_signup: "pide registrarse en otro sitio",
  closed: "la vacante ya está cerrada",
  not_interested: "no me interesa",
  bad_fit: "no encaja conmigo",
  other: "otro motivo",
};

export function applicationStatus(item: Pick<HistorySummary, "application_status"> | null | undefined): ApplicationStatus {
  return item?.application_status ?? "pending";
}

const OUTCOMES: { label: string; choice: ApplicationChoice; tone: string }[] = [
  { label: "✓ Sí, me postulé", choice: { status: "applied" }, tone: "bg-emerald-700 text-white hover:bg-emerald-800" },
  { label: "El enlace está caído", choice: { status: "blocked", reason: "link_down" }, tone: "border border-amber-300 bg-amber-50 text-amber-950 hover:bg-amber-100" },
  { label: "Pide registro en otro sitio", choice: { status: "blocked", reason: "needs_signup" }, tone: "border border-amber-300 bg-amber-50 text-amber-950 hover:bg-amber-100" },
  { label: "Ya está cerrada", choice: { status: "declined", reason: "closed" }, tone: "border border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100" },
  { label: "Prefiero no postularme", choice: { status: "declined", reason: "not_interested" }, tone: "border border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100" },
];

function Outcomes({ onPick, busy, note }: { onPick: (c: ApplicationChoice) => void; busy: boolean; note: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      {OUTCOMES.map((o) => (
        <button
          key={o.label}
          type="button"
          disabled={busy}
          onClick={() => onPick({ ...o.choice, note })}
          className={`rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${o.tone}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Al volver de la pestaña de la vacante: «¿qué pasó?». Solo tu respuesta la marca como postulada. */
export function ApplicationPrompt({
  item,
  onPick,
  onLater,
}: {
  item: HistorySummary;
  onPick: (c: ApplicationChoice) => Promise<void> | void;
  onLater: () => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLDivElement>(null);
  useEffect(() => {
    first.current?.querySelector("button")?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onLater();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onLater]);
  const pick = async (c: ApplicationChoice) => {
    setBusy(true);
    try {
      await onPick(c);
    } finally {
      setBusy(false);
    }
  };
  const what = [item.vacancy_title || item.target_role, item.company_name].filter(Boolean).join(" · ");
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/30 p-4 sm:items-center" role="presentation">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="application-prompt-title"
        className="w-full max-w-lg rounded-2xl bg-white p-5 text-zinc-900 shadow-2xl"
      >
        <h2 id="application-prompt-title" className="text-base font-semibold">
          ¿Te postulaste?
        </h2>
        <p className="mt-1 text-sm text-zinc-600">
          Abriste la vacante{what ? <> <span className="font-medium text-zinc-900">{what}</span></> : null}. Cuéntame qué
          pasó para llevar bien la cuenta.
        </p>
        <div ref={first} className="mt-4">
          <Outcomes onPick={(c) => void pick(c)} busy={busy} note={note} />
        </div>
        <label className="mt-3 block text-xs text-zinc-600">
          Nota (opcional)
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={300}
            placeholder="p. ej. «postulé por correo», «pide cuenta en Workday»"
            className="mt-1 w-full rounded-md border border-zinc-300 px-2 py-1.5 text-sm"
          />
        </label>
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={onLater}
            className="text-xs font-medium text-zinc-600 underline underline-offset-2 hover:text-zinc-900"
          >
            Todavía no sé, preguntarme después
          </button>
        </div>
      </div>
    </div>
  );
}

function when(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" });
}

/** Estado en el detalle del CV, con las acciones para cambiarlo cuando quieras. */
export function ApplicationPanel({
  item,
  onPick,
}: {
  item: HistorySummary;
  onPick: (c: ApplicationChoice) => Promise<void> | void;
}) {
  const st = applicationStatus(item);
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState(false);
  const reason = item.application_reason ? REASON_LABEL[item.application_reason] : "";
  const tone = {
    pending: "bg-zinc-50 text-zinc-800 border-zinc-200",
    opened: "bg-blue-50 text-blue-950 border-blue-200",
    applied: "bg-emerald-50 text-emerald-950 border-emerald-200",
    blocked: "bg-amber-50 text-amber-950 border-amber-200",
    declined: "bg-zinc-100 text-zinc-700 border-zinc-200",
  }[st];
  const text = {
    pending: "Pendiente de postular. Abre el enlace de la vacante; al volver te pregunto qué pasó.",
    opened: `Abriste la vacante ${when(item.application_at)} y falta confirmar si te postulaste.`,
    applied: `✓ Postulada · ${when(item.application_at)}`,
    blocked: `No pudiste postular${reason ? `: ${reason}` : ""} · ${when(item.application_at)} · puedes reintentar después`,
    declined: `Descartada${reason ? `: ${reason}` : ""} · ${when(item.application_at)}`,
  }[st];
  const showActions = st === "opened" || st === "pending" || editing;
  const pick = async (c: ApplicationChoice) => {
    await onPick(c);
    setEditing(false);
    setNote("");
  };
  return (
    <div className={`space-y-2 rounded-md border px-3 py-2 text-sm ${tone}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>{text}</span>
        {!showActions ? (
          <button
            type="button"
            onClick={() => setEditing(true)}
            className="text-xs font-medium underline underline-offset-2 opacity-80 hover:opacity-100"
          >
            Cambiar
          </button>
        ) : null}
      </div>
      {item.application_note ? <p className="text-xs opacity-80">Nota: {item.application_note}</p> : null}
      {showActions ? (
        <>
          <Outcomes onPick={(c) => void pick(c)} busy={false} note={note} />
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={300}
              placeholder="Nota (opcional)"
              aria-label="Nota sobre la postulación"
              className="min-w-0 flex-1 rounded-md border border-zinc-300 bg-white px-2 py-1 text-xs text-zinc-900"
            />
            {st !== "pending" ? (
              <button
                type="button"
                onClick={() => void pick({ status: "pending" })}
                className="text-xs font-medium underline underline-offset-2 opacity-80 hover:opacity-100"
              >
                Regresar a pendiente
              </button>
            ) : null}
            {editing ? (
              <button
                type="button"
                onClick={() => setEditing(false)}
                className="text-xs font-medium underline underline-offset-2 opacity-80 hover:opacity-100"
              >
                Cancelar
              </button>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}

const BADGE: Record<Exclude<ApplicationStatus, "pending">, { text: string; light: string; dark: string }> = {
  opened: { text: "Por confirmar", light: "bg-blue-100 text-blue-900", dark: "bg-blue-400/30 text-blue-100" },
  applied: { text: "✓ Postulada", light: "bg-emerald-100 text-emerald-800", dark: "bg-emerald-400/30 text-emerald-100" },
  blocked: { text: "No pude", light: "bg-amber-100 text-amber-900", dark: "bg-amber-400/30 text-amber-100" },
  declined: { text: "Descartada", light: "bg-zinc-200 text-zinc-700", dark: "bg-white/15 text-zinc-200" },
};

export function ApplicationBadge({ item, active }: { item: HistorySummary; active: boolean }) {
  const st = applicationStatus(item);
  if (st === "pending") return null;
  const b = BADGE[st];
  return (
    <span
      title={item.application_reason ? REASON_LABEL[item.application_reason] : undefined}
      className={`mr-1 mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
        active ? b.dark : b.light
      }`}
    >
      {b.text}
    </span>
  );
}
