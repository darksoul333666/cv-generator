import type { CvProfile } from "./cv-types";

export async function downloadCvPdfWithPuppeteer(
  cv: CvProfile,
  filename: string,
): Promise<void> {
  const res = await fetch("/api/pdf", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cv }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const msg =
      typeof err === "object" && err && "error" in err
        ? String((err as { error: unknown }).error)
        : res.statusText;
    throw new Error(msg || `Error ${res.status}`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** Los estilos de la página (Tailwind incluido) como texto, para que el PDF se vea igual que la pantalla. */
function pageCss(): string {
  const parts: string[] = [];
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      parts.push(Array.from(sheet.cssRules).map((r) => r.cssText).join("\n"));
    } catch {
      /* hoja de otro origen: no se puede leer, se omite */
    }
  }
  return parts.join("\n");
}

/** Descarga un elemento de la página (la vista previa del perfil) como PDF, tal cual se ve. */
export async function downloadElementPdf(el: HTMLElement, filename: string): Promise<void> {
  const res = await fetch("/api/profile-pdf", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ html: el.outerHTML, css: pageCss(), locale: document.documentElement.lang === "en" ? "en" : "es" }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const msg = typeof err === "object" && err && "error" in err ? String((err as { error: unknown }).error) : res.statusText;
    throw new Error(msg || `Error ${res.status}`);
  }
  saveBlob(await res.blob(), filename);
}
