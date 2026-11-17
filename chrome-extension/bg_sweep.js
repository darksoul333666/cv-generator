/* global chrome, API_BASE */
// Recorrido silencioso: corre en una pestaña de FONDO (no la tuya). Abre la búsqueda, junta los
// enlaces de las vacantes, abre cada una en esa misma pestaña, la lee y la manda al backend.
// Solo te necesita si sale un captcha/login: entonces trae esa pestaña al frente y te avisa; en
// cuanto lo resuelves sigue sola y te regresa a la pestaña donde estabas.
// Ritmo fijo y tranquilo; no intenta esconderse ni evadir nada.

const SW_KEY = "cvgenBgSweep";
const SW_PAUSE_MS = 2500;
const SW_LOAD_TIMEOUT_MS = 30000;
const SW_WATCHDOG = "cvgen-sweep-watchdog";
const SW_SCHEDULE_HOURS = [8, 10, 12, 15, 17];
const SW_SCHEDULE_PREFIX = "cvgen-saved-search-";
const PAGE_SIZE = { linkedin: 25, indeed: 10, occ: 1 };

let swRunning = false;

const swSleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function swState() {
  return (await chrome.storage.local.get(SW_KEY))[SW_KEY] || null;
}

async function swSave(state) {
  await chrome.storage.local.set({ [SW_KEY]: state });
}

function swSite(url) {
  const h = new URL(url).hostname.replace(/^www\./, "");
  if (h.endsWith("linkedin.com")) return "linkedin";
  if (h.endsWith("indeed.com")) return "indeed";
  if (h.endsWith("occ.com.mx")) return "occ";
  return "";
}

// URL de la página N (0 = la primera) de una búsqueda.
function swPageUrl(searchUrl, page) {
  const u = new URL(searchUrl);
  const site = swSite(searchUrl);
  ["currentJobId", "vjk", "jk"].forEach((k) => u.searchParams.delete(k));
  if (site === "linkedin") u.searchParams.set("start", String(page * PAGE_SIZE.linkedin));
  else if (site === "indeed") u.searchParams.set("start", String(page * PAGE_SIZE.indeed));
  else if (site === "occ") u.searchParams.set("page", String(page + 1));
  return u.toString();
}

async function swNotify(id, title, message, sticky = false) {
  try {
    await chrome.notifications.create(id, { type: "basic", iconUrl: "icon48.png", title, message, priority: 2,
      requireInteraction: sticky, silent: false });
  } catch {
    /* ignore */
  }
}

async function swPost(path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "omit",
    body: JSON.stringify(body),
  });
  const payload = await res.json().catch(() => ({}));
  return { ok: res.ok, ...payload };
}

// Espera a que la pestaña termine de cargar.
function swWaitLoad(tabId) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      chrome.tabs.onUpdated.removeListener(onUpd);
      clearTimeout(timer);
      resolve(ok);
    };
    const onUpd = (id, info) => {
      if (id === tabId && info.status === "complete") finish(true);
    };
    const timer = setTimeout(() => finish(false), SW_LOAD_TIMEOUT_MS);
    chrome.tabs.onUpdated.addListener(onUpd);
    chrome.tabs.get(tabId).then((t) => t.status === "complete" && finish(true)).catch(() => finish(false));
  });
}

async function swGo(state, url) {
  await chrome.tabs.update(state.tabId, { url });
  await swSleep(800);
  await swWaitLoad(state.tabId);
}

// Pregunta al content script de la pestaña de fondo. Cada intento tiene límite de tiempo: si Chrome
// congeló la pestaña, el mensaje podría no responder nunca.
async function swAsk(tabId, msg, tries = 12) {
  for (let i = 0; i < tries; i += 1) {
    try {
      const r = await Promise.race([chrome.tabs.sendMessage(tabId, msg), swSleep(5000).then(() => null)]);
      if (r) return r;
    } catch {
      /* el content script aún no está */
    }
    await swSleep(1000);
  }
  return null;
}

// Las esperas viven aquí (el service worker no se frena); la pestaña solo responde al instante.
async function swScan(tabId) {
  let r = null;
  for (let i = 0; i < 12; i += 1) {
    r = await swAsk(tabId, { type: "CVGEN_SW_SCAN_ONCE" }, 3);
    if (r && (r.blocked || (r.jobs && r.jobs.length))) break;
    await swSleep(800);
  }
  if (!r || r.blocked || !(r.jobs && r.jobs.length)) return r || { jobs: [] };
  for (let i = 0; i < 8; i += 1) {
    await swAsk(tabId, { type: "CVGEN_SW_SCROLL" }, 1);
    await swSleep(600);
  }
  return (await swAsk(tabId, { type: "CVGEN_SW_SCAN_ONCE" }, 3)) || r;
}

async function swRead(tabId) {
  for (let i = 0; i < 16; i += 1) {
    const r = await swAsk(tabId, { type: "CVGEN_SW_READ_ONCE" }, 2);
    if (r && (r.blocked || r.ok)) return r;
    await swSleep(800);
  }
  return { ok: false };
}

async function swTabAlive(state) {
  try {
    await chrome.tabs.get(state.tabId);
    return true;
  } catch {
    return false;
  }
}

// ------------------------------------------------------------------ captcha: te llama y sigue sola

async function swNeedHuman(state, reason) {
  state.blocked = reason;
  await swSave(state);
  try {
    const [prev] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (prev && prev.id !== state.tabId) {
      state.returnTabId = prev.id;
      await swSave(state);
    }
    const tab = await chrome.tabs.get(state.tabId);
    await chrome.tabs.update(state.tabId, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
  } catch {
    /* ignore */
  }
  await swNotify("cvgen-sweep-captcha", "CV Generator te necesita",
    `${reason}. Clic aquí para ir a la pestaña. Al resolverlo, la búsqueda sigue sola.`, true);
  // Espera a que lo resuelvas o a que pulses «Saltar y continuar» en la web (revisa cada 3 s, hasta 15 min).
  for (let i = 0; i < 300; i += 1) {
    await swSleep(3000);
    const cur = await swState();
    if (!cur || !cur.active) return false;
    if (!(await swTabAlive(cur))) return false;
    if (cur.forceResume) {
      if (cur.forceResume === "skip") swApplySkip(cur);
      cur.forceResume = "";
      cur.blocked = "";
      await swSave(cur);
      await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
      return true;
    }
    const r = await swAsk(cur.tabId, { type: "CVGEN_SW_BLOCKED" }, 1);
    if (r && !r.blocked) {
      await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
      cur.blocked = "";
      await swSave(cur);
      if (cur.returnTabId) {
        try {
          const back = await chrome.tabs.get(cur.returnTabId);
          await chrome.tabs.update(back.id, { active: true });
          await chrome.windows.update(back.windowId, { focused: true });
        } catch {
          /* la pestaña ya no existe */
        }
      }
      return true;
    }
  }
  await bgSweepStop("Búsqueda detenida: nadie resolvió la verificación en 15 min");
  return false;
}

// «Saltar y continuar»: deja la vacante (o la página de resultados) donde se atoró y sigue.
function swApplySkip(state) {
  const c = state.current;
  if (!c) return;
  if (!c.jobs) {
    c.jobs = [];
    c.pagesLeft = 0;
  } else {
    c.idx += 1;
  }
}

async function swFocusTab() {
  const s = await swState();
  if (!s) return false;
  try {
    const tab = await chrome.tabs.get(s.tabId);
    await chrome.tabs.update(tab.id, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
    return true;
  } catch {
    return false;
  }
}

chrome.notifications.onClicked.addListener((id) => {
  if (id === "cvgen-sweep-captcha") void swFocusTab();
});

// ------------------------------------------------------------------ motor

async function bgSweepStart(searches, opts = {}) {
  const cur = await swState();
  if (cur && cur.active) {
    cur.queue.push(...searches);
    cur.total += searches.length;
    swCountGroups(cur, searches);
    await swSave(cur);
    return { ok: true, message: "Se agregó a la búsqueda que ya está corriendo." };
  }
  const tab = await chrome.tabs.create({ url: "about:blank", active: false });
  const state = {
    active: true,
    tabId: tab.id,
    trigger: opts.trigger || "manual",
    queue: searches.map((s) => ({ ...s })),
    total: searches.length,
    current: null,
    sweepId: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
    visited: [],
    blocked: "",
    stats: { seen: 0, sent: 0, already: 0, failed: 0 },
    started: Date.now(),
    groups: [],
  };
  swCountGroups(state, searches);
  await swSave(state);
  await chrome.alarms.create(SW_WATCHDOG, { periodInMinutes: 1 });
  void bgSweepLoop();
  return { ok: true, message: "Buscando en segundo plano. Te aviso solo si hay un captcha." };
}

// ------------------------------------------------------------------ progreso

// Una entrada por búsqueda guardada: cuántos términos tiene y cuántos ya terminó.
function swCountGroups(state, searches) {
  state.groups = state.groups || [];
  for (const s of searches) {
    const id = s.group || s.url;
    let g = state.groups.find((x) => x.id === id);
    if (!g) {
      g = { id, label: s.groupLabel || s.label || "", site: swSite(s.url), total: 0, done: 0 };
      state.groups.push(g);
    }
    g.total += 1;
    s.group = id;
  }
}

// Qué tanto lleva el término actual (0 a 1): páginas completas + vacantes leídas de la página en curso.
function swCurrentFraction(c) {
  if (!c) return 0;
  const pages = Math.max(1, c.pagesTotal || c.pagesLeft || 1);
  const inPage = c.jobs && c.jobs.length ? Math.min(1, c.idx / c.jobs.length) : 0;
  return Math.min(0.99, (c.page + inPage) / pages);
}

function swProgress(s) {
  if (!s) return null;
  const c = s.current;
  const frac = swCurrentFraction(c);
  const doneTerms = s.total - s.queue.length - (c ? 1 : 0);
  const groups = (s.groups || []).map((g) => {
    const running = Boolean(c && c.group === g.id);
    const units = g.done + (running ? frac : 0);
    return { id: g.id, label: g.label, site: g.site, total: g.total, done: g.done, running,
      pct: g.total ? Math.round((units / g.total) * 100) : 0 };
  });
  return {
    pct: s.total ? Math.round(((doneTerms + frac) / s.total) * 100) : 0,
    doneTerms, totalTerms: s.total, groups,
    current: c ? { label: c.label, group: c.group || "", page: c.page + 1, pages: c.pagesTotal || 1,
      job: c.jobs ? Math.min(c.idx + 1, c.jobs.length) : 0, jobs: c.jobs ? c.jobs.length : null } : null,
    elapsedMs: Date.now() - (s.started || Date.now()),
  };
}

async function bgSweepStop(reason) {
  const state = await swState();
  await chrome.storage.local.remove(SW_KEY);
  await chrome.alarms.clear(SW_WATCHDOG);
  if (!state) return;
  await swPost("/v1/discovery/sweep/finish", { sweep_id: state.sweepId }).catch(() => null);
  try {
    await chrome.tabs.remove(state.tabId);
  } catch {
    /* ya estaba cerrada */
  }
  const s = state.stats;
  await swNotify(
    "cvgen-sweep-done",
    reason || "Búsqueda terminada",
    `${s.seen} vacantes revisadas · ${s.sent} nuevas a evaluar · ${s.already} ya vistas. Las aprobadas van a la cola de CVs.`,
  );
}

async function bgSweepLoop() {
  if (swRunning) return;
  swRunning = true;
  try {
    for (;;) {
      let state = await swState();
      if (!state || !state.active) break;
      if (!(await swTabAlive(state))) {
        await bgSweepStop("Búsqueda detenida (cerraste su pestaña)");
        break;
      }
      // Siguiente búsqueda de la cola.
      if (!state.current) {
        const next = state.queue.shift();
        if (!next) {
          await bgSweepStop("Búsqueda terminada");
          break;
        }
        state.current = {
          site: swSite(next.url),
          searchUrl: next.url,
          label: next.label || "",
          pagesLeft: Number(next.pages || 2),
          pagesTotal: Number(next.pages || 2),
          group: next.group || next.url,
          page: 0,
          jobs: null,
          idx: 0,
          seen: 0,
          n: state.total - state.queue.length,
        };
        await swSave(state);
      }
      const c = state.current;
      // Juntar los enlaces de la página de resultados.
      if (!c.jobs) {
        await swGo(state, swPageUrl(c.searchUrl, c.page));
        const scan = await swScan(state.tabId);
        if (scan && scan.blocked) {
          if (!(await swNeedHuman(state, scan.blocked))) break;
          continue; // vuelve a escanear ya resuelto
        }
        const listed = ((scan && scan.jobs) || []).filter((u) => !state.visited.includes(u));
        if (!(scan && scan.jobs && scan.jobs.length)) c.pagesLeft = 0; // no hay más resultados
        // Solo se abren las que no se han visto (en recorridos anteriores ni en este).
        const known = listed.length
          ? await swPost("/v1/discovery/sweep/known", { sweep_id: state.sweepId, site: c.site, search_url: c.searchUrl, urls: listed }).catch(() => null)
          : { new: [] };
        if (known === null) {
          await swNotify("cvgen-sweep-offline", "Búsqueda en pausa", "El backend (:8000) no responde. Prende run-all.sh; reintento en 1 min.");
          break;
        }
        c.jobs = known.new || listed;
        c.idx = 0;
        await swSave(state);
      }
      // Leer la siguiente vacante.
      if (c.idx < c.jobs.length) {
        const jobUrl = c.jobs[c.idx];
        await swGo(state, jobUrl);
        const read = await swRead(state.tabId);
        state = (await swState()) || state;
        if (!state.active) break;
        if (read && read.blocked) {
          if (!(await swNeedHuman(state, read.blocked))) break;
          continue; // reintenta la misma vacante
        }
        const cc = state.current;
        cc.idx += 1;
        cc.seen += 1;
        state.stats.seen += 1;
        if (read && read.ok) {
          state.visited.push(jobUrl);
          const r = await swPost("/v1/discovery/sweep/item", {
            sweep_id: state.sweepId,
            site: cc.site,
            search_url: cc.searchUrl,
            vacancy_text: read.text,
            vacancy_url: jobUrl,
          }).catch(() => ({ offline: true }));
          if (r.offline) {
            await swSave(state);
            await swNotify("cvgen-sweep-offline", "Búsqueda en pausa", "El backend (:8000) no responde. Prende run-all.sh; reintento en 1 min.");
            break; // el watchdog la retoma
          }
          if (r.status === "accepted") state.stats.sent += 1;
          else if (r.status === "seen") state.stats.already += 1;
          else state.stats.failed += 1;
        } else {
          state.stats.failed += 1;
        }
        await swSave(state);
        await swSleep(SW_PAUSE_MS);
        continue;
      }
      // Página terminada: la siguiente o cerrar esta búsqueda.
      c.pagesLeft -= 1;
      if (c.pagesLeft > 0) {
        c.page += 1;
        c.jobs = null;
      } else {
        const g = (state.groups || []).find((x) => x.id === c.group);
        if (g) g.done += 1;
        state.current = null; // siguiente término; el recorrido se cierra al final con un solo registro
      }
      await swSave(state);
    }
  } finally {
    swRunning = false;
  }
}

// ------------------------------------------------------------------ búsquedas guardadas (automáticas)

async function swScheduleSaved() {
  for (const h of SW_SCHEDULE_HOURS) {
    const when = new Date();
    when.setHours(h, 5, 0, 0); // 5 min después de la búsqueda del backend
    if (when.getTime() <= Date.now()) when.setDate(when.getDate() + 1);
    await chrome.alarms.create(`${SW_SCHEDULE_PREFIX}${h}`, { when: when.getTime() });
  }
}

async function swRunSaved(trigger = "programada") {
  let saved = [];
  try {
    // Cada búsqueda guardada × cada término de búsqueda (lo arma el backend).
    const res = await fetch(`${API_BASE}/v1/discovery/saved-searches/runnable`, { credentials: "omit" });
    saved = (await res.json()).items || [];
  } catch {
    return { ok: false, message: "No hay conexión con el backend (:8000)." };
  }
  const searches = saved.map((s) => ({ url: s.url, label: s.label, pages: s.pages || 1, group: s.group || s.url,
    groupLabel: s.group_label || s.label }));
  if (!searches.length) return { ok: false, message: "No hay búsquedas guardadas." };
  const r = await bgSweepStart(searches, { trigger });
  return { ...r, searches: searches.length };
}

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (!alarm?.name) return;
  if (alarm.name === SW_WATCHDOG) {
    // Retoma si el service worker se durmió (también si se durmió esperando un captcha ya resuelto).
    const state = await swState();
    if (!state || !state.active || swRunning) return;
    if (state.blocked) {
      const r = await swAsk(state.tabId, { type: "CVGEN_SW_BLOCKED" }, 1);
      if (!r || r.blocked) return;
      state.blocked = "";
      await swSave(state);
    }
    void bgSweepLoop();
    return;
  }
  if (alarm.name.startsWith(SW_SCHEDULE_PREFIX)) {
    await swRunSaved();
    await swScheduleSaved();
  }
});

// Si el recorrido quedó a medias (recargaste la extensión, se reinició Chrome o el service worker se
// durmió), se retoma solo.
async function swResume() {
  const state = await swState();
  if (!state || !state.active) return;
  await chrome.alarms.create(SW_WATCHDOG, { periodInMinutes: 1 });
  if (!state.blocked) void bgSweepLoop();
}

chrome.runtime.onInstalled.addListener(() => {
  void swScheduleSaved();
  void swResume();
});
chrome.runtime.onStartup.addListener(() => {
  void swScheduleSaved();
  void swResume();
});
void swScheduleSaved();
void swResume();

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === "CVGEN_BG_SWEEP_START") {
    (async () => {
      const group = { group: msg.url, groupLabel: msg.label || "Búsqueda de esta página" };
      let searches = [{ url: msg.url, label: msg.label || "", pages: msg.pages || 1, ...group }];
      if (msg.allTerms) {
        try {
          const r = await swPost("/v1/discovery/expand", { url: msg.url, pages: msg.pages || 1 });
          if (r.items && r.items.length) searches = r.items.map((it) => ({ ...it, ...group }));
        } catch {
          return { ok: false, message: "No hay conexión con el backend (:8000)" };
        }
      }
      return bgSweepStart(searches, { trigger: "manual" });
    })()
      .then(sendResponse)
      .catch((e) => sendResponse({ ok: false, message: String(e) }));
    return true;
  }
  if (msg.type === "CVGEN_RUN_SAVED") {
    swRunSaved("manual")
      .then(sendResponse)
      .catch((e) => sendResponse({ ok: false, message: String(e) }));
    return true;
  }
  if (msg.type === "CVGEN_FOCUS_SWEEP_TAB") {
    swFocusTab().then((ok) => sendResponse({ ok }));
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_SKIP") {
    swState().then(async (s) => {
      if (s && s.active) {
        if (swRunning) {
          s.forceResume = "skip"; // la espera de swNeedHuman lo toma en ≤3 s
          await swSave(s);
        } else {
          // el service worker se durmió durante la pausa: se aplica aquí y se retoma
          swApplySkip(s);
          s.blocked = "";
          s.forceResume = "";
          await swSave(s);
          await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
          void bgSweepLoop();
        }
      }
      sendResponse({ ok: true });
    });
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_STOP") {
    bgSweepStop("Búsqueda detenida").then(() => sendResponse({ ok: true }));
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_STATUS") {
    swState().then((s) => sendResponse({ active: Boolean(s && s.active), stats: s && s.stats, blocked: s && s.blocked,
      current: s && s.current ? { label: s.current.label, n: s.current.n, total: s.total } : null,
      progress: s && s.active ? swProgress(s) : null,
      isSweepTab: Boolean(s && sender.tab && sender.tab.id === s.tabId) }));
    return true;
  }
  if (msg.type === "CVGEN_SAVE_SEARCH") {
    swPost("/v1/discovery/saved-searches", { url: msg.url, label: msg.label || "", pages: msg.pages || 1, expand: msg.allTerms !== false })
      .then(sendResponse)
      .catch(() => sendResponse({ ok: false, message: "No hay conexión con el backend (:8000)" }));
    return true;
  }
});
