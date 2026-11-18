/* global chrome, API_BASE */
// Postulación asistida (Indeed). Historial pide «Postular»: se abre la vacante en una pestaña al frente,
// apply.js cambia el CV por el de esa vacante y se detiene en la revisión. El envío lo das tú; al
// detectar la confirmación, se marca «Postulada» en Historial.

const AP_KEY = "cvgenApply";
const AP_APP = "http://localhost:3000";
const AP_MAX_AGE_MS = 3 * 60 * 60 * 1000;

async function apAll() {
  const all = (await chrome.storage.local.get(AP_KEY))[AP_KEY] || {};
  const now = Date.now();
  for (const [k, v] of Object.entries(all)) if (!v || now - (v.started || 0) > AP_MAX_AGE_MS) delete all[k];
  return all;
}

async function apSet(tabId, patch) {
  const all = await apAll();
  if (patch === null) delete all[tabId];
  else all[tabId] = { ...(all[tabId] || {}), ...patch };
  await chrome.storage.local.set({ [AP_KEY]: all });
  return all[tabId] || null;
}

function apBase64(buf) {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

async function apStart(cvId, url) {
  if (!cvId || !/^https:\/\/([\w-]+\.)*indeed\.com\//.test(url || "")) {
    return { ok: false, message: "Por ahora el asistente solo funciona con vacantes de Indeed." };
  }
  const tab = await chrome.tabs.create({ url, active: true });
  await apSet(tab.id, { cvId, url, stage: "job", started: Date.now() });
  return { ok: true, message: "Abrí la vacante. Prepararé la postulación y me detengo antes de enviar." };
}

async function apMarkApplied(state) {
  try {
    await fetch(`${API_BASE}/v1/history/${encodeURIComponent(state.cvId)}/application`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "omit",
      body: JSON.stringify({ status: "applied", via: "indeed", note: "Detectado por el asistente" }),
    });
    return true;
  } catch {
    return false;
  }
}

chrome.tabs.onRemoved.addListener((tabId) => {
  void apSet(tabId, null);
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string" || !msg.type.startsWith("CVGEN_APPLY")) return;
  const tabId = sender.tab && sender.tab.id;
  (async () => {
    if (msg.type === "CVGEN_APPLY_START") return apStart(msg.cvId, msg.url);
    if (!tabId) return { ok: false };
    const all = await apAll();
    const state = all[tabId] || null;
    if (msg.type === "CVGEN_APPLY_STATE") return { active: Boolean(state), ...(state || {}) };
    if (!state) return { ok: false, message: "Sin postulación asistida en esta pestaña" };
    if (msg.type === "CVGEN_APPLY_PATCH") return { ok: true, state: await apSet(tabId, msg.patch || {}) };
    if (msg.type === "CVGEN_APPLY_CANCEL") {
      await apSet(tabId, null);
      return { ok: true };
    }
    if (msg.type === "CVGEN_APPLY_PDF") {
      // El mismo PDF y el mismo nombre que «Descargar PDF» en Historial.
      const res = await fetch(`${AP_APP}/api/history/${encodeURIComponent(state.cvId)}/pdf`, { credentials: "omit" });
      if (!res.ok) return { ok: false, message: `No pude generar el PDF (${res.status}). ¿Está corriendo la app (:3000)?` };
      const name = decodeURIComponent(res.headers.get("X-Cv-Filename") || "CV.pdf");
      const data = apBase64(await res.arrayBuffer());
      await apSet(tabId, { filename: name });
      return { ok: true, name, data };
    }
    if (msg.type === "CVGEN_APPLY_SUBMITTED") {
      const marked = await apMarkApplied(state);
      await apSet(tabId, null);
      try {
        await chrome.notifications.create("cvgen-apply-done", { type: "basic", iconUrl: "icon48.png",
          title: "Postulación enviada", message: marked ? "Quedó marcada como «Postulada» en Historial." :
            "Se envió, pero no pude marcarla en Historial (backend apagado). Márcala a mano.", priority: 1 });
      } catch {
        /* ignore */
      }
      return { ok: true, marked };
    }
    return { ok: false };
  })()
    .then(sendResponse)
    .catch((e) => sendResponse({ ok: false, message: String(e) }));
  return true;
});
