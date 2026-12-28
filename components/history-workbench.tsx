"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useSearchParams } from "next/navigation";
import {
  getCvHistoryItem,
  listCvHistory,
  regenerateCvHistory,
  renameCvHistoryItem,
  retryQueuedCv,
  flushQueueBatch,
  retryFailedQueueBatch,
  runDiscovery,
  setCvApplication,
  getDiscoveryStatus,
  discoveryPageUrl,
  type DiscoverySummary,
} from "@/lib/api";
import { defaultCvSaveName, docxDownloadName, pdfDownloadName, resolveCvSaveName } from "@/lib/cv-filename";
import {
  pickCvData,
  type HistoryDetail,
  type HistoryJobStatus,
  type HistorySummary,
} from "@/lib/cv-types";
import { localDayKey } from "@/lib/daily-goal";
import { applyWithAssistant, runSavedSearchesNow } from "@/lib/extension-bridge";
import { downloadCvDocx } from "@/lib/docx-client";
import { downloadCvPdfWithPuppeteer } from "@/lib/pdf-client";
import { CVTemplate } from "./cv-template";
import { CvReviewPanel } from "./cv-review-panel";
import {
  ApplicationBadge,
  ApplicationPanel,
  ApplicationPrompt,
  applicationStatus,
  type ApplicationChoice,
} from "./application-status";
import type { ApplicationStatus } from "@/lib/cv-types";

type ApplyFilter = "all" | "pending" | ApplicationStatus;
const AWAITING_KEY = "cvgen-awaiting-application";

function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return "";
  }
}

function formatWhen(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("es-MX", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function jobStatus(item: { status?: HistoryJobStatus | string | null }): HistoryJobStatus {
  const s = item.status;
  if (s === "queued" || s === "generating" || s === "error") return s;
  return "ready";
}

function statusLabel(status: HistoryJobStatus, position?: number | null): string {
  if (status === "queued") {
    return position ? `En lote · #${position}` : "En lote";
  }
  if (status === "generating") return "Generando…";
  if (status === "error") return "Error";
  return "Listo";
}

function itemDayKey(iso: string): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  return localDayKey(new Date(t));
}

function uniqueSorted(values: string[]): string[] {
  return [...new Set(values.map((v) => v.trim()).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "es"),
  );
}

function discoveryMessage(summary: DiscoverySummary): string {
  const d = summary.decisions || {};
  if (!summary.evaluated) return "Búsqueda terminada: no hay vacantes nuevas por ahora.";
  const parts = [
    d.ADMITTED ? `${d.ADMITTED} aprobada${d.ADMITTED === 1 ? "" : "s"}` : "",
    d.REVIEW ? `${d.REVIEW} a revisar` : "",
    (d.REJECTED_GATE || 0) + (d.REJECTED_SCORE || 0)
      ? `${(d.REJECTED_GATE || 0) + (d.REJECTED_SCORE || 0)} rechazada${(d.REJECTED_GATE || 0) + (d.REJECTED_SCORE || 0) === 1 ? "" : "s"}`
      : "",
    d.ERROR ? `${d.ERROR} con error` : "",
  ].filter(Boolean);
  return `Búsqueda terminada: ${summary.evaluated} vacante${summary.evaluated === 1 ? "" : "s"} nueva${summary.evaluated === 1 ? "" : "s"} (${parts.join(", ")}).`;
}

function matchesFilters(
  item: HistorySummary,
  filters: { dateFrom: string; dateTo: string; company: string; role: string },
): boolean {
  const day = itemDayKey(item.created_at);
  if (filters.dateFrom && day && day < filters.dateFrom) return false;
  if (filters.dateTo && day && day > filters.dateTo) return false;
  if (filters.dateFrom && !day) return false;
  if (filters.company && (item.company_name || "").trim() !== filters.company) {
    return false;
  }
  if (filters.role) {
    const title = (item.vacancy_title || "").trim();
    const target = (item.target_role || "").trim();
    if (title !== filters.role && target !== filters.role) return false;
  }
  return true;
}

export function HistoryWorkbench() {
  const searchParams = useSearchParams();
  const requestedId = searchParams.get("id");
  const [items, setItems] = useState<HistorySummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(requestedId);
  const [detail, setDetail] = useState<HistoryDetail | null>(null);
  const [cvName, setCvName] = useState("");
  // Por defecto, solo lo de hoy. Si llegas con ?id= (desde la extensión), se muestra todo.
  const [dateFrom, setDateFrom] = useState(() => (requestedId ? "" : localDayKey()));
  const [dateTo, setDateTo] = useState(() => (requestedId ? "" : localDayKey()));
  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  // Postulación: todas o por estado (pendiente, por confirmar, postulada, no pude, descartada).
  const [applyFilter, setApplyFilter] = useState<ApplyFilter>("all");
  // CV cuya vacante abriste: al volver a esta pestaña te pregunto qué pasó.
  const [awaitingId, setAwaitingId] = useState<string | null>(null);
  const [promptId, setPromptId] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [flushing, setFlushing] = useState(false);
  const [retryingFailed, setRetryingFailed] = useState(false);
  const [batchSize, setBatchSize] = useState(5);
  const [queuedCount, setQueuedCount] = useState(0);
  const [generatingCount, setGeneratingCount] = useState(0);
  const [failedCount, setFailedCount] = useState(0);
  const [regenIds, setRegenIds] = useState<Set<string>>(() => new Set());
  const [regenerating, setRegenerating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchNotice, setSearchNotice] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const dateFromRef = useRef<HTMLInputElement>(null);
  const itemRefs = useRef(new Map<string, HTMLButtonElement>());
  const didAutofocus = useRef(false);

  const refreshList = useCallback(async (silent = false) => {
    if (!silent) setLoadingList(true);
    try {
      const res = await listCvHistory();
      setItems(res.items);
      setBatchSize(res.batch_size || 5);
      setQueuedCount(res.queued_count ?? 0);
      setGeneratingCount(res.generating_count ?? 0);
      setFailedCount(
        res.failed_count ??
          res.items.filter((item) => jobStatus(item) === "error").length,
      );
      setSelectedId((current) => current || requestedId || res.items[0]?.id || null);
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "No se pudo cargar el historial");
      }
    } finally {
      if (!silent) setLoadingList(false);
    }
  }, [requestedId]);

  useEffect(() => {
    void refreshList(false);
  }, [refreshList]);

  const hasPending = items.some((item) => {
    const s = jobStatus(item);
    return s === "queued" || s === "generating" || s === "error";
  });

  useEffect(() => {
    if (!hasPending) return;
    const timer = window.setInterval(() => {
      void refreshList(true);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [hasPending, refreshList]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setError(null);
    getCvHistoryItem(selectedId)
      .then((item) => {
        if (cancelled) return;
        setDetail(item);
        if (item.cv) {
          setCvName(
            resolveCvSaveName({
              personName: item.cv.name,
              title: item.cv.title,
              label: item.cv.label,
              stored: item.cv_name,
            }),
          );
        } else {
          setCvName(item.cv_name || item.vacancy_title || "");
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDetail(null);
          setError(err instanceof Error ? err.message : "No se pudo abrir ese CV");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, items.find((item) => item.id === selectedId)?.status]);

  const persistName = useCallback(async (name: string, id?: string | null) => {
    const trimmed = name.trim();
    if (!trimmed || !id) return;
    try {
      const updated = await renameCvHistoryItem(id, trimmed);
      setItems((prev) =>
        prev.map((item) =>
          item.id === id ? { ...item, cv_name: updated.cv_name } : item,
        ),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo guardar el nombre");
    }
  }, []);

  const onDownload = useCallback(async () => {
    const cv = detail?.cv;
    if (!cv) return;
    const name =
      cvName.trim() || defaultCvSaveName(cv.name, cv.title);
    await persistName(name, detail.id);
    try {
      await downloadCvPdfWithPuppeteer(cv, pdfDownloadName(name));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al generar PDF");
    }
  }, [detail, cvName, persistName]);

  const onDownloadDocx = useCallback(async () => {
    const cv = detail?.cv;
    if (!cv) return;
    const name =
      cvName.trim() || defaultCvSaveName(cv.name, cv.title);
    await persistName(name, detail.id);
    try {
      await downloadCvDocx(cv, docxDownloadName(name));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al generar DOCX");
    }
  }, [detail, cvName, persistName]);

  const onFlushBatch = useCallback(async () => {
    setFlushing(true);
    setError(null);
    try {
      await flushQueueBatch();
      await refreshList(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo generar el lote");
    } finally {
      setFlushing(false);
    }
  }, [refreshList]);

  const onRetryFailedBatch = useCallback(async () => {
    setRetryingFailed(true);
    setError(null);
    try {
      await retryFailedQueueBatch();
      await refreshList(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo reenviar el lote");
    } finally {
      setRetryingFailed(false);
    }
  }, [refreshList]);

  const onRetry = useCallback(async () => {
    if (!detail || jobStatus(detail) !== "error") return;
    setRetrying(true);
    setError(null);
    try {
      await retryQueuedCv(detail.id);
      await refreshList(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo reintentar");
    } finally {
      setRetrying(false);
    }
  }, [detail, refreshList]);

  // Registro de la postulación. Abrir el enlace solo la deja «por confirmar»: la marca de
  // postulada sale de tu respuesta, no de un clic.
  const setApplication = useCallback(
    async (id: string, choice: ApplicationChoice, via: "link" | "manual" | "prompt" = "manual") => {
      const url = items.find((i) => i.id === id)?.vacancy_url || null;
      const at = new Date().toISOString();
      const patch = (i: HistorySummary): HistorySummary => ({
        ...i,
        application_status: choice.status,
        application_reason: choice.reason ?? null,
        application_note: choice.note?.trim() || null,
        application_at: choice.status === "pending" ? null : at,
        applied_at: choice.status === "applied" ? at : null,
        applied_via: choice.status === "applied" ? via : null,
      });
      setItems((prev) => prev.map((i) => (i.id === id || (url && i.vacancy_url === url) ? patch(i) : i)));
      try {
        await setCvApplication(id, choice.status, { reason: choice.reason, note: choice.note, via });
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se pudo registrar la postulación");
        void refreshList(true);
      }
    },
    [items, refreshList],
  );

  const rememberAwaiting = useCallback((id: string | null) => {
    setAwaitingId(id);
    try {
      if (id) sessionStorage.setItem(AWAITING_KEY, id);
      else sessionStorage.removeItem(AWAITING_KEY);
    } catch {
      /* sin almacenamiento: solo en memoria */
    }
  }, []);

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(AWAITING_KEY);
      if (saved) setAwaitingId(saved);
    } catch {
      /* ignore */
    }
  }, []);

  // Abriste la vacante y regresaste a esta pestaña: pregunta qué pasó (si sigue «por confirmar»).
  useEffect(() => {
    if (!awaitingId) return;
    const check = async () => {
      if (document.visibilityState !== "visible") return;
      // Estado fresco: el asistente de la extensión pudo marcarla «Postulada» mientras no estabas.
      let list = items;
      try {
        list = (await listCvHistory()).items;
        setItems(list);
      } catch {
        /* sin conexión: se usa lo que hay */
      }
      const it = list.find((i) => i.id === awaitingId);
      if (it && applicationStatus(it) === "opened") setPromptId(awaitingId);
      else if (it || list.length) rememberAwaiting(null);
    };
    const onVisible = () => window.setTimeout(() => void check(), 250);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [awaitingId, items, rememberAwaiting]);

  const onOpenVacancy = useCallback(
    (id: string) => {
      const it = items.find((i) => i.id === id);
      const st = applicationStatus(it);
      if (st === "applied" || st === "declined") return; // ya decidida: abrirla otra vez no cambia nada
      if (st !== "opened") void setApplication(id, { status: "opened" }, "link");
      rememberAwaiting(id);
    },
    [items, setApplication, rememberAwaiting],
  );

  const answerPrompt = useCallback(
    async (choice: ApplicationChoice) => {
      if (!promptId) return;
      await setApplication(promptId, choice, "prompt");
      setPromptId(null);
      rememberAwaiting(null);
    },
    [promptId, setApplication, rememberAwaiting],
  );

  const onCopyDescription = useCallback(async () => {
    const text = detail?.vacancy_text;
    if (!text) return;
    try {
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        // Sin permiso de portapapeles: método clásico con un textarea temporal.
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        ta.remove();
        if (!ok) throw new Error("copy");
      }
      const id = detail.id;
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 2000);
    } catch {
      setError("No se pudo copiar al portapapeles");
    }
  }, [detail]);

  const onSearch = useCallback(async () => {
    setSearching(true);
    setSearchNotice("Buscando vacantes en APIs… tarda 1–3 minutos.");
    try {
      const started = await runDiscovery();
      if (!started.started && !started.running) {
        setSearchNotice(started.error || "No se pudo iniciar la búsqueda.");
        setSearching(false);
      }
    } catch (e) {
      setSearchNotice(e instanceof Error ? e.message : "No se pudo lanzar la búsqueda");
      setSearching(false);
    }
  }, []);

  // Tus búsquedas guardadas de LinkedIn/Indeed/OCC corren en la extensión (pestaña de fondo).
  const onSavedSearch = useCallback(async () => {
    const r = await runSavedSearchesNow();
    if (!r) setError("No encontré la extensión. Actualízala y recarga esta página.");
    else if (r.ok) setNotice(`Revisando tus ${r.searches ?? ""} búsquedas guardadas de LinkedIn/Indeed/OCC en una pestaña de fondo. El avance está en Búsquedas.`);
    else setError(r.message);
  }, []);

  useEffect(() => {
    void getDiscoveryStatus()
      .then((s) => {
        if (s.running) {
          setSearching(true);
          setSearchNotice("Buscando vacantes… tarda 1–3 minutos.");
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!searching) return;
    const timer = window.setInterval(() => {
      void getDiscoveryStatus()
        .then((s) => {
          if (s.running) return;
          setSearching(false);
          if (s.error) setSearchNotice(s.error);
          else if (s.summary) setSearchNotice(discoveryMessage(s.summary));
          else setSearchNotice(null);
        })
        .catch(() => undefined);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [searching]);

  const regenerate = useCallback(
    async (ids: string[]) => {
      if (!ids.length) return;
      setRegenerating(true);
      setError(null);
      setNotice(null);
      try {
        const res = await regenerateCvHistory(ids);
        const skipped = res.skipped.length
          ? ` · ${res.skipped.length} omitido${res.skipped.length === 1 ? "" : "s"}: ${res.skipped
              .map((s) => s.reason)
              .join(" ")}`
          : "";
        setNotice(`${res.message}${skipped}`);
        setRegenIds(new Set());
        await refreshList(true);
        if (res.job_ids[0]) setSelectedId(res.job_ids[0]);
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se pudo regenerar");
      } finally {
        setRegenerating(false);
      }
    },
    [refreshList],
  );

  const toggleRegen = useCallback((id: string) => {
    setRegenIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const selected = useMemo(
    () => items.find((item) => item.id === selectedId) || null,
    [items, selectedId],
  );

  const nameById = useMemo(
    () =>
      new Map(
        items.map((item) => [item.id, item.cv_name || item.target_role || item.vacancy_title]),
      ),
    [items],
  );

  const companies = useMemo(
    () => uniqueSorted(items.map((item) => item.company_name || "")),
    [items],
  );
  const roles = useMemo(
    () =>
      uniqueSorted([
        ...items.map((item) => item.vacancy_title || ""),
        ...items.map((item) => item.target_role || ""),
      ]),
    [items],
  );
  const hasActiveFilters = Boolean(dateFrom || dateTo || company || role || applyFilter !== "all");
  const today = localDayKey();
  const showingToday = dateFrom === today && dateTo === today && !company && !role && applyFilter === "all";

  const baseFiltered = useMemo(
    () => items.filter((item) => matchesFilters(item, { dateFrom, dateTo, company, role })),
    [items, dateFrom, dateTo, company, role],
  );
  const isPending = (i: HistorySummary) => jobStatus(i) === "ready" && applicationStatus(i) === "pending";
  const countOf = (st: ApplyFilter) =>
    st === "all" ? baseFiltered.length : st === "pending" ? baseFiltered.filter(isPending).length
      : baseFiltered.filter((i) => applicationStatus(i) === st).length;
  // «Por confirmar» se cuenta sin filtros de fecha: que no se te pierda una de ayer.
  const openedAll = items.filter((i) => applicationStatus(i) === "opened");

  const filtered = useMemo(
    () =>
      baseFiltered
        .filter((item) =>
          applyFilter === "all"
            ? true
            : applyFilter === "pending"
              ? jobStatus(item) === "ready" && applicationStatus(item) === "pending"
              : applicationStatus(item) === applyFilter,
        )
        .sort((a, b) => {
          const ta = Date.parse(a.created_at) || 0;
          const tb = Date.parse(b.created_at) || 0;
          return tb - ta;
        }),
    [baseFiltered, applyFilter],
  );

  const readyVisibleIds = useMemo(
    () => filtered.filter((item) => jobStatus(item) === "ready").map((item) => item.id),
    [filtered],
  );
  const allVisibleChecked =
    readyVisibleIds.length > 0 && readyVisibleIds.every((id) => regenIds.has(id));

  const showToday = useCallback(() => {
    setDateFrom(localDayKey());
    setDateTo(localDayKey());
    setCompany("");
    setRole("");
    setApplyFilter("all");
  }, []);

  const clearFilters = useCallback(() => {
    setDateFrom("");
    setDateTo("");
    setCompany("");
    setRole("");
    setApplyFilter("all");
    dateFromRef.current?.focus();
  }, []);

  const focusItem = useCallback((id: string) => {
    const el = itemRefs.current.get(id);
    el?.focus();
    el?.scrollIntoView({ block: "nearest" });
  }, []);

  const onListKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>, fromId: string) => {
      if (!filtered.length) return;
      const idx = filtered.findIndex((item) => item.id === fromId);
      if (idx < 0) return;
      let next = idx;
      if (event.key === "ArrowDown") next = Math.min(filtered.length - 1, idx + 1);
      else if (event.key === "ArrowUp") next = Math.max(0, idx - 1);
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = filtered.length - 1;
      else if (event.key === "Escape") {
        event.preventDefault();
        dateFromRef.current?.focus();
        return;
      } else return;
      event.preventDefault();
      const item = filtered[next];
      if (!item) return;
      setSelectedId(item.id);
      requestAnimationFrame(() => focusItem(item.id));
    },
    [filtered, focusItem],
  );

  useEffect(() => {
    if (loadingList || items.length === 0 || didAutofocus.current) return;
    didAutofocus.current = true;
    dateFromRef.current?.focus();
  }, [loadingList, items.length]);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-8 px-4 py-10">
      <header className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
            Historial
          </h1>
          <div className="flex flex-wrap items-center gap-2">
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
              disabled={searching}
              title="Busca en Talenteca, Jobicy, Get on Board y demás APIs, y evalúa las nuevas. Nunca aplica por ti."
              className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-900 hover:bg-zinc-100 disabled:opacity-60"
            >
              {searching ? "Buscando en APIs…" : "Buscar en APIs"}
            </button>
            <button
              type="button"
              onClick={() => void onSavedSearch()}
              title="Corre tus búsquedas guardadas de LinkedIn/Indeed/OCC en la extensión y evalúa las nuevas. Nunca aplica por ti."
              className="rounded-lg bg-teal-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-teal-600"
            >
              Correr búsquedas guardadas
            </button>
          </div>
        </div>
        {searchNotice ? (
          <p className="mt-2 rounded-md bg-teal-50 px-3 py-2 text-sm text-teal-900" role="status">
            {searchNotice}
            {!searching &&
            searchNotice.startsWith("Búsqueda terminada") &&
            !searchNotice.includes("no hay vacantes nuevas") ? (
              <>
                {" "}
                <a
                  href={discoveryPageUrl()}
                  target="_blank"
                  rel="noreferrer"
                  className="font-medium underline underline-offset-2"
                >
                  Etiquetarlas
                </a>
                {" · "}
                <a href="/busquedas" className="font-medium underline underline-offset-2">
                  Ver detalle
                </a>
              </>
            ) : null}
          </p>
        ) : null}
        <p className="max-w-2xl text-sm leading-relaxed text-zinc-600">
          Las vacantes se acumulan en un lote de 5. Al llenarse se generan
          juntas; si hay menos, pulsa Generar lote. Para probar cambios sin
          buscar vacantes de nuevo, marca CVs y pulsa Regenerar: se crean
          entradas nuevas con la misma vacante y el original se conserva.
          Flechas, Inicio y Fin recorren la lista.
        </p>
        {queuedCount > 0 || generatingCount > 0 || failedCount > 0 ? (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <p className="text-sm text-zinc-700">
              {generatingCount > 0
                ? `Generando lote de ${generatingCount}…`
                : queuedCount > 0
                  ? `Lote ${queuedCount}/${batchSize}`
                  : `${failedCount} fallido${failedCount === 1 ? "" : "s"}`}
            </p>
            {queuedCount > 0 && generatingCount === 0 ? (
              <button
                type="button"
                onClick={() => void onFlushBatch()}
                disabled={flushing}
                className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
              >
                {flushing
                  ? "Enviando…"
                  : `Generar ${queuedCount} ahora`}
              </button>
            ) : null}
            {failedCount > 0 && generatingCount === 0 ? (
              <button
                type="button"
                onClick={() => void onRetryFailedBatch()}
                disabled={retryingFailed}
                className="rounded-lg bg-rose-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-rose-700 disabled:opacity-60"
              >
                {retryingFailed
                  ? "Reenviando…"
                  : failedCount > batchSize
                    ? `Reenviar lote (${batchSize} de ${failedCount})`
                    : `Reenviar lote (${failedCount})`}
              </button>
            ) : null}
          </div>
        ) : null}
      </header>
      {openedAll.length ? (
        <div
          role="status"
          className="-mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-950"
        >
          <span>
            Tienes <strong>{openedAll.length}</strong> vacante{openedAll.length === 1 ? "" : "s"} que abriste sin confirmar si
            te postulaste.
          </span>
          <button
            type="button"
            onClick={() => {
              setDateFrom("");
              setDateTo("");
              setApplyFilter("opened");
            }}
            className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-600"
          >
            Revisarlas
          </button>
        </div>
      ) : null}

      {error ? (
        <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          {error}
        </p>
      ) : null}

      {notice ? (
        <p className="rounded-md bg-teal-50 px-3 py-2 text-sm text-teal-900" role="status">
          {notice}
        </p>
      ) : null}

      {loadingList ? (
        <p className="text-sm text-zinc-500">Cargando historial…</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-zinc-600">
          Aún no hay CVs guardados. Genera uno desde la vacante y aparecerá aquí.
        </p>
      ) : (
        <section className="grid gap-6 lg:grid-cols-[minmax(18rem,22rem)_minmax(0,1fr)]">
          <div className="flex max-h-[720px] flex-col gap-2 rounded-xl border border-zinc-200 bg-white p-3">
            <form
              className="flex flex-col gap-2"
              aria-label="Filtros del historial"
              onSubmit={(e) => e.preventDefault()}
              onKeyDown={(e) => {
                if (e.key === "Escape" && hasActiveFilters) {
                  e.preventDefault();
                  clearFilters();
                }
              }}
            >
                <div className="grid grid-cols-2 gap-2">
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">
                      Desde
                    </span>
                    <input
                      ref={dateFromRef}
                      type="date"
                      value={dateFrom}
                      onChange={(e) => setDateFrom(e.target.value)}
                      className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm text-zinc-900 outline-none ring-zinc-400 focus:ring-2"
                    />
                  </label>
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">
                      Hasta
                    </span>
                    <input
                      type="date"
                      value={dateTo}
                      min={dateFrom || undefined}
                      onChange={(e) => setDateTo(e.target.value)}
                      className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm text-zinc-900 outline-none ring-zinc-400 focus:ring-2"
                    />
                  </label>
                </div>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">
                    Empresa
                  </span>
                  <select
                    value={company}
                    onChange={(e) => setCompany(e.target.value)}
                    className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm text-zinc-900 outline-none ring-zinc-400 focus:ring-2"
                  >
                    <option value="">Todas</option>
                    {companies.map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">
                    Puesto
                  </span>
                  <select
                    value={role}
                    onChange={(e) => setRole(e.target.value)}
                    className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm text-zinc-900 outline-none ring-zinc-400 focus:ring-2"
                  >
                    <option value="">Todos</option>
                    {roles.map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
              <div className="flex flex-col gap-1" role="group" aria-label="Filtrar por postulación">
                <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">Postulación</span>
                <div className="grid grid-cols-2 gap-1 sm:grid-cols-3">
                  {(
                    [
                      ["all", "Todas"],
                      ["pending", `Pendientes (${countOf("pending")})`],
                      ["opened", `Por confirmar (${countOf("opened")})`],
                      ["applied", `Postuladas (${countOf("applied")})`],
                      ["blocked", `No pude (${countOf("blocked")})`],
                      ["declined", `Descartadas (${countOf("declined")})`],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={applyFilter === value}
                      onClick={() => setApplyFilter(value)}
                      className={`rounded-lg px-2 py-1.5 text-xs font-medium ${
                        applyFilter === value
                          ? "bg-zinc-900 text-white"
                          : "border border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
            </form>
            <div className="flex flex-wrap gap-3">
              {!showingToday ? (
                <button
                  type="button"
                  onClick={showToday}
                  className="text-xs font-medium text-zinc-600 underline underline-offset-2 hover:text-zinc-900"
                >
                  Solo hoy
                </button>
              ) : null}
              {hasActiveFilters ? (
                <button
                  type="button"
                  onClick={clearFilters}
                  className="text-xs font-medium text-zinc-600 underline underline-offset-2 hover:text-zinc-900"
                >
                  {showingToday ? "Ver todos" : "Quitar filtros"}
                </button>
              ) : null}
            </div>
            {readyVisibleIds.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2 border-t border-zinc-100 pt-2">
                <label className="flex items-center gap-1.5 text-xs text-zinc-700">
                  <input
                    type="checkbox"
                    checked={allVisibleChecked}
                    onChange={() =>
                      setRegenIds(allVisibleChecked ? new Set() : new Set(readyVisibleIds))
                    }
                    className="h-3.5 w-3.5 accent-zinc-900"
                  />
                  Marcar visibles
                </label>
                <button
                  type="button"
                  onClick={() => void regenerate([...regenIds])}
                  disabled={regenerating || regenIds.size === 0}
                  className="ml-auto rounded-lg bg-zinc-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-40"
                >
                  {regenerating
                    ? "Encolando…"
                    : regenIds.size > batchSize
                      ? `Regenerar ${regenIds.size} (${Math.ceil(regenIds.size / batchSize)} lotes)`
                      : `Regenerar${regenIds.size ? ` ${regenIds.size}` : ""}`}
                </button>
              </div>
            ) : null}
            {filtered.length === 0 ? (
              <p className="px-1 py-2 text-sm text-zinc-500">
                {applyFilter === "pending"
                  ? "No hay CVs pendientes de postular con estos filtros. 🎉"
                  : applyFilter === "opened"
                  ? "No hay vacantes por confirmar con estos filtros."
                  : showingToday
                  ? "Hoy aún no hay CVs. Pulsa «Ver todos» para ver los anteriores."
                  : hasActiveFilters
                    ? "Nada coincide con esos filtros."
                    : "No hay CVs en el historial."}
              </p>
            ) : (
              <ul
                className="min-h-0 flex-1 space-y-2 overflow-auto"
                role="listbox"
                aria-label="CVs generados"
              >
                {filtered.map((item) => {
                  const active = item.id === selectedId;
                  const tabStop =
                    selectedId && filtered.some((entry) => entry.id === selectedId)
                      ? item.id === selectedId
                      : item.id === filtered[0]?.id;
                  const ready = jobStatus(item) === "ready";
                  return (
                    <li key={item.id} role="presentation" className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        aria-label={`Marcar para regenerar: ${item.cv_name || item.vacancy_title}`}
                        checked={regenIds.has(item.id)}
                        disabled={!ready}
                        onChange={() => toggleRegen(item.id)}
                        className="mt-3 h-3.5 w-3.5 shrink-0 accent-zinc-900 disabled:opacity-30"
                      />
                      <button
                        id={`historial-${item.id}`}
                        ref={(el) => {
                          if (el) itemRefs.current.set(item.id, el);
                          else itemRefs.current.delete(item.id);
                        }}
                        type="button"
                        role="option"
                        aria-selected={active}
                        tabIndex={tabStop ? 0 : -1}
                        onClick={() => setSelectedId(item.id)}
                        onKeyDown={(e) => onListKeyDown(e, item.id)}
                        className={`min-w-0 flex-1 rounded-lg px-3 py-2 text-left text-sm transition ${
                          active
                            ? "bg-zinc-900 text-white"
                            : "bg-zinc-50 text-zinc-800 hover:bg-zinc-100"
                        }`}
                      >
                        <span className="line-clamp-2 font-medium">
                          {item.cv_name || item.target_role || item.vacancy_title}
                        </span>
                        {jobStatus(item) !== "ready" ? (
                          <span
                            className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                              jobStatus(item) === "error"
                                ? active
                                  ? "bg-red-500/30 text-red-100"
                                  : "bg-red-100 text-red-800"
                                : jobStatus(item) === "generating"
                                  ? active
                                    ? "bg-teal-500/30 text-teal-100"
                                    : "bg-teal-100 text-teal-800"
                                  : active
                                    ? "bg-amber-400/30 text-amber-100"
                                    : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {statusLabel(jobStatus(item), item.queue_position)}
                          </span>
                        ) : null}
                        <ApplicationBadge item={item} active={active} />
                        {item.regenerated_from ? (
                          <span
                            className={`ml-1 mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                              active ? "bg-white/15 text-zinc-100" : "bg-zinc-200 text-zinc-700"
                            }`}
                          >
                            Regenerado
                          </span>
                        ) : null}
                        {item.company_name ? (
                          <span className={`mt-1 block text-xs ${active ? "text-zinc-300" : "text-zinc-700"}`}>
                            {item.company_name}
                          </span>
                        ) : null}
                        {item.vacancy_url ? (
                          <span
                            className={`mt-0.5 block truncate text-[11px] ${active ? "text-zinc-400" : "text-zinc-500"}`}
                            title={item.vacancy_url}
                          >
                            {item.vacancy_url}
                          </span>
                        ) : null}
                        <span className={`mt-1 block text-xs ${active ? "text-zinc-400" : "text-zinc-500"}`}>
                          {formatWhen(item.created_at)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="space-y-4">
            {loadingDetail ? (
              <p className="text-sm text-zinc-500">Cargando CV…</p>
            ) : detail ? (
              <>
                <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/80 p-5 text-sm">
                  <label className="flex flex-col gap-1">
                    <span className="text-xs font-medium uppercase tracking-wide text-zinc-500">
                      Nombre del CV
                    </span>
                    <input
                      type="text"
                      value={cvName}
                      onChange={(e) => setCvName(e.target.value)}
                      onBlur={() => persistName(cvName, detail.id)}
                      disabled={!detail.cv}
                      className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm text-zinc-900 outline-none ring-zinc-400 focus:ring-2 disabled:bg-zinc-100"
                    />
                  </label>
                  <h2 className="text-base font-semibold text-zinc-900">
                    {detail.vacancy_title}
                  </h2>
                  {selected ? (
                    <p className="text-xs text-zinc-500">{formatWhen(detail.created_at)}</p>
                  ) : null}
                  {detail.regenerated_from ? (
                    <p className="text-xs text-zinc-600">
                      Regenerado de{" "}
                      {nameById.has(detail.regenerated_from) ? (
                        <button
                          type="button"
                          onClick={() => setSelectedId(detail.regenerated_from ?? null)}
                          className="font-medium underline underline-offset-2 hover:text-zinc-900"
                        >
                          {nameById.get(detail.regenerated_from)}
                        </button>
                      ) : (
                        "un CV que ya no está en el historial"
                      )}
                    </p>
                  ) : null}
                  {detail.company_name ? (
                    <p className="text-zinc-700">
                      <span className="font-medium">Empresa:</span> {detail.company_name}
                    </p>
                  ) : null}
                  {detail.vacancy_url ? (
                    <p className="truncate text-zinc-700">
                      <span className="font-medium">Vacante:</span>{" "}
                      <a
                        href={detail.vacancy_url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={() => {
                          if (detail.cv) onOpenVacancy(detail.id);
                        }}
                        onAuxClick={() => {
                          if (detail.cv) onOpenVacancy(detail.id);
                        }}
                        className="underline hover:text-zinc-900"
                        title="Al volver a esta pestaña te pregunto si te postulaste"
                      >
                        {detail.vacancy_url}
                      </a>
                    </p>
                  ) : null}
                  {detail.cv && detail.vacancy_url && /(^|\.)indeed\.com$/.test(hostOf(detail.vacancy_url)) &&
                  !["applied", "declined"].includes(applicationStatus(selected)) ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          const url = detail.vacancy_url || "";
                          void applyWithAssistant(detail.id, url).then((r) => {
                            if (!r) {
                              setError("No encontré la extensión 0.10.0: actualízala en chrome://extensions y recarga esta página.");
                              return;
                            }
                            if (!r.ok) {
                              setError(r.message);
                              return;
                            }
                            onOpenVacancy(detail.id);
                            setNotice(r.message);
                          });
                        }}
                        className="rounded-lg bg-blue-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-600"
                        title="Abre la vacante en Indeed, adjunta este CV y se detiene antes de enviar"
                      >
                        Postular con asistente
                      </button>
                      <span className="text-xs text-zinc-500">
                        Adjunta este CV en Indeed y se detiene antes de «Enviar». El envío lo haces tú.
                      </span>
                    </div>
                  ) : null}
                  {detail.cv && selected ? (
                    <ApplicationPanel item={selected} onPick={(c) => setApplication(detail.id, c, "manual")} />
                  ) : null}
                  {jobStatus(detail) !== "ready" ? (
                    <p
                      className={
                        jobStatus(detail) === "error"
                          ? "text-red-700"
                          : "text-teal-800"
                      }
                    >
                      <span className="font-medium">Estado:</span>{" "}
                      {statusLabel(jobStatus(detail), detail.queue_position)}
                      {detail.error ? ` · ${detail.error}` : ""}
                    </p>
                  ) : (
                    <p className="text-zinc-700">
                      <span className="font-medium" title="De las tecnologías que pide la vacante, el porcentaje que respalda una viñeta">Cobertura en viñetas:</span>{" "}
                      {detail.match_percent.toFixed(0)}%
                      {detail.reason ? ` · ${detail.reason}` : ""}
                    </p>
                  )}
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">
                        Vacante
                      </p>
                      <button
                        type="button"
                        onClick={() => void onCopyDescription()}
                        disabled={!detail.vacancy_text}
                        className="rounded-md border border-zinc-300 bg-white px-2 py-0.5 text-xs font-medium text-zinc-800 hover:bg-zinc-100 disabled:opacity-40"
                      >
                        {copiedId === detail.id ? "¡Copiada!" : "Copiar descripción"}
                      </button>
                    </div>
                    <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap rounded-md border border-zinc-200 bg-white p-3 text-xs text-zinc-700">
                      {detail.vacancy_text}
                    </pre>
                  </div>
                  {jobStatus(detail) === "error" ? (
                    <button
                      type="button"
                      onClick={() => void onRetry()}
                      disabled={retrying}
                      className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
                    >
                      {retrying ? "Reencolando…" : "Reintentar generación"}
                    </button>
                  ) : null}
                  {detail.review ? <CvReviewPanel review={detail.review} /> : null}
                  {detail.notes_to_verify && detail.notes_to_verify.length > 0 ? (
                    <details className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                      <summary className="cursor-pointer font-medium">
                        Para revisar ({detail.notes_to_verify.length})
                      </summary>
                      <ul className="mt-2 list-disc space-y-1 pl-4">
                        {detail.notes_to_verify.map((note, i) => (
                          <li key={i}>{note}</li>
                        ))}
                      </ul>
                    </details>
                  ) : null}
                  {detail.cv ? (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => void regenerate([detail.id])}
                        disabled={regenerating}
                        className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
                        title="Vuelve a generar con la misma vacante y los cambios actuales. El original se conserva."
                      >
                        {regenerating ? "Encolando…" : "Regenerar este CV"}
                      </button>
                      <button
                        type="button"
                        onClick={onDownload}
                        className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-900 hover:bg-zinc-100"
                      >
                        Descargar PDF
                      </button>
                      <button
                        type="button"
                        onClick={onDownloadDocx}
                        className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-900 hover:bg-zinc-100"
                      >
                        Descargar DOCX
                      </button>
                    </div>
                  ) : null}
                </div>
                {detail.cv ? (
                  <div className="max-h-[720px] overflow-auto rounded-xl border border-zinc-200 bg-white shadow-inner">
                    <CVTemplate data={pickCvData(detail.cv)} />
                  </div>
                ) : (
                  <p className="rounded-xl border border-dashed border-zinc-300 bg-white px-4 py-8 text-sm text-zinc-600">
                    {jobStatus(detail) === "error"
                      ? "Falló la generación. Puedes reintentar; entra otra vez a la cola."
                      : "El worker está generando este CV. La lista se actualiza sola."}
                  </p>
                )}
              </>
            ) : (
              <p className="text-sm text-zinc-600">Selecciona un CV de la lista.</p>
            )}
          </div>
        </section>
      )}
      {promptId && items.find((i) => i.id === promptId) ? (
        <ApplicationPrompt
          item={items.find((i) => i.id === promptId)!}
          onPick={answerPrompt}
          onLater={() => {
            setPromptId(null);
            rememberAwaiting(null);
          }}
        />
      ) : null}
    </div>
  );
}
