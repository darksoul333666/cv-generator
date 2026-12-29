/* global chrome */
// Panel «Buscar en segundo plano» en páginas de resultados de LinkedIn, Indeed y OCC, y las piezas
// que usa el motor de fondo (bg_sweep.js) dentro de su pestaña: juntar enlaces, leer la vacante y
// detectar captchas/logins. El recorrido NO usa tu pestaña: corre en una pestaña de fondo.
(function () {
  "use strict";

  if (window.__cvGenSweep) return;
  window.__cvGenSweep = true;

  const HOST_ID = "cvgen-sweep-host";

  const api = () => window.__cvGen;
  const site = () => (api() ? api().siteFromHost(location.hostname) : "generic");
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const SUPPORTED = ["linkedin", "indeed", "occ"];

  // ------------------------------------------------------------------ enlaces de la lista de resultados

  function jobUrls() {
    const s = site();
    const out = [];
    const add = (u) => u && !out.includes(u) && out.push(u);
    if (s === "linkedin") {
      document.querySelectorAll("[data-occludable-job-id], [data-job-id]").forEach((el) => {
        const id = el.getAttribute("data-occludable-job-id") || el.getAttribute("data-job-id") || "";
        if (/^\d{6,}$/.test(id)) add(`https://www.linkedin.com/jobs/view/${id}/`);
      });
      document.querySelectorAll('a[href*="/jobs/view/"]').forEach((a) => {
        const m = (a.getAttribute("href") || "").match(/\/jobs\/view\/(?:[^/?#]*-)?(\d{6,})/);
        if (m) add(`https://www.linkedin.com/jobs/view/${m[1]}/`);
      });
      // LinkedIn nuevo (/jobs/search-results/): cada tarjeta trae el id en
      // componentkey="job-card-component-ref-<id>" (sin enlaces /jobs/view/ ni data-job-id).
      document.querySelectorAll('[componentkey^="job-card-component-ref-"]').forEach((el) => {
        const m = (el.getAttribute("componentkey") || "").match(/(\d{6,})$/);
        if (m) add(`https://www.linkedin.com/jobs/view/${m[1]}/`);
      });
      // Respaldo: urns «jobPosting:…» o enlaces «currentJobId=…» dentro del HTML de la lista.
      const html = document.body ? document.body.innerHTML : "";
      for (const m of html.matchAll(/(?:jobPosting(?::|%3A)|currentJobId=|\/jobs\/view\/|job-card-component-ref-)(\d{9,12})/g)) {
        add(`https://www.linkedin.com/jobs/view/${m[1]}/`);
      }
    } else if (s === "indeed") {
      document.querySelectorAll("[data-jk]").forEach((el) => {
        const jk = el.getAttribute("data-jk") || "";
        if (/^[0-9a-f]{12,20}$/.test(jk)) add(`${location.origin}/viewjob?jk=${jk}`);
      });
    } else if (s === "occ") {
      document.querySelectorAll('a[href*="/empleo/oferta/"]').forEach((a) => {
        try {
          const u = new URL(a.getAttribute("href"), location.origin);
          u.search = "";
          u.hash = "";
          add(u.toString());
        } catch {
          /* ignore */
        }
      });
    }
    return out;
  }

  // Título y empresa de cada tarjeta de la lista: el backend descarta sin abrir los títulos fuera de tu
  // perfil y las repetidas (misma vacante publicada con otro enlace).
  function lines(el) {
    return String((el && (el.innerText || el.textContent)) || "")
      .split("\n").map((l) => l.trim()).filter((l) => l && l.length > 1);
  }

  function jobCards() {
    const s = site();
    const out = [];
    if (s === "linkedin") {
      document.querySelectorAll('[role="button"][componentkey^="job-card-component-ref-"], [data-occludable-job-id], [data-job-id]').forEach((el) => {
        const id = ((el.getAttribute("componentkey") || "").match(/(\d{6,})$/) || [])[1] ||
          el.getAttribute("data-occludable-job-id") || el.getAttribute("data-job-id");
        if (!id || !/^\d{6,}$/.test(id)) return;
        // El título viene repetido (visible + accesible) y a veces con «(Empleo verificado)».
        const ls = [];
        for (const l of lines(el)) {
          const t = l.replace(/\s*\((?:empleo )?verificad[oa]\)|\s*\(verified(?: job)?\)/gi, "").trim();
          if (t && !ls.includes(t) && !/^(promocionad[oa]|promoted|verificad[oa]|verified)$/i.test(t)) ls.push(t);
        }
        out.push({ url: `https://www.linkedin.com/jobs/view/${id}/`, title: ls[0] || "", company: ls[1] || "" });
      });
    } else if (s === "indeed") {
      document.querySelectorAll("[data-jk]").forEach((el) => {
        const jk = el.getAttribute("data-jk") || "";
        if (!/^[0-9a-f]{12,20}$/.test(jk)) return;
        const card = el.closest("li, .job_seen_beacon, .cardOutline, td") || el;
        const t = card.querySelector('h2 span[title], [id^="jobTitle-"], h2 a span, h2');
        const c = card.querySelector('[data-testid="company-name"], .companyName');
        out.push({ url: `${location.origin}/viewjob?jk=${jk}`, title: t ? (t.getAttribute("title") || t.innerText).trim() : "",
          company: c ? c.innerText.trim() : "" });
      });
    }
    const seen = new Set();
    return out.filter((c) => !seen.has(c.url) && seen.add(c.url));
  }

  // Página de resultados de búsqueda (aunque todavía no carguen las tarjetas).
  function isSearchPage() {
    const p = location.pathname;
    const s = site();
    if (s === "linkedin") return /^\/jobs\/(search|search-results|collections)/.test(p);
    // El inicio de Indeed también cuenta: son las recomendaciones «Empleos para ti».
    if (s === "indeed") return p === "/" || /^\/(jobs|q-|empleos)/.test(p) || new URLSearchParams(location.search).has("q");
    if (s === "occ") return /^\/empleos\//.test(p);
    return false;
  }

  // ------------------------------------------------------------------ captcha / login / verificación

  // Cloudflare (Indeed): «Verificación adicional requerida», «Un momento…», «ID de Ray» y el checkbox
  // de Turnstile, que vive en un shadow DOM cerrado (el iframe no se ve con querySelector).
  const CF_TEXT = /verificaci[oó]n adicional requerida|additional verification required|\b(?:id de ray|ray id)\b|verifique que es un ser humano|verify you are human|verifica que eres (?:un )?humano|are you a robot|eres un robot|unusual activity|actividad inusual|confirm you'?re not a robot|checking your browser|comprobando (?:tu|su) navegador|performing a security check/i;
  const CF_TITLE = /^(?:un momento|just a moment|attention required|atenci[oó]n requerida)/i;
  // Señales duras: un captcha visible. Las blandas (script/widget de Turnstile, formulario de reto)
  // también aparecen en páginas normales de Indeed, así que solo cuentan sin vacantes a la vista.
  const CF_DOM_HARD = 'iframe[src*="captcha"], iframe[src*="challenges.cloudflare.com"], iframe[title*="captcha" i], #challenge-stage, #captcha-internal, .h-captcha, .g-recaptcha';
  const CF_DOM_SOFT = 'script[src*="challenges.cloudflare.com"], .cf-turnstile, [id^="cf-chl-widget"], input[name="cf-turnstile-response"], #challenge-form, #challenge-running, #challenge-error-text, .cf-error-details';

  function blocker() {
    const url = location.href.toLowerCase();
    if (/\/checkpoint\/|\/authwall|\/uas\/login|\/login|\/signin|captcha|\/challenge|\/account\/login/.test(url)) {
      return "Inicia sesión o resuelve la verificación";
    }
    if (document.querySelector(CF_DOM_HARD)) return "Resuelve el captcha";
    // Solo en páginas cortas y sin vacante: una descripción puede decir «must pass a security check».
    const text = document.body?.innerText || "";
    const hasJobs = jobUrls().length > 0 || (api() && (api().extractVacancy(document, location) || "").length > 600);
    if (hasJobs || text.length >= 3000) return "";
    if (document.querySelector(CF_DOM_SOFT)) return "Resuelve el captcha";
    if (CF_TEXT.test(text) || CF_TITLE.test(document.title || "")) return "Resuelve la verificación de seguridad";
    return "";
  }

  // Lectura de UN intento, sin esperas: en una pestaña de fondo Chrome frena los temporizadores
  // (hasta 1 por minuto), así que los reintentos y pausas los hace el service worker, no esta pestaña.
  function readOnce() {
    const why = blocker();
    if (why) return { blocked: why };
    const a = api();
    if (!a) return { ok: false };
    try {
      a.clickExpanders(a.descriptionRoot(document)); // «ver más»: el siguiente intento ya lo trae
      const text = a.extractVacancy(document, location) || "";
      const body = text.split("\n").filter((l) => l.trim() && !/^(url|empresa|company)\s*:/i.test(l.trim())).join("\n");
      return body.length >= 400 ? { ok: true, text } : { ok: false };
    } catch {
      return { ok: false };
    }
  }

  const isIndeedHome = () => site() === "indeed" && location.pathname === "/";

  // Inicio de Indeed: «Mostrar más empleos» agrega ~11 recomendaciones a la lista.
  function moreRecommendations() {
    const b = [...document.querySelectorAll("button")].find((x) =>
      /^(mostrar más empleos|ver más empleos|show more jobs)$/i.test((x.innerText || "").trim()));
    if (!b || b.disabled) return false;
    b.click();
    return true;
  }

  // Un paso de scroll de la lista (las tarjetas cargan al bajar).
  function scrollStep() {
    const scrollable = (el) =>
      el && el.scrollHeight > el.clientHeight + 200 && /(auto|scroll)/.test(getComputedStyle(el).overflowY);
    const first = document.querySelector('[componentkey^="job-card-component-ref-"], a[href*="currentJobId="], a[href*="/jobs/view/"], [data-jk], a[href*="/empleo/oferta/"]');
    let box = first;
    while (box && !scrollable(box)) box = box.parentElement;
    [box, document.scrollingElement].filter(Boolean).forEach((el) => el.scrollBy(0, Math.max(400, el.clientHeight * 0.8)));
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg) return;
    if (msg.type === "CVGEN_SW_BLOCKED") sendResponse({ blocked: blocker() });
    else if (msg.type === "CVGEN_SW_SCAN_ONCE") {
      const why = blocker();
      sendResponse(why ? { blocked: why } : { jobs: jobUrls(), cards: jobCards() });
    } else if (msg.type === "CVGEN_SW_MORE") {
      sendResponse({ clicked: moreRecommendations() });
    } else if (msg.type === "CVGEN_SW_SCROLL") {
      scrollStep();
      sendResponse({ ok: true });
    } else if (msg.type === "CVGEN_SW_READ_ONCE") sendResponse(readOnce());
    else if (msg.type === "CVGEN_SW_GUEST") {
      readGuest(msg.id).then(sendResponse, () => sendResponse({ ok: false, status: 0 }));
      return true;
    }
  });

  // LinkedIn: la vacante desde su ficha pública ligera, sin llevar la pestaña a la página completa.
  async function readGuest(id) {
    if (!/^\d{6,}$/.test(String(id || "")) || !api() || !api().linkedinGuestText) return { ok: false, status: 0 };
    // Con las cookies de tu sesión (como la propia página). Sin ellas LinkedIn responde 429 desde el navegador.
    const res = await fetch(`https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/${id}`);
    if (!res.ok) return { ok: false, status: res.status };
    const rec = api().linkedinGuestText(await res.text(), id);
    return rec && rec.text ? { ok: true, text: rec.text } : { ok: false, status: res.status };
  }

  // ------------------------------------------------------------------ panel en tu pestaña

  let ui = null;

  function mountPanel(isSweepTab) {
    if (document.getElementById(HOST_ID) || !document.body) return;
    const host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = "all:unset;position:fixed;z-index:2147483646;right:16px;bottom:16px;display:block;";
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        #box { font-family: ui-sans-serif, system-ui, sans-serif; display:flex; flex-direction:column; align-items:flex-end; gap:6px; }
        #msg { max-width: 300px; font-size: 12px; font-weight: 600; color:#fafafa; background:#18181b; padding:8px 10px; border-radius:8px; text-align:right; }
        #msg[data-tone="warn"] { background:#92400e; }
        #msg[data-tone="ok"] { background:#14532d; }
        #msg[hidden] { display:none; }
        .row { display:flex; gap:6px; align-items:center; }
        button { appearance:none; border:0; cursor:pointer; color:#fafafa; font-size:12px; font-weight:600; padding:8px 12px; border-radius:999px; box-shadow:0 8px 24px rgba(0,0,0,.28); }
        #start { background:#1d4ed8; } #start:hover { background:#2563eb; }
        #save { background:#3f3f46; } #save:hover { background:#52525b; }
        #stop { background:#7f1d1d; }
        button[hidden], select[hidden] { display:none; }
        select { font-size:12px; border-radius:999px; padding:6px 8px; border:1px solid #d4d4d8; background:#fff; color:#18181b; }
      </style>
      <div id="box" role="region" aria-label="Buscar en segundo plano">
        <div id="msg" hidden></div>
        <div class="row">
          <select id="terms" aria-label="Qué términos buscar" title="Con todos los términos: la misma búsqueda (lugar, remoto, fecha) con cada término de tu lista (Frontend, Front-end, Angular developer, React.js developer…). Se editan en la página Búsquedas.">
            <option value="all" selected>Todos los términos</option><option value="one">Solo esta búsqueda</option>
          </select>
          <select id="pages" aria-label="Páginas por término">
            <option value="1" selected>1 página</option><option value="2">2 páginas</option><option value="3">3 páginas</option>
          </select>
          <button type="button" id="save" title="Guarda esta búsqueda: la extensión la corre sola en segundo plano de lunes a viernes a las 8, 10, 12, 15 y 17 h mientras Chrome esté abierto.">Guardar búsqueda</button>
          <button type="button" id="start" title="Revisa esta búsqueda en una pestaña de fondo, sin usar la tuya. Solo te avisa si aparece un captcha.">Buscar en segundo plano</button>
          <button type="button" id="stop" hidden>Detener búsqueda</button>
        </div>
      </div>`;
    const $ = (id) => shadow.getElementById(id);
    const msg = (text, tone) => {
      const m = $("msg");
      m.textContent = text;
      m.dataset.tone = tone || "";
      m.hidden = !text;
    };
    ui = { host, $, msg };
    const label = () => (document.title || "").replace(/\s*\|.*$/, "").slice(0, 80);
    $("start").addEventListener("click", async () => {
      const r = await chrome.runtime.sendMessage({ type: "CVGEN_BG_SWEEP_START", url: location.href, label: label(),
        pages: Number($("pages").value), allTerms: $("terms").value === "all" });
      msg(r?.message || "No se pudo iniciar", r?.ok ? "ok" : "warn");
      void refresh();
    });
    $("save").addEventListener("click", async () => {
      const all = $("terms").value === "all";
      const r = await chrome.runtime.sendMessage({ type: "CVGEN_SAVE_SEARCH", url: location.href, label: label(),
        pages: Number($("pages").value), allTerms: all });
      msg(r?.ok ? `Guardada${all ? " con todos tus términos" : ""}: se buscará sola de lunes a viernes a las 8, 10, 12, 15 y 17 h (con Chrome abierto).` : r?.message || r?.detail || "No se pudo guardar", r?.ok ? "ok" : "warn");
    });
    $("stop").addEventListener("click", async () => {
      await chrome.runtime.sendMessage({ type: "CVGEN_BG_SWEEP_STOP" });
      msg("Búsqueda detenida.");
      void refresh();
    });
    if (isIndeedHome()) {
      // Las recomendaciones no tienen términos: se corren tal cual.
      $("terms").value = "one";
      $("terms").hidden = true;
      $("pages").title = "Cada página extra pulsa «Mostrar más empleos» (~11 recomendaciones más).";
    }
    if (isSweepTab) {
      $("start").hidden = true;
      $("save").hidden = true;
      $("pages").hidden = true;
      $("terms").hidden = true;
    }
    (document.documentElement || document.body).appendChild(host);
  }

  async function refresh() {
    if (!ui) return;
    let s = null;
    try {
      s = await chrome.runtime.sendMessage({ type: "CVGEN_BG_SWEEP_STATUS" });
    } catch {
      return;
    }
    if (!s || !ui) return;
    ui.$("stop").hidden = !s.active;
    if (s.isSweepTab) {
      ui.msg(
        s.blocked
          ? `${s.blocked}. Al resolverlo, la búsqueda sigue sola y te regresa a tu pestaña.`
          : "Pestaña de búsqueda de CV Generator: trabaja sola, no hace falta que la mires.",
        s.blocked ? "warn" : "",
      );
    } else if (s.active && s.stats) {
      const where = s.current ? ` · ${s.current.label.replace(/^[^·]*·\s*/, "")} (${s.current.n}/${s.current.total})` : "";
      ui.msg(`Buscando en segundo plano${where} · ${s.stats.seen} abiertas · ${s.stats.sent} nuevas a evaluar`);
    }
  }

  async function sync() {
    if (!SUPPORTED.includes(site())) return;
    let s = null;
    try {
      s = await chrome.runtime.sendMessage({ type: "CVGEN_BG_SWEEP_STATUS" });
    } catch {
      /* ignore */
    }
    const isSweepTab = Boolean(s && s.isSweepTab);
    const show = isSweepTab || isSearchPage();
    const exists = document.getElementById(HOST_ID);
    if (show && !exists) mountPanel(isSweepTab);
    else if (!show && exists) {
      exists.remove();
      ui = null;
    }
    void refresh();
  }

  // LinkedIn cambia de URL sin recargar y no para de modificar la página: se revisa cada 2 s.
  setInterval(sync, 2000);
  void sync();
})();
