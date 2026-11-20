/* global chrome, API_BASE */
// Recorrido silencioso: corre en pestañas de FONDO (no la tuya), una por sitio (LinkedIn, Indeed,
// OCC) y en paralelo; cada sitio conserva su propio ritmo. Abre la búsqueda, junta los enlaces de
// las vacantes, abre cada una en esa misma pestaña, la lee y la manda al backend.
// Solo te necesita si sale un captcha/login: entonces trae esa pestaña al frente y te avisa; en
// cuanto lo resuelves sigue sola y te regresa a la pestaña donde estabas.
// Ritmo fijo y tranquilo; no intenta esconderse ni evadir nada.

const SW_KEY = "cvgenBgSweep";
const SW_PAUSE_MS = 1500; // entre vacantes del mismo sitio
const SW_GUEST_PAUSE_MS = 700; // LinkedIn leída desde su ficha ligera (sin cargar la página)
// Red de seguridad: un sitio no puede ocupar más de esto por recorrido; lo que falte se deja para el
// siguiente (las vacantes nuevas siguen ahí y las ya vistas no se repiten).
const SW_LANE_BUDGET_MS = 45 * 60 * 1000;
// Máximo de vacantes que se abren por página de resultados (las más relevantes van primero).
const SW_MAX_OPEN_PER_PAGE = 15;
const SW_LOAD_TIMEOUT_MS = 30000;
const SW_WATCHDOG = "cvgen-sweep-watchdog";
const SW_SCHEDULE_HOURS = [8, 10, 12, 15, 17];
const SW_SCHEDULE_PREFIX = "cvgen-saved-search-";
const PAGE_SIZE = { linkedin: 25, indeed: 10, occ: 1 };

const swRunningLanes = new Set(); // sitios cuyo ciclo corre en este service worker

// Las dos (o tres) pestañas escriben el mismo estado: cada cambio pasa por esta fila para que no se
// pisen. `fn` modifica el estado en sitio y no debe esperar nada largo.
let swLock = Promise.resolve();
function swUpdate(fn) {
  const run = swLock.then(async () => {
    const s = swMigrate(await swState());
    if (!s || !s.active) return null;
    const out = fn(s);
    await chrome.storage.local.set({ [SW_KEY]: s });
    return out === undefined ? s : out;
  });
  swLock = run.catch(() => null);
  return run;
}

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

// Inicio de Indeed («Empleos para ti»): recomendaciones personalizadas, sin términos ni paginación.
function swIsIndeedHome(url) {
  try {
    const u = new URL(url);
    return u.hostname.endsWith("indeed.com") && u.pathname === "/";
  } catch {
    return false;
  }
}

// URL de la página N (0 = la primera) de una búsqueda.
function swPageUrl(searchUrl, page) {
  const u = new URL(searchUrl);
  if (swIsIndeedHome(searchUrl)) return `${u.origin}/`; // las páginas extra se piden con «Mostrar más empleos»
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

async function swGo(tabId, url) {
  await chrome.tabs.update(tabId, { url });
  await swSleep(500);
  await swWaitLoad(tabId);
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
// Indeed y OCC muestran toda la página de resultados de una vez: no hace falta desplazarse. LinkedIn
// carga la lista conforme bajas: se desplaza hasta que deja de aparecer algo nuevo.
async function swScan(tabId, site, more = 0) {
  let r = null;
  for (let i = 0; i < 12; i += 1) {
    r = await swAsk(tabId, { type: "CVGEN_SW_SCAN_ONCE" }, 3);
    if (r && (r.blocked || (r.jobs && r.jobs.length))) break;
    await swSleep(700);
  }
  if (!r || r.blocked || !(r.jobs && r.jobs.length)) return r || { jobs: [] };
  // Inicio de Indeed: la página N son N clics en «Mostrar más empleos» (las ya leídas se saltan).
  for (let i = 0; i < more; i += 1) {
    const m = await swAsk(tabId, { type: "CVGEN_SW_MORE" }, 1);
    if (!m || !m.clicked) break;
    let grew = false;
    for (let k = 0; k < 10 && !grew; k += 1) {
      await swSleep(700);
      const n = await swAsk(tabId, { type: "CVGEN_SW_SCAN_ONCE" }, 1);
      if (n && n.jobs && n.jobs.length > r.jobs.length) {
        r = n;
        grew = true;
      }
    }
    if (!grew) break;
  }
  if (site !== "linkedin") return r;
  let best = r;
  let still = 0;
  for (let i = 0; i < 10 && still < 2; i += 1) {
    await swAsk(tabId, { type: "CVGEN_SW_SCROLL" }, 1);
    await swSleep(450);
    const n = await swAsk(tabId, { type: "CVGEN_SW_SCAN_ONCE" }, 1);
    if (n && n.jobs && n.jobs.length > best.jobs.length) {
      best = n;
      still = 0;
    } else {
      still += 1;
    }
  }
  return best;
}

async function swRead(tabId) {
  for (let i = 0; i < 16; i += 1) {
    const r = await swAsk(tabId, { type: "CVGEN_SW_READ_ONCE" }, 2);
    if (r && (r.blocked || r.ok)) return r;
    await swSleep(800);
  }
  return { ok: false };
}

// ------------------------------------------------------------------ carriles (una pestaña por sitio)

function swLaneKey(url) {
  return swSite(url) || "otro";
}

function swLanes(s) {
  return Object.entries((s && s.lanes) || {});
}

// Un recorrido de una versión anterior (una sola pestaña) se convierte en un carril.
function swMigrate(s) {
  if (!s || s.lanes) return s;
  const first = (s.current && s.current.searchUrl) || (s.queue && s.queue[0] && s.queue[0].url) || "";
  s.lanes = { [swLaneKey(first || "https://linkedin.com")]: { tabId: s.tabId, queue: s.queue || [], current: s.current || null,
    blocked: s.blocked || "", returnTabId: s.returnTabId || null, forceResume: "", finished: false } };
  delete s.tabId;
  delete s.queue;
  delete s.current;
  return s;
}

async function swTabExists(tabId) {
  try {
    await chrome.tabs.get(tabId);
    return true;
  } catch {
    return false;
  }
}

function swBlockedLane(s) {
  return swLanes(s).find(([, l]) => l.blocked && !l.finished) || null;
}

// ------------------------------------------------------------------ captcha: te llama y sigue sola

async function swFocus(tabId) {
  const tab = await chrome.tabs.get(tabId);
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(tab.windowId, { focused: true });
}

async function swNeedHuman(key, reason) {
  let tabId = null;
  await swUpdate((s) => {
    const l = s.lanes[key];
    l.blocked = reason;
    tabId = l.tabId;
  });
  try {
    const [prev] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (prev && prev.id !== tabId) await swUpdate((s) => { s.lanes[key].returnTabId = prev.id; });
    await swFocus(tabId);
  } catch {
    /* ignore */
  }
  await swNotify("cvgen-sweep-captcha", "CV Generator te necesita",
    `${reason}. Clic aquí para ir a la pestaña. Al resolverlo, la búsqueda sigue sola (los otros sitios siguen mientras).`, true);
  // Espera a que lo resuelvas o a que pulses «Saltar y continuar» en la web (revisa cada 3 s, hasta 15 min).
  for (let i = 0; i < 300; i += 1) {
    await swSleep(3000);
    const cur = await swState();
    if (!cur || !cur.active || !cur.lanes || !cur.lanes[key]) return false;
    const lane = cur.lanes[key];
    if (!(await swTabExists(lane.tabId))) return false;
    if (lane.forceResume) {
      await swUpdate((s) => {
        const l = s.lanes[key];
        if (l.forceResume === "skip") swApplySkip(l);
        l.forceResume = "";
        l.blocked = "";
      });
      if (!swBlockedLane(await swState())) await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
      return true;
    }
    const r = await swAsk(lane.tabId, { type: "CVGEN_SW_BLOCKED" }, 1);
    if (r && !r.blocked) {
      const back = lane.returnTabId;
      await swUpdate((s) => {
        s.lanes[key].blocked = "";
        s.lanes[key].returnTabId = null;
      });
      if (!swBlockedLane(await swState())) await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
      if (back) await swFocus(back).catch(() => null);
      return true;
    }
  }
  // Nadie lo resolvió: ese sitio se deja; los demás terminan normalmente.
  await swUpdate((s) => {
    const l = s.lanes[key];
    l.blocked = "";
    l.finished = true;
    l.current = null;
    l.queue = [];
  });
  await swNotify("cvgen-sweep-gaveup", "Se saltó un sitio", "Nadie resolvió la verificación en 15 min; ese sitio se omitió en esta búsqueda.");
  await swMaybeFinish();
  return false;
}

// «Saltar y continuar»: deja la vacante (o la página de resultados) donde se atoró y sigue.
function swApplySkip(lane) {
  const c = lane.current;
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
  if (!s || !s.lanes) return false;
  const blocked = swBlockedLane(s);
  const lanes = blocked ? [blocked] : swLanes(s).filter(([, l]) => !l.finished);
  for (const [, l] of lanes) {
    try {
      await swFocus(l.tabId);
      return true;
    } catch {
      /* esa pestaña ya no existe */
    }
  }
  return false;
}

chrome.notifications.onClicked.addListener((id) => {
  if (id === "cvgen-sweep-captcha") void swFocusTab();
});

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

// Qué tanto lleva un término (0 a 1): páginas completas + vacantes leídas de la página en curso.
function swCurrentFraction(c) {
  if (!c) return 0;
  const pages = Math.max(1, c.pagesTotal || c.pagesLeft || 1);
  const inPage = c.jobs && c.jobs.length ? Math.min(1, c.idx / c.jobs.length) : 0;
  return Math.min(0.99, (c.page + inPage) / pages);
}

function swProgress(s) {
  if (!s || !s.lanes) return null;
  const currents = swLanes(s).map(([, l]) => l.current).filter(Boolean);
  const queued = swLanes(s).reduce((n, [, l]) => n + (l.queue || []).length, 0);
  const doneTerms = Math.max(0, s.total - queued - currents.length);
  const frac = currents.reduce((n, c) => n + swCurrentFraction(c), 0);
  const groups = (s.groups || []).map((g) => {
    const mine = currents.filter((c) => c.group === g.id);
    const units = g.done + mine.reduce((n, c) => n + swCurrentFraction(c), 0);
    return { id: g.id, label: g.label, site: g.site, total: g.total, done: g.done, running: mine.length > 0,
      pct: g.total ? Math.round((units / g.total) * 100) : 0 };
  });
  const lanes = swLanes(s).map(([key, l]) => {
    const c = l.current;
    return { site: key, finished: Boolean(l.finished), timedOut: l.timedOut || 0, blocked: l.blocked || "", left: (l.queue || []).length,
      label: c ? c.label : "", group: c ? c.group || "" : "", page: c ? c.page + 1 : 0, pages: c ? c.pagesTotal || 1 : 0,
      job: c && c.jobs ? Math.min(c.idx + 1, c.jobs.length) : 0, jobs: c ? (c.jobs ? c.jobs.length : null) : 0 };
  });
  const first = lanes.find((l) => l.label && !l.finished);
  return {
    pct: s.total ? Math.round(((doneTerms + frac) / s.total) * 100) : 0,
    doneTerms, totalTerms: s.total, groups, lanes,
    current: first ? { label: first.label, group: first.group, page: first.page, pages: first.pages, job: first.job,
      jobs: first.jobs } : null,
    elapsedMs: Date.now() - (s.started || Date.now()),
  };
}

// ------------------------------------------------------------------ motor

async function swOpenLane(state, key) {
  const tab = await chrome.tabs.create({ url: "about:blank", active: false });
  state.lanes[key] = { tabId: tab.id, queue: [], current: null, blocked: "", returnTabId: null, forceResume: "",
    finished: false, opened: Date.now() };
}

async function bgSweepStart(searches, opts = {}) {
  const cur = swMigrate(await swState());
  const byLane = {};
  for (const s of searches) (byLane[swLaneKey(s.url)] = byLane[swLaneKey(s.url)] || []).push({ ...s });
  if (cur && cur.active) {
    const newLanes = [];
    for (const key of Object.keys(byLane)) {
      if (!cur.lanes[key] || cur.lanes[key].finished || !(await swTabExists(cur.lanes[key].tabId))) {
        await swOpenLane(cur, key);
        newLanes.push(key);
      }
    }
    await swUpdate((s) => {
      for (const [key, items] of Object.entries(byLane)) {
        if (newLanes.includes(key)) s.lanes[key] = cur.lanes[key];
        s.lanes[key].queue.push(...items);
      }
      s.total += searches.length;
      swCountGroups(s, searches);
    });
    Object.keys(byLane).forEach((k) => void bgLaneLoop(k));
    return { ok: true, message: "Se agregó a la búsqueda que ya está corriendo." };
  }
  const state = {
    active: true,
    trigger: opts.trigger || "manual",
    lanes: {},
    total: searches.length,
    sweepId: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
    visited: [],
    stats: { seen: 0, sent: 0, already: 0, failed: 0 },
    started: Date.now(),
    groups: [],
  };
  for (const [key, items] of Object.entries(byLane)) {
    await swOpenLane(state, key);
    state.lanes[key].queue = items;
  }
  swCountGroups(state, searches);
  await swSave(state);
  await chrome.alarms.create(SW_WATCHDOG, { periodInMinutes: 1 });
  Object.keys(state.lanes).forEach((k) => void bgLaneLoop(k));
  const n = Object.keys(state.lanes).length;
  return { ok: true, message: `Buscando en segundo plano${n > 1 ? ` (${n} sitios a la vez)` : ""}. Te aviso solo si hay un captcha.` };
}

// Dos sitios pueden terminar casi al mismo tiempo: el cierre se hace una sola vez.
let swStopping = null;
function bgSweepStop(reason) {
  if (!swStopping) swStopping = swDoStop(reason).finally(() => { swStopping = null; });
  return swStopping;
}

async function swDoStop(reason) {
  await swLock;
  const state = swMigrate(await swState());
  await chrome.storage.local.remove(SW_KEY);
  await chrome.alarms.clear(SW_WATCHDOG);
  if (!state) return;
  await swPost("/v1/discovery/sweep/finish", { sweep_id: state.sweepId }).catch(() => null);
  for (const [, l] of swLanes(state)) {
    try {
      await chrome.tabs.remove(l.tabId);
    } catch {
      /* ya estaba cerrada */
    }
  }
  await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
  const s = state.stats;
  const mins = Math.max(1, Math.round((Date.now() - (state.started || Date.now())) / 60000));
  await swNotify(
    "cvgen-sweep-done",
    reason || "Búsqueda terminada",
    `${s.seen} vacantes revisadas · ${s.sent} nuevas a evaluar · ${s.already} ya vistas · ${mins} min. Las aprobadas van a la cola de CVs.`,
  );
}

// Cuando todos los sitios terminaron, se cierra el recorrido (un solo registro en Búsquedas).
async function swMaybeFinish() {
  const s = swMigrate(await swState());
  if (!s || !s.active) return;
  const lanes = swLanes(s);
  if (lanes.length && lanes.every(([, l]) => l.finished)) await bgSweepStop("Búsqueda terminada");
}

async function bgLaneLoop(key) {
  if (swRunningLanes.has(key)) return;
  swRunningLanes.add(key);
  try {
    for (;;) {
      const state = swMigrate(await swState());
      if (!state || !state.active) break;
      const lane = state.lanes[key];
      if (!lane || lane.finished || lane.blocked) break;
      if (!(await swTabExists(lane.tabId))) {
        await bgSweepStop("Búsqueda detenida (cerraste su pestaña)");
        break;
      }
      // Tope de tiempo por sitio: se cierra este sitio y los demás siguen.
      if (!lane.blocked && Date.now() - (lane.opened || state.started || Date.now()) > SW_LANE_BUDGET_MS) {
        const skipped = (lane.queue || []).length + (lane.current ? 1 : 0);
        await swUpdate((s) => {
          const l = s.lanes[key];
          l.finished = true;
          l.timedOut = skipped;
          l.current = null;
          l.queue = [];
        });
        await swNotify(`cvgen-sweep-budget-${key}`, "Se cortó un sitio por tiempo",
          `${key}: llevaba más de ${Math.round(SW_LANE_BUDGET_MS / 60000)} min; quedaron ${skipped} términos para la próxima búsqueda.`);
        await swMaybeFinish();
        break;
      }
      // Siguiente término de este sitio.
      if (!lane.current) {
        const empty = await swUpdate((s) => {
          const l = s.lanes[key];
          const next = l.queue.shift();
          if (!next) {
            l.finished = true;
            return true;
          }
          l.current = {
            site: swSite(next.url),
            searchUrl: next.url,
            label: next.label || "",
            pagesLeft: Number(next.pages || 1),
            pagesTotal: Number(next.pages || 1),
            group: next.group || next.url,
            page: 0,
            jobs: null,
            idx: 0,
            seen: 0,
          };
          return false;
        });
        if (empty === null) break;
        if (empty) {
          await swMaybeFinish();
          break;
        }
        continue;
      }
      const c = lane.current;
      // Juntar los enlaces de la página de resultados.
      if (!c.jobs) {
        await swGo(lane.tabId, swPageUrl(c.searchUrl, c.page));
        const scan = await swScan(lane.tabId, c.site, swIsIndeedHome(c.searchUrl) ? c.page : 0);
        if (scan && scan.blocked) {
          if (!(await swNeedHuman(key, scan.blocked))) break;
          continue; // vuelve a escanear ya resuelto
        }
        const all = (scan && scan.jobs) || [];
        const listed = all.filter((u) => !state.visited.includes(u));
        // Solo se abren las que no se han visto (en recorridos anteriores ni en este).
        const cards = ((scan && scan.cards) || []).filter((x) => listed.includes(x.url));
        const known = listed.length
          ? await swPost("/v1/discovery/sweep/known", { sweep_id: state.sweepId, site: c.site, search_url: c.searchUrl, urls: listed, cards }).catch(() => null)
          : { new: [] };
        if (known === null) {
          await swNotify("cvgen-sweep-offline", "Búsqueda en pausa", "El backend (:8000) no responde. Prende run-all.sh; reintento en 1 min.");
          break; // el watchdog la retoma
        }
        await swUpdate((s) => {
          const cc = s.lanes[key].current;
          if (!cc) return;
          if (!all.length) cc.pagesLeft = 0; // no hay más resultados
          cc.jobs = (known.new || listed).slice(0, SW_MAX_OPEN_PER_PAGE);
          cc.idx = 0;
        });
        continue;
      }
      // Leer la siguiente vacante.
      if (c.idx < c.jobs.length) {
        const jobUrl = c.jobs[c.idx];
        // LinkedIn: primero la ficha pública ligera (~0.3 s). Si LinkedIn la niega, se abre la página como antes.
        let read = null;
        let viaGuest = false;
        const liId = c.site === "linkedin" && !(lane.noGuestUntil > Date.now()) && (jobUrl.match(/\/jobs\/view\/(?:[^/?#]*-)?(\d{6,})/) || [])[1];
        if (liId) {
          const g = await swAsk(lane.tabId, { type: "CVGEN_SW_GUEST", id: liId }, 2);
          if (g && g.ok) {
            read = { ok: true, text: g.text };
            viaGuest = true;
          } else if (g && (g.status === 429 || g.status === 403 || g.status === 999)) {
            await swUpdate((s) => {
              s.lanes[key].noGuestUntil = Date.now() + 5 * 60 * 1000; // LinkedIn pidió frenar: 5 min abriendo la página
            });
          }
        }
        if (!read) {
          await swGo(lane.tabId, jobUrl);
          read = await swRead(lane.tabId);
        }
        if (read && read.blocked) {
          if (!(await swNeedHuman(key, read.blocked))) break;
          continue; // reintenta la misma vacante
        }
        let r = null;
        if (read && read.ok) {
          r = await swPost("/v1/discovery/sweep/item", {
            sweep_id: state.sweepId,
            site: c.site,
            search_url: c.searchUrl,
            vacancy_text: read.text,
            vacancy_url: jobUrl,
          }).catch(() => ({ offline: true }));
          if (r.offline) {
            await swNotify("cvgen-sweep-offline", "Búsqueda en pausa", "El backend (:8000) no responde. Prende run-all.sh; reintento en 1 min.");
            break; // el watchdog la retoma (y reintenta esta vacante)
          }
        }
        const alive = await swUpdate((s) => {
          const cc = s.lanes[key].current;
          if (!cc) return false;
          cc.idx += 1;
          cc.seen += 1;
          s.stats.seen += 1;
          if (read && read.ok) s.visited.push(jobUrl);
          if (r && r.status === "accepted") s.stats.sent += 1;
          else if (r && r.status === "seen") s.stats.already += 1;
          else s.stats.failed += 1;
          return true;
        });
        if (alive === null) break;
        await swSleep(viaGuest ? SW_GUEST_PAUSE_MS : SW_PAUSE_MS);
        continue;
      }
      // Página terminada: la siguiente o cerrar este término.
      await swUpdate((s) => {
        const l = s.lanes[key];
        const cc = l.current;
        if (!cc) return;
        cc.pagesLeft -= 1;
        if (cc.pagesLeft > 0) {
          cc.page += 1;
          cc.jobs = null;
        } else {
          const g = (s.groups || []).find((x) => x.id === cc.group);
          if (g) g.done += 1;
          l.current = null;
        }
      });
    }
  } finally {
    swRunningLanes.delete(key);
  }
}

// Arranca (o retoma) los carriles que no estén corriendo en este service worker.
async function swKick() {
  const state = await swUpdate(() => undefined); // guarda la conversión de un recorrido viejo, si hace falta
  if (!state || !state.lanes) return;
  for (const [key, l] of swLanes(state)) {
    if (l.finished || swRunningLanes.has(key)) continue;
    if (l.blocked) {
      // Se durmió el service worker durante el captcha: si ya se resolvió, sigue.
      const r = await swAsk(l.tabId, { type: "CVGEN_SW_BLOCKED" }, 1);
      if (!r || r.blocked) continue;
      await swUpdate((s) => { s.lanes[key].blocked = ""; });
    }
    void bgLaneLoop(key);
  }
  await swMaybeFinish();
}

// ------------------------------------------------------------------ búsquedas guardadas (automáticas)

const SW_LAST_RUN_KEY = "cvgenSavedLastRun";

function swIsWeekend(d) {
  return d.getDay() === 0 || d.getDay() === 6;
}

// Próximo día hábil (lunes a viernes) a las h:05.
function swNextWeekday(h, now = new Date()) {
  const when = new Date(now);
  when.setHours(h, 5, 0, 0);
  while (when.getTime() <= now.getTime() || swIsWeekend(when)) when.setDate(when.getDate() + 1);
  return when;
}

// LinkedIn filtra «publicadas en las últimas N horas» (f_TPR=r<segundos>). Si desde la última búsqueda
// pasó más tiempo (p. ej. el fin de semana), se amplía para cubrir el hueco. Máximo una semana.
function swWidenPostedWindow(url, gapSec) {
  const m = /([?&]f_TPR=r)(\d+)/.exec(url);
  if (!m || !(gapSec > Number(m[2]))) return url;
  const sec = Math.min(604800, Math.ceil(gapSec / 3600 + 1) * 3600);
  return url.replace(m[0], `${m[1]}${sec}`);
}

async function swScheduleSaved() {
  for (const h of SW_SCHEDULE_HOURS) {
    const when = swNextWeekday(h);
    await chrome.alarms.create(`${SW_SCHEDULE_PREFIX}${h}`, { when: when.getTime() });
  }
}

// group: id de una búsqueda guardada para correr solo esa (p. ej. reintentar la que falló).
async function swRunSaved(trigger = "programada", group = "") {
  let saved = [];
  try {
    // Cada búsqueda guardada × cada término de búsqueda (lo arma el backend).
    const res = await fetch(`${API_BASE}/v1/discovery/saved-searches/runnable`, { credentials: "omit" });
    saved = (await res.json()).items || [];
    if (group) saved = saved.filter((s) => (s.group || s.url) === group);
  } catch {
    return { ok: false, message: "No hay conexión con el backend (:8000)." };
  }
  let gapSec = 0;
  try {
    const last = (await chrome.storage.local.get(SW_LAST_RUN_KEY))[SW_LAST_RUN_KEY];
    if (last) gapSec = (Date.now() - last) / 1000;
  } catch {
    /* sin dato: se usa la ventana guardada */
  }
  const searches = saved.map((s) => ({ url: swWidenPostedWindow(s.url, gapSec), label: s.label, pages: s.pages || 1, group: s.group || s.url,
    groupLabel: s.group_label || s.label }));
  if (!searches.length) return { ok: false, message: group ? "Esa búsqueda guardada ya no existe." : "No hay búsquedas guardadas." };
  // Orden al azar: si un sitio se corta por tiempo, la próxima vez no se quedan siempre los mismos
  // términos sin revisar.
  for (let i = searches.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [searches[i], searches[j]] = [searches[j], searches[i]];
  }
  const r = await bgSweepStart(searches, { trigger });
  // Solo una corrida completa cuenta como «la última búsqueda» (la ventana del lunes depende de eso).
  if (r?.ok !== false && !group) await chrome.storage.local.set({ [SW_LAST_RUN_KEY]: Date.now() }).catch(() => undefined);
  return { ...r, searches: searches.length };
}

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (!alarm?.name) return;
  if (alarm.name === SW_WATCHDOG) {
    // Retoma si el service worker se durmió (también si se durmió esperando un captcha ya resuelto).
    await swKick();
    return;
  }
  if (alarm.name.startsWith(SW_SCHEDULE_PREFIX)) {
    // Solo lunes a viernes (por si una alarma vieja cae en fin de semana).
    if (!swIsWeekend(new Date())) await swRunSaved();
    await swScheduleSaved();
  }
});

// Si el recorrido quedó a medias (recargaste la extensión, se reinició Chrome o el service worker se
// durmió), se retoma solo.
async function swResume() {
  const state = await swState();
  if (!state || !state.active) return;
  await chrome.alarms.create(SW_WATCHDOG, { periodInMinutes: 1 });
  await swKick();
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
      if (msg.allTerms && !swIsIndeedHome(msg.url)) {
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
    swRunSaved("manual", msg.group ? String(msg.group) : "")
      .then(sendResponse)
      .catch((e) => sendResponse({ ok: false, message: String(e) }));
    return true;
  }
  if (msg.type === "CVGEN_FOCUS_SWEEP_TAB") {
    swFocusTab().then((ok) => sendResponse({ ok }));
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_SKIP") {
    (async () => {
      const s = swMigrate(await swState());
      if (s && s.active) {
        for (const [key, l] of swLanes(s)) {
          if (!l.blocked) continue;
          if (swRunningLanes.has(key)) {
            await swUpdate((x) => { x.lanes[key].forceResume = "skip"; }); // la espera de swNeedHuman lo toma en ≤3 s
          } else {
            // el service worker se durmió durante la pausa: se aplica aquí y se retoma
            await swUpdate((x) => {
              swApplySkip(x.lanes[key]);
              x.lanes[key].blocked = "";
              x.lanes[key].forceResume = "";
            });
            void bgLaneLoop(key);
          }
        }
        await chrome.notifications.clear("cvgen-sweep-captcha").catch(() => null);
      }
      return { ok: true };
    })().then(sendResponse);
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_STOP") {
    bgSweepStop("Búsqueda detenida").then(() => sendResponse({ ok: true }));
    return true;
  }
  if (msg.type === "CVGEN_BG_SWEEP_STATUS") {
    swState().then((raw) => {
      const s = swMigrate(raw);
      const active = Boolean(s && s.active);
      const myLane = s && sender.tab ? swLanes(s).find(([, l]) => l.tabId === sender.tab.id) : null;
      const blockedLane = s ? swBlockedLane(s) : null;
      const p = active ? swProgress(s) : null;
      sendResponse({
        active,
        stats: s && s.stats,
        // En la pestaña de un sitio: su propio captcha. En la web: el primero que esté pendiente.
        blocked: myLane ? myLane[1].blocked || "" : blockedLane ? `${blockedLane[1].blocked} (${blockedLane[0]})` : "",
        current: p && p.current ? { label: p.current.label, n: p.doneTerms + 1, total: p.totalTerms } : null,
        progress: p,
        isSweepTab: Boolean(myLane),
      });
    });
    return true;
  }
  if (msg.type === "CVGEN_SAVE_SEARCH") {
    swPost("/v1/discovery/saved-searches", { url: msg.url, label: msg.label || "", pages: msg.pages || 1, expand: msg.allTerms !== false })
      .then(sendResponse)
      .catch(() => sendResponse({ ok: false, message: "No hay conexión con el backend (:8000)" }));
    return true;
  }
});
