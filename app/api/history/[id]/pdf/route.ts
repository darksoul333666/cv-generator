import { NextResponse } from "next/server";
import { pdfDownloadName, resolveCvSaveName } from "@/lib/cv-filename";
import { normalizeCvProfile, renderCvPdf } from "@/lib/cv-pdf-render";

export const runtime = "nodejs";
export const maxDuration = 60;

const API = process.env.NEXT_PUBLIC_PY_API_URL ?? "http://127.0.0.1:8000";

/** PDF de un CV del Historial por su id, con el mismo nombre de archivo que «Descargar PDF».
 *  Lo usa la extensión para adjuntarlo en la postulación sin pasar por tu carpeta de Descargas. */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const res = await fetch(`${API}/v1/history/${encodeURIComponent(id)}`, { cache: "no-store" });
  if (!res.ok) return NextResponse.json({ error: "No encontré ese CV" }, { status: res.status === 404 ? 404 : 502 });
  const item = (await res.json()) as { cv?: unknown; cv_name?: string | null };
  const profile = normalizeCvProfile(item.cv);
  if (!profile) return NextResponse.json({ error: "Ese registro aún no tiene CV generado" }, { status: 409 });
  const name = pdfDownloadName(
    resolveCvSaveName({ personName: profile.name, title: profile.title, label: profile.label, stored: item.cv_name }),
  );
  const pdf = await renderCvPdf(profile);
  return new NextResponse(new Uint8Array(pdf), {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}`,
      "X-Cv-Filename": encodeURIComponent(name),
      "Access-Control-Expose-Headers": "X-Cv-Filename",
      "Cache-Control": "no-store",
    },
  });
}
