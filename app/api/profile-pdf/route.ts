import { NextResponse } from "next/server";
import { buildMarkupHtml, htmlToPdf } from "@/lib/cv-pdf-render";

export const runtime = "nodejs";
export const maxDuration = 60;

const MAX_HTML = 2_000_000;
const MAX_CSS = 4_000_000;

/** PDF de la vista previa del perfil maestro: recibe el HTML ya renderizado y los estilos de la página. */
export async function POST(request: Request) {
  let json: unknown;
  try {
    json = await request.json();
  } catch {
    return NextResponse.json({ error: "JSON inválido" }, { status: 400 });
  }
  const body = (json ?? {}) as { html?: unknown; css?: unknown; locale?: unknown };
  const html = typeof body.html === "string" ? body.html : "";
  const css = typeof body.css === "string" ? body.css : "";
  if (!html.trim()) return NextResponse.json({ error: "Falta el html de la vista previa." }, { status: 400 });
  if (html.length > MAX_HTML || css.length > MAX_CSS) {
    return NextResponse.json({ error: "La vista previa es demasiado grande para el PDF." }, { status: 413 });
  }
  const locale = body.locale === "en" ? "en" : "es";
  try {
    const pdf = await htmlToPdf(buildMarkupHtml(html, css, locale));
    return new NextResponse(new Uint8Array(pdf), {
      status: 200,
      headers: {
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="perfil.pdf"',
        "Cache-Control": "no-store",
      },
    });
  } catch (e) {
    const msg = e instanceof Error ? e.message : "No se pudo generar el PDF";
    return NextResponse.json({ error: msg }, { status: 500 });
  }
}
