/* global chrome */
// Puente entre la app web (localhost:3000) y la extensión: la página no puede hablar directo con la
// extensión, así que usa window.postMessage y este script lo pasa al service worker.
(function () {
  "use strict";

  const ALLOWED = new Set([
    "CVGEN_PING", "CVGEN_RUN_SAVED", "CVGEN_BG_SWEEP_STATUS", "CVGEN_BG_SWEEP_STOP",
    "CVGEN_FOCUS_SWEEP_TAB", "CVGEN_BG_SWEEP_SKIP",
  ]);

  const reply = (id, payload) =>
    window.postMessage({ source: "cvgen-ext", id, ...payload }, window.location.origin);

  window.addEventListener("message", async (event) => {
    if (event.source !== window || event.origin !== window.location.origin) return;
    const msg = event.data;
    if (!msg || msg.source !== "cvgen-app" || !ALLOWED.has(msg.type)) return;
    if (msg.type === "CVGEN_PING") {
      reply(msg.id, { type: "CVGEN_PONG", version: chrome.runtime.getManifest().version });
      return;
    }
    try {
      const res = await chrome.runtime.sendMessage({ type: msg.type });
      reply(msg.id, { type: `${msg.type}_RESULT`, ...(res || {}) });
    } catch (e) {
      reply(msg.id, { type: `${msg.type}_RESULT`, ok: false, message: String(e) });
    }
  });

  reply(null, { type: "CVGEN_PONG", version: chrome.runtime.getManifest().version });
})();
