import { NextResponse } from "next/server";
import { normalizeCvProfile, renderCvPdf } from "@/lib/cv-pdf-render";

export const runtime = "nodejs";
export const maxDuration = 60;

export async function POST(request: Request) {
  let json: unknown;
  try {
    json = await request.json();
  } catch {
    return NextResponse.json({ error: "JSON inválido" }, { status: 400 });
  }

  const cvRaw = (json as { cv?: unknown })?.cv;
  const profile = normalizeCvProfile(cvRaw);
  if (!profile) {
    return NextResponse.json(
      { error: "Falta un cv válido (id, name, email y estructura CVData)." },
      { status: 400 },
    );
  }

  const pdf = await renderCvPdf(profile);
  return new NextResponse(new Uint8Array(pdf), {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": 'attachment; filename="cv.pdf"',
      "Cache-Control": "no-store",
    },
  });
}
