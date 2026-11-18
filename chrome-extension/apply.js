/* global chrome */
// Postulación asistida en Indeed. Solo actúa en la pestaña que abrió Historial con «Postular».
//
//  1. Vacante (viewjob): si es «Postularse ahora», entra al formulario de Indeed. Si es «en el sitio
//     de la empresa», te avisa y te deja descargar el CV correcto (escenario 3).
//  2. Revisión: si el CV adjunto no es el de esta vacante, pulsa «Editar» del CV.
//  3. Selección de CV: adjunta el PDF correcto (sin pasar por tu carpeta de Descargas) y continúa.
//  4. Preguntas u otros pasos: te los deja a ti (escenario 2) y retoma en la revisión.
//  5. Revisión con el CV correcto: SE DETIENE. «Envía tu postulación» lo pulsas tú.
//  6. Confirmación: avisa a Historial para marcarla «Postulada».
(function () {
  "use strict";
  if (window.__cvGenApply) return;
  window.__cvGenApply = true;

  const ask = (msg) => chrome.runtime.sendMessage(msg).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (t) => String(t || "").replace(/\s+/g, " ").trim().toLowerCase();

  // ------------------------------------------------------------------ aviso en pantalla

  let box = null;
  function say(text, tone = "info", actions = []) {
    if (!document.body) return;
    if (!box) {
      const host = document.createElement("div");
      host.style.cssText = "all:unset;position:fixed;z-index:2147483647;top:16px;right:16px;display:block;";
      const shadow = host.attachShadow({ mode: "open" });
      shadow.innerHTML = `<style>
        :host{all:initial}
        #b{font:13px/1.4 ui-sans-serif,system-ui,sans-serif;max-width:340px;color:#fff;background:#1e3a8a;padding:12px 14px;border-radius:12px;box-shadow:0 10px 30px rgba(0,0,0,.3)}
        #b[data-tone=ok]{background:#065f46}#b[data-tone=warn]{background:#92400e}#b[data-tone=err]{background:#991b1b}
        #t{font-weight:600;margin:0 0 2px}#m{margin:0}
        #a{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
        button{all:unset;cursor:pointer;background:rgba(255,255,255,.18);padding:5px 10px;border-radius:999px;font-weight:600;font-size:12px}
        button:hover{background:rgba(255,255,255,.3)}
      </style><div id="b"><p id="t">CV Generator · asistente</p><p id="m"></p><div id="a"></div></div>`;
      document.documentElement.appendChild(host);
      box = shadow;
    }
    box.getElementById("b").dataset.tone = tone;
    box.getElementById("m").textContent = text;
    const a = box.getElementById("a");
    a.textContent = "";
    for (const [label, fn] of [...actions, ["Cerrar asistente", cancel]]) {
      const b = document.createElement("button");
      b.textContent = label;
      b.addEventListener("click", fn);
      a.appendChild(b);
    }
  }

  async function cancel() {
    await ask({ type: "CVGEN_APPLY_CANCEL" });
    stopped = true;
    if (box) box.host.remove();
    box = null;
  }

  // ------------------------------------------------------------------ utilidades del DOM

  const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);

  function buttonByText(re, root = document) {
    return [...root.querySelectorAll("button, a, [role=button]")].find((b) => re.test((b.innerText || b.getAttribute("aria-label") || "").trim()));
  }

  function visible(el) {
    return Boolean(el && el.getClientRects().length && getComputedStyle(el).visibility !== "hidden");
  }

  async function waitFor(fn, ms = 15000, every = 400) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const v = fn();
      if (v) return v;
      await sleep(every);
    }
    return null;
  }

  function highlight(el) {
    if (!el) return;
    el.style.outline = "4px solid #f59e0b";
    el.style.outlineOffset = "3px";
    el.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  function downloadPdf(name, b64) {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }

  // ------------------------------------------------------------------ pasos

  // 1. Página de la vacante.
  async function onJobPage(state) {
    say("Buscando el botón para postular…");
    const found = await waitFor(() => {
      const direct = byTestId("viewjob-indeed-apply") || byTestId("indeedApplyButton");
      if (direct) return { kind: "direct", el: direct };
      const ext = buttonByText(/sitio de la empresa|company site|postularse en el sitio/i);
      if (ext) return { kind: "external", el: ext };
      return null;
    });
    if (!found) {
      say("No encontré el botón de postular. ¿La vacante sigue abierta? Si no, márcala en Historial.", "warn");
      return;
    }
    if (found.kind === "external") {
      await ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "external" } });
      say("Esta vacante se postula en el sitio de la empresa. Descarga tu CV de esta vacante y ábrelo desde ahí; si pide registro, márcalo en Historial como «Pide registro en otro sitio».", "warn", [
        ["Descargar CV (PDF)", async () => {
          const r = await ask({ type: "CVGEN_APPLY_PDF" });
          if (r && r.ok) downloadPdf(r.name, r.data);
          else say((r && r.message) || "No pude generar el PDF.", "err");
        }],
      ]);
      highlight(found.el);
      return;
    }
    await ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "form" } });
    say("Abriendo el formulario de Indeed…");
    const href = found.el.getAttribute("href");
    if (href) location.href = new URL(href, location.href).toString();
    else found.el.click();
  }

  // La revisión de Indeed dibuja las secciones (contacto, CV…) dentro de un iframe «srcdoc» del mismo
  // origen: se busca en la página y en esos iframes.
  function docs() {
    const out = [document];
    for (const f of document.querySelectorAll("iframe")) {
      try {
        if (f.contentDocument && f.contentDocument.body) out.push(f.contentDocument);
      } catch {
        /* iframe de otro origen (p. ej. reCAPTCHA) */
      }
    }
    return out;
  }

  function findIn(selector) {
    for (const d of docs()) {
      const el = d.querySelector(selector);
      if (el) return el;
    }
    return null;
  }

  // Nombre del CV que Indeed tiene adjunto (o null si no se ve).
  function attachedName() {
    const el = findIn('[data-testid="fileName"]') || byTestId("resume-selection-file-resume-radio-card-label");
    if (el) return el.textContent.trim();
    for (const d of docs()) {
      const pdf = [...d.querySelectorAll("a, span, p, div")].find(
        (e) => e.childElementCount === 0 && /\.(pdf|docx?)$/i.test((e.textContent || "").trim()),
      );
      if (pdf) return pdf.textContent.trim();
    }
    return null;
  }

  function cvEditButton() {
    const byAria = findIn('button[aria-label="Editar CV"], button[aria-label="Edit resume"], button[aria-label="Edit CV"]');
    if (byAria) return byAria;
    // Respaldo: el «Editar» cuya sección también tiene «Descargar» y dice CV.
    for (const d of docs()) {
      const b = [...d.querySelectorAll("button, a")].find((x) => {
        if (!/^editar$|^edit$/i.test((x.innerText || "").trim())) return false;
        let p = x.parentElement;
        for (let i = 0; i < 3 && p; i += 1, p = p.parentElement) {
          const t = p.innerText || "";
          if (/descargar|download/i.test(t) && /\bCV\b|curr[ií]culum|resume/i.test(t)) return true;
        }
        return false;
      });
      if (b) return b;
    }
    return null;
  }

  // 2 y 5. Revisión.
  async function onReview(state) {
    const name = await waitFor(() => attachedName(), 10000);
    const want = state.filename || "";
    if (want && name && norm(name) === norm(want)) {
      const submit = byTestId("submit-application-button") || buttonByText(/env[ií]a tu postulaci[oó]n|submit/i);
      highlight(submit);
      await ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "review" } });
      say(`Listo: adjunté «${want}». Revisa tus datos y, si todo está bien, pulsa «Envía tu postulación». Yo no la envío.`, "ok");
      return;
    }
    if (state.uploadTries >= 2) {
      say(`Indeed muestra «${name || "otro CV"}» y no «${want}». Revísalo tú en «Editar» antes de enviar.`, "warn");
      return;
    }
    const edit = await waitFor(() => cvEditButton(), 8000);
    if (!edit) {
      say("No encontré dónde cambiar el CV en la revisión. Cámbialo tú en «Editar» antes de enviar.", "warn");
      return;
    }
    say("Cambiando el CV por el de esta vacante…");
    await ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "resume" } });
    edit.click();
  }

  // 3. Selección de CV: adjunta el PDF correcto y continúa.
  async function onResumeSelection(state) {
    say("Preparando el PDF de tu CV para esta vacante…");
    const r = await ask({ type: "CVGEN_APPLY_PDF" });
    if (!r || !r.ok) {
      say((r && r.message) || "No pude generar el PDF.", "err");
      return;
    }
    const tries = (state.uploadTries || 0) + 1;
    await ask({ type: "CVGEN_APPLY_PATCH", patch: { uploadTries: tries } });
    const already = byTestId("resume-selection-file-resume-radio-card-label");
    if (!(already && norm(already.innerText) === norm(r.name))) {
      const input = await waitFor(() => byTestId("resume-selection-file-resume-radio-card-file-input") ||
        document.querySelector('input[type=file][accept*="pdf"]'), 10000);
      if (!input) {
        say("No encontré dónde subir el CV. Súbelo tú: el PDF correcto se llama «" + r.name + "».", "warn", [
          ["Descargar CV (PDF)", () => downloadPdf(r.name, r.data)],
        ]);
        return;
      }
      const bytes = Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0));
      const dt = new DataTransfer();
      dt.items.add(new File([bytes], r.name, { type: "application/pdf" }));
      input.files = dt.files;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      say("Subiendo tu CV a Indeed…");
      const ok = await waitFor(() => {
        const l = byTestId("resume-selection-file-resume-radio-card-label");
        return l && norm(l.innerText) === norm(r.name);
      }, 30000, 600);
      if (!ok) {
        say("Indeed no confirmó la subida del CV. Revisa esta pantalla y súbelo tú si hace falta.", "warn", [
          ["Descargar CV (PDF)", () => downloadPdf(r.name, r.data)],
        ]);
        return;
      }
    }
    const radio = byTestId("resume-selection-file-resume-radio-card-input");
    if (radio && !radio.checked) {
      (byTestId("resume-selection-file-resume-radio-card-label") || radio).click();
      await sleep(400);
    }
    const cont = [...document.querySelectorAll('[data-testid^="continue-button"], [data-testid^="hp-continue-button"]')].find(visible) ||
      buttonByText(/^continuar$|^continue$/i);
    if (!cont) {
      say(`Adjunté «${r.name}». Pulsa «Continuar».`, "ok");
      return;
    }
    await ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "after-resume" } });
    cont.click();
  }

  function isConfirmation() {
    const p = location.pathname;
    if (/post-apply|postapply|submitted|confirmation/i.test(p)) return true;
    const h = [...document.querySelectorAll("h1, h2, [role=heading]")].map((e) => e.innerText || "").join(" ");
    return /(se envi[oó]|enviaste) tu postulaci[oó]n|postulaci[oó]n (fue )?enviada|application (has been )?submitted|your application was sent/i.test(h);
  }

  // ------------------------------------------------------------------ ciclo

  let stopped = false;
  let misses = 0;
  let timer = null;
  let lastKey = "";
  let busy = false;

  async function tick() {
    if (stopped || busy) return;
    const state = await ask({ type: "CVGEN_APPLY_STATE" });
    if (!state || !state.active) {
      // Pestaña normal (sin «Postular» desde Historial): deja de preguntar tras unos segundos.
      misses += 1;
      if (misses > 8 && timer) {
        clearInterval(timer);
        timer = null;
      }
      return;
    }
    misses = 0;
    const key = `${location.pathname}|${state.stage}`;
    const host = location.hostname;
    // Confirmación: se revisa siempre (la página puede cambiar sin recargar).
    if (/smartapply\.indeed\.com$/.test(host) && (isConfirmation() || (state.stage === "submitting" && !/\/form\//.test(location.pathname)))) {
      busy = true;
      const r = await ask({ type: "CVGEN_APPLY_SUBMITTED" });
      say(r && r.marked ? "¡Postulación enviada! Quedó marcada como «Postulada» en Historial." :
        "Postulación enviada. No pude marcarla en Historial; márcala a mano.", r && r.marked ? "ok" : "warn");
      stopped = true;
      return;
    }
    if (key === lastKey) return;
    lastKey = key;
    busy = true;
    try {
      if (/(^|\.)indeed\.com$/.test(host) && !/smartapply/.test(host)) {
        if (/\/viewjob|\/rc\/clk|\/pagead/.test(location.pathname) || new URLSearchParams(location.search).has("jk")) await onJobPage(state);
        return;
      }
      if (!/smartapply\.indeed\.com$/.test(host)) return;
      const p = location.pathname;
      if (/resume-selection/.test(p)) await onResumeSelection(state);
      else if (/review/.test(p)) await onReview(state);
      else if (/\/form\//.test(p)) {
        say("Indeed pide información o preguntas en este paso: contéstalas y pulsa «Continuar». Retomo cuando llegues a la revisión o al CV.", "warn");
      }
    } finally {
      busy = false;
    }
  }

  // Marca el intento de envío (para reconocer la confirmación aunque cambie de texto).
  document.addEventListener("click", (e) => {
    const t = e.target && e.target.closest && e.target.closest('[data-testid="submit-application-button"]');
    if (t) void ask({ type: "CVGEN_APPLY_PATCH", patch: { stage: "submitting" } });
  }, true);

  timer = setInterval(() => void tick(), 1000);
  void tick();
})();
