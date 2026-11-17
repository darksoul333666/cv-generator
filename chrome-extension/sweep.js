/* global chrome */
// Recorrido semiasistido de una página de resultados (LinkedIn, Indeed, OCC).
//
// Corre en TU navegador con TU sesión: abre cada vacante de la lista, lee la descripción y la manda
// al backend para evaluarla (las aprobadas pasan solas a la cola de CVs). Si aparece un captcha, un
// muro de login o una verificación, se PAUSA y te avisa: tú lo resuelves y le das «Continuar».
// No intenta esconderse ni evadir nada; va a un ritmo tranquilo y fijo.
(function () {
  "use strict";

  if (window.__cvGenSweep) return;
  window.__cvGenSweep = true;

  const HOST_ID = "cvgen-sweep-host";
  const STATE_KEY = "cvgenSweep";
  const PAUSE_BETWEEN_MS = 2500; // ritmo fijo entre vacantes
  const LOAD_TIMEOUT_MS = 15000;
  const DEFAULT_PAGES = 3;

  const api = () => window.__cvGen;
  const site = () => (api() ? api().siteFromHost(location.hostname) : "generic");
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ------------------------------------------------------------------ tarjetas de la lista

  function cards() {
    const s = site();
    if (s === "linkedin") {
      const seen = new Set();
      return [...document.querySelectorAll("li[data-occludable-job-id], div.job-card-container[data-job-id], [data-job-id]")]
        .map((el) => {
          const id = el.getAttribute("data-occludable-job-id") || el.getAttribute("data-job-id") || "";
          const link = el.querySelector('a[href*="/jobs/view/"]') || el.querySelector("a");
          return { id, el, click: link || el };
        })
        .filter((c) => /^\d{6,}$/.test(c.id) && !seen.has(c.id) && seen.add(c.id));
    }
    if (s === "indeed") {
      const seen = new Set();
      return [...document.querySelectorAll("a[data-jk]")]
        .map((a) => ({ id: a.getAttribute("data-jk") || "", el: a.closest("li, .job_seen_beacon") || a, click: a }))
        .filter((c) => c.id && !seen.has(c.id) && seen.add(c.id));
    }
    if (s === "occ") {
      return [...document.querySelectorAll("[data-offers-grid-offer-item-container]")].map((el, i) => ({
        id: el.getAttribute("data-id") || el.id || (el.querySelector("a[href*='/oferta/']")?.getAttribute("href") ?? `occ-${i}`),
        el,
        click: el.querySelector("a[href*='/oferta/']") || el,
      }));
    }
    return [];
  }

  function nextPageButton() {
    const s = site();
    const q = (sel) => document.querySelector(sel);
    if (s === "linkedin") {
      return (
        q('button[aria-label="View next page"]') ||
        q('button[aria-label*="siguiente" i]') ||
        q(".jobs-search-pagination__button--next") ||
        q("li.artdeco-pagination__indicator--number.active + li button")
      );
    }
    if (s === "indeed") return q('a[data-testid="pagination-page-next"]') || q('a[aria-label="Next Page"]');
    if (s === "occ") return q('a[aria-label*="Siguiente" i]') || q('[data-testid*="next" i]') || q('a[rel="next"]');
    return null;
  }

  // ------------------------------------------------------------------ captcha / login / verificación

  function blocker() {
    const url = location.href.toLowerCase();
    if (/\/checkpoint\/|\/authwall|\/uas\/login|\/login|captcha|challenge|\/account\/login/.test(url)) {
      return "Inicia sesión o resuelve la verificación";
    }
    if (
      document.querySelector(
        'iframe[src*="captcha"], iframe[src*="challenges.cloudflare.com"], iframe[title*="captcha" i], #challenge-stage, #captcha-internal, [id*="captcha" i], .h-captcha, .g-recaptcha',
      )
    ) {
      return "Resuelve el captcha";
    }
    const text = (document.body?.innerText || "").slice(0, 4000);
    if (/verify you are human|verifica que eres (un )?humano|security check|comprobación de seguridad|unusual activity|actividad inusual/i.test(text)) {
      return "Resuelve la verificación de seguridad";
    }
    return "";
  }

  // ------------------------------------------------------------------ estado (sobrevive recargas de página)

  async function loadState() {
    try {
      return (await chrome.storage.local.get(STATE_KEY))[STATE_KEY] || null;
    } catch {
      return null;
    }
  }

  async function saveState(state) {
    try {
      await chrome.storage.local.set({ [STATE_KEY]: state });
    } catch {
      /* ignore */
    }
  }

  // ------------------------------------------------------------------ panel

  let ui = null;

  function mountPanel() {
    if (document.getElementById(HOST_ID) || !document.body) return;
    const host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = "all:unset;position:fixed;z-index:2147483646;right:16px;bottom:16px;display:block;";
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        #box { font-family: ui-sans-serif, system-ui, sans-serif; display:flex; flex-direction:column; align-items:flex-end; gap:6px; }
        #msg { max-width: 280px; font-size: 12px; font-weight: 600; color:#fafafa; background:#18181b; padding:8px 10px; border-radius:8px; text-align:right; }
        #msg[data-tone="warn"] { background:#92400e; }
        #msg[data-tone="ok"] { background:#14532d; cursor:pointer; text-decoration:underline; }
        #msg[hidden] { display:none; }
        .row { display:flex; gap:6px; }
        button { appearance:none; border:0; cursor:pointer; color:#fafafa; font-size:12px; font-weight:600; padding:8px 12px; border-radius:999px; box-shadow:0 8px 24px rgba(0,0,0,.28); }
        #start { background:#1d4ed8; } #start:hover { background:#2563eb; }
        #pause { background:#52525b; } #resume { background:#b45309; } #stop { background:#7f1d1d; }
        button[hidden] { display:none; }
        select { font-size:12px; border-radius:999px; padding:6px 8px; border:1px solid #d4d4d8; background:#fff; color:#18181b; }
      </style>
      <div id="box" role="region" aria-label="Recorrer resultados">
        <div id="msg" hidden></div>
        <div class="row">
          <select id="pages" aria-label="Páginas a recorrer" title="Páginas de resultados a recorrer">
            <option value="1">1 página</option><option value="3" selected>3 páginas</option><option value="5">5 páginas</option>
          </select>
          <button type="button" id="start" title="Abre cada vacante de esta lista, la evalúa y manda las aprobadas a la cola de CVs. Si sale un captcha, se pausa para que lo resuelvas.">Recorrer resultados</button>
          <button type="button" id="pause" hidden>Pausar</button>
          <button type="button" id="resume" hidden>Continuar</button>
          <button type="button" id="stop" hidden>Detener</button>
        </div>
      </div>`;
    const $ = (id) => shadow.getElementById(id);
    ui = { host, $, msg: (text, tone) => { const m = $("msg"); m.textContent = text; m.dataset.tone = tone || ""; m.hidden = !text; m.onclick = tone === "ok" ? () => chrome.runtime.sendMessage({ type: "CVGEN_OPEN_BUSQUEDAS" }) : null; } };
    $("start").addEventListener("click", () => void start());
    $("pause").addEventListener("click", () => void pause("Pausado. Dale «Continuar» cuando quieras."));
    $("resume").addEventListener("click", () => void resume());
    $("stop").addEventListener("click", () => void stop("Detenido."));
    (document.documentElement || document.body).appendChild(host);
  }

  function setButtons(mode) {
    if (!ui) return;
    const { $ } = ui;
    $("start").hidden = mode !== "idle";
    $("pages").hidden = mode !== "idle";
    $("pause").hidden = mode !== "running";
    $("resume").hidden = mode !== "paused";
    $("stop").hidden = mode === "idle";
  }

  // ------------------------------------------------------------------ recorrido

  let running = false;

  async function start() {
    const state = {
      active: true,
      paused: false,
      sweepId: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      site: site(),
      searchUrl: location.href,
      pagesLeft: Number(ui?.$("pages").value || DEFAULT_PAGES),
      done: [],
      seen: 0,
      sent: 0,
      already: 0,
      failed: 0,
    };
    await saveState(state);
    void loop();
  }

  async function pause(reason, notify) {
    const state = await loadState();
    if (!state) return;
    state.paused = true;
    await saveState(state);
    setButtons("paused");
    ui?.msg(reason, "warn");
    if (notify) chrome.runtime.sendMessage({ type: "CVGEN_NOTIFY", title: "CV Generator: recorrido en pausa", message: reason });
  }

  async function resume() {
    const state = await loadState();
    if (!state) return;
    state.paused = false;
    await saveState(state);
    void loop();
  }

  async function stop(reason) {
    const state = await loadState();
    await saveState(null);
    running = false;
    setButtons("idle");
    if (!state) return;
    try {
      await chrome.runtime.sendMessage({ type: "CVGEN_SWEEP_FINISH", sweepId: state.sweepId, seenOnPage: state.seen });
    } catch {
      /* ignore */
    }
    ui?.msg(
      `${reason} Revisadas ${state.seen} · ${state.sent} nuevas a evaluar · ${state.already} ya vistas. Ver en Búsquedas →`,
      "ok",
    );
  }

  async function waitForVacancy(card, previousText) {
    const t0 = Date.now();
    while (Date.now() - t0 < LOAD_TIMEOUT_MS) {
      if (blocker()) return { blocked: true };
      await sleep(600);
      const s = site();
      // LinkedIn (currentJobId) e Indeed (vjk) ponen el id en la URL al abrir la vacante.
      if ((s === "linkedin" || s === "indeed") && !location.href.includes(card.id)) continue;
      const res = await window.__cvGenUiApi.readVacancy();
      if (res.ok && res.text !== previousText) return { ok: true, text: res.text };
    }
    return { ok: false };
  }

  async function loop() {
    if (running) return;
    running = true;
    setButtons("running");
    let lastText = "";
    try {
      for (;;) {
        let state = await loadState();
        if (!state || !state.active) break;
        if (state.paused) {
          setButtons("paused");
          break;
        }
        const why = blocker();
        if (why) {
          await pause(`${why} y dale «Continuar».`, true);
          break;
        }
        const pending = cards().filter((c) => !state.done.includes(c.id));
        if (!pending.length) {
          const next = state.pagesLeft > 1 ? nextPageButton() : null;
          if (!next) {
            await stop("Listo.");
            break;
          }
          state.pagesLeft -= 1;
          await saveState(state);
          ui?.msg("Siguiente página…");
          next.click(); // en Indeed/OCC recarga la página: el recorrido sigue solo al cargar
          await sleep(4000);
          continue;
        }
        const card = pending[0];
        card.el.scrollIntoView({ block: "center" });
        await sleep(400);
        card.click.click();
        const got = await waitForVacancy(card, lastText);
        state = (await loadState()) || state;
        state.done.push(card.id);
        state.seen += 1;
        if (got.blocked) {
          state.done.pop(); // se reintenta después de resolver
          state.seen -= 1;
          await saveState(state);
          await pause(`${blocker() || "Verificación"} y dale «Continuar».`, true);
          break;
        }
        if (got.ok) {
          lastText = got.text;
          let r = null;
          try {
            r = await chrome.runtime.sendMessage({
              type: "CVGEN_SWEEP_ITEM",
              sweepId: state.sweepId,
              site: state.site,
              searchUrl: state.searchUrl,
              vacancyText: got.text,
              vacancyUrl: location.href,
            });
          } catch {
            r = null;
          }
          if (r && r.status === "accepted") state.sent += 1;
          else if (r && r.status === "seen") state.already += 1;
          else state.failed += 1;
          if (r && r.offline) {
            await saveState(state);
            await pause("No hay conexión con el backend (:8000). Prende run-all.sh y dale «Continuar».", true);
            break;
          }
        } else {
          state.failed += 1;
        }
        await saveState(state);
        ui?.msg(`Recorriendo… ${state.seen} revisadas · ${state.sent} nuevas a evaluar · ${state.already} ya vistas`);
        await sleep(PAUSE_BETWEEN_MS);
      }
    } finally {
      running = false;
    }
  }

  // ------------------------------------------------------------------ cuándo mostrar el panel

  function sync() {
    const s = site();
    const exists = document.getElementById(HOST_ID);
    const supported = ["linkedin", "indeed", "occ"].includes(s);
    if (supported && !exists && cards().length <= 1 && blocker()) {
      // Pantalla de captcha/login: solo se muestra si hay un recorrido activo que reanudar.
      loadState().then((state) => {
        if (state && state.active && !document.getElementById(HOST_ID)) {
          mountPanel();
          setButtons("paused");
          ui?.msg("Resuelve la verificación; luego dale «Continuar».", "warn");
        }
      });
      return;
    }
    const show = supported && cards().length > 1;
    if (show && !exists) {
      mountPanel();
      loadState().then((state) => {
        if (state && state.active && state.site === s) {
          if (state.paused) {
            setButtons("paused");
            ui?.msg("Recorrido en pausa. Dale «Continuar».", "warn");
          } else {
            void loop(); // p. ej. después de cambiar de página en Indeed/OCC o de resolver un captcha
          }
        } else {
          setButtons("idle");
        }
      });
    } else if (!show && exists && !running) {
      exists.remove();
      ui = null;
    }
  }

  let t = 0;
  new MutationObserver(() => {
    clearTimeout(t);
    t = setTimeout(sync, 400);
  }).observe(document.documentElement, { childList: true, subtree: true });
  sync();
})();
