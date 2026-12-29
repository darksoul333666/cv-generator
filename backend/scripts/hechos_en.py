"""Lista los textos del perfil sin versión en inglés y escribe docs/hechos-en.md con la tabla ES → EN.

Uso: .venv/bin/python scripts/hechos_en.py   (desde backend/)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.compact_master import load_compact_profile  # noqa: E402
from app.fact_i18n import missing_translations, translatable_texts  # noqa: E402


def main() -> int:
    compact = load_compact_profile()
    table = (compact.get("translations") or {}).get("en") or {}
    missing = missing_translations(compact, "en")
    out = Path(__file__).resolve().parents[2] / "docs" / "hechos-en.md"
    lines = [
        "# Hechos del perfil en inglés",
        "",
        "Generado por `backend/scripts/hechos_en.py` a partir de `translations.en` del perfil maestro. El CV en",
        "inglés usa estos textos tal cual; si cambia el español, la fila desaparece de aquí hasta que se escriba",
        "la nueva traducción (y `test_fact_i18n.py` falla).",
        "",
        f"Textos: {len(table)} · sin traducción entre lo que sale en el CV: {len(missing)}",
        "",
        "| Español | English |",
        "|---|---|",
    ]
    for text in translatable_texts(compact):
        if table.get(text):
            es, en = text.replace("|", "\\|"), table[text].replace("|", "\\|")
            lines.append(f"| {es} | {en} |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for text in missing:
        print("SIN TRADUCCIÓN:", text)
    print(f"{out}: {len(table)} textos; faltan {len(missing)}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
