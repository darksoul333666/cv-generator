"""Página de etiquetado a ciegas para medir el evaluador con vacantes nuevas.

Uso (desde backend/):
    .venv/bin/python -m app.label_page            # modo sombra: cola + botón «No me interesa»
    .venv/bin/python -m app.label_page --source all

Genera ``.cache/etiquetado.html``. Ábrela en Chrome: primero marcas si te postularías y solo
entonces se muestra qué decidió el evaluador, para que su respuesta no influya en tu etiqueta.
Las etiquetas se guardan en el navegador; «Copiar etiquetas» las exporta para el análisis.
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any

from . import evaluation_store
from .vacancy_evaluator import SCORING_VERSION, explain

GATE_NAMES = {
    "G0_vacante_activa": "Vacante activa", "G1_modalidad": "Modalidad", "G2_alcance_remoto": "Alcance remoto",
    "G3_hibrido": "Híbrido", "G4_ingles": "Inglés", "G5_tecnologia": "Tecnología",
}
_COMP = {"T": "tecnologías", "N": "deseables", "R1": "tipo de puesto", "R2": "años", "L": "inglés",
         "M": "modalidad", "D": "responsabilidades"}
DECISIONS = {
    "ADMITTED": ("Admitida", "ok"), "REVIEW": ("Revisar", "warn"),
    "REJECTED_GATE": ("Rechazada por filtro", "bad"), "REJECTED_SCORE": ("Rechazada por puntaje", "bad"),
    "INSUFFICIENT_TEXT": ("Texto insuficiente", "warn"),
}


_SHADOW_SOURCES = {"queue", "discard", "discovery", "sweep"}


def select_evaluations(source: str = "shadow", since: str = "") -> list[dict[str, Any]]:
    """Última evaluación de cada vacante (por contenido), en orden de llegada. Sin errores.

    ``shadow`` = cola de la extensión + botón «No me interesa». Las vacantes que ya etiquetaste
    (``user_label``) se incluyen siempre y llegan con tu etiqueta puesta.
    """
    labels = evaluation_store.user_labels()
    latest: dict[str, dict[str, Any]] = {}
    for e in evaluation_store._events():  # noqa: SLF001 — mismo paquete de datos
        if e.get("type") != "evaluation" or e.get("decision") == "ERROR":
            continue
        wanted = (source == "all" or e.get("content_hash") in labels
                  or (source == "shadow" and e.get("source") in _SHADOW_SOURCES) or e.get("source") == source)
        if not wanted:
            continue
        prev = latest.get(e["content_hash"])
        # Se prefiere la versión de puntaje actual; si no, la más reciente.
        if prev is None or e.get("scoring_version") == SCORING_VERSION or prev.get("scoring_version") != SCORING_VERSION:
            first_seen = prev["_first"] if prev else e.get("created_at", "")
            label = labels.get(e["content_hash"])
            latest[e["content_hash"]] = {**e, "_first": first_seen, "_user_label": label and label.get("label")}
    out = [e for e in latest.values() if e["_first"] >= since] if since else list(latest.values())
    return sorted(out, key=lambda e: e["_first"])


def _card(n: int, e: dict[str, Any]) -> str:
    esc = html.escape
    label, cls = DECISIONS.get(e["decision"], (e["decision"], "warn"))
    gates = [g for g in e.get("gates") or [] if g["result"] != "PASS"]
    gate_html = "".join(
        f'<li><b>{esc(GATE_NAMES.get(g["gate"], g["gate"]))} · {"RECHAZA" if g["result"] == "REJECT" else "DUDA"}</b>: '
        f'{esc(g["rule"])}{"<br><q>" + esc(g["quote"]) + "</q>" if g.get("quote") else ""}</li>' for g in gates)
    comps = e.get("components") or {}
    detail = (comps.get("T") or {}).get("detail") or []
    missing = [f'{" / ".join(d["any_of"])} ({d["via"]})' for d in detail if d["credit"] < 1]
    eng = ((e.get("facts") or {}).get("english") or {})
    eng_note = f' · inglés: {esc(str(eng.get("value")))}' if eng.get("value") not in (None, "unspecified") else ""
    title = e.get("title") or (e.get("vacancy_text") or "").strip().split("\n", 1)[0][:90]
    company = e.get("company_name") or e.get("company") or ""
    url = e.get("vacancy_url") or ""
    link = f' · <a href="{esc(url)}" target="_blank" rel="noopener">original</a>' if url else ""
    fit = e.get("fit_score")
    return f"""
<article class="card" data-hash="{esc(e['content_hash'])}" data-eval="{esc(e['id'])}" data-decision="{esc(e['decision'])}" data-pre="{esc(e.get('_user_label') or '')}">
  <header><span class="n">{n}</span><div><h2>{esc(title)}</h2>
    <div class="sub">{esc(str(company))}{link}</div></div></header>
  <div class="text">{esc(e.get('vacancy_text') or e.get('vacancy_excerpt') or '')}</div>
  <div class="label">
    <span>¿Te postularías?</span>
    <label><input type="radio" name="l-{esc(e['id'])}" value="si"> Sí</label>
    <label><input type="radio" name="l-{esc(e['id'])}" value="no"> No</label>
    <label><input type="radio" name="l-{esc(e['id'])}" value="dudosa"> Dudosa</label>
  </div>
  <div class="reveal" hidden>
    <div class="verdict {cls}">Evaluador: <b>{label}</b>{f" · fit {fit}" if fit is not None else ""}{eng_note}
      <span class="match"></span></div>
    <p class="why">{esc(explain(e))}</p>
    <details><summary>Detalle</summary>
    {'<ul class="gates">' + gate_html + '</ul>' if gate_html else ''}
    {'<p class="miss">Le falta / parcial: ' + esc('; '.join(missing)) + '</p>' if missing else ''}
    <p class="miss">Puntos: {esc(' · '.join(f"{_COMP.get(k, k)} {v['points']:g}/{v['max']}" for k, v in comps.items()))}</p>
    </details>
    <input class="reason" type="text" placeholder="Si no estás de acuerdo, ¿por qué? (opcional)">
  </div>
</article>"""


def build_page(evals: list[dict[str, Any]]) -> str:
    cards = "".join(_card(i, e) for i, e in enumerate(evals, 1)) or "<p>Aún no hay vacantes evaluadas en modo sombra.</p>"
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Etiquetado a ciegas</title>
<style>
:root{{--bg:#f6f5f2;--card:#fff;--fg:#1d1d1b;--mut:#6b6a66;--line:#e2e0da;--ok:#1f7a4d;--bad:#a8322d;--warn:#9a6a00}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161615;--card:#1f1f1d;--fg:#ecebe7;--mut:#a3a19b;--line:#33322f;--ok:#5cc28f;--bad:#ef7d77;--warn:#e0b44a}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif}}
.top{{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;z-index:2}}
main{{max-width:860px;margin:0 auto;padding:16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin:0 0 16px}}
.card.done{{border-color:var(--ok)}} header{{display:flex;gap:12px}} .n{{color:var(--mut);font-weight:600}}
h2{{font-size:17px;margin:0}} .sub{{color:var(--mut);font-size:13px}} a{{color:inherit}}
.text{{white-space:pre-wrap;font-size:14px;max-height:420px;overflow:auto;border:1px solid var(--line);border-radius:8px;padding:12px;margin:10px 0}}
.label{{display:flex;gap:14px;align-items:center;flex-wrap:wrap;font-weight:600}}
.reveal{{border-top:1px solid var(--line);margin-top:10px;padding-top:10px;font-size:14px}}
.ok b{{color:var(--ok)}} .bad b{{color:var(--bad)}} .warn b{{color:var(--warn)}}
.match{{margin-left:8px;font-weight:600}} .agree{{color:var(--ok)}} .disagree{{color:var(--bad)}}
.why{{margin:6px 0;font-size:14px}} details{{margin:4px 0}} summary{{cursor:pointer;color:var(--mut);font-size:13px}}
.gates{{margin:6px 0;padding-left:18px}} q,.miss{{color:var(--mut)}}
.reason{{width:100%;box-sizing:border-box;margin-top:8px;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg)}}
button{{padding:6px 12px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer;font-weight:600}}
.mut{{color:var(--mut);font-size:13px}}
</style></head><body>
<div class="top"><b>Etiquetado a ciegas · {SCORING_VERSION}</b><span id="count"></span>
<button id="copy" type="button">Copiar etiquetas</button><span id="copied" class="mut"></span>
<span class="mut">Primero etiqueta; después verás qué decidió el evaluador.</span></div>
<textarea id="out" readonly style="display:none;width:calc(100% - 32px);margin:8px 16px;height:100px"></textarea>
<main>{cards}</main>
<script>
const KEY='cvgen-etiquetado-ciegas';
let st={{}};try{{st=JSON.parse(localStorage.getItem(KEY)||'{{}}')}}catch(e){{}}
const save=()=>{{try{{localStorage.setItem(KEY,JSON.stringify(st))}}catch(e){{}}}};
const ADMIT=d=>d==='ADMITTED';
function show(c){{const v=st[c.dataset.hash];const r=c.querySelector('.reveal');if(!v||!v.label){{r.hidden=true;c.classList.remove('done');return}}
 r.hidden=false;c.classList.add('done');const m=c.querySelector('.match');
 if(v.label==='dudosa'){{m.textContent='';return}}
 const agree=(v.label==='si')===ADMIT(c.dataset.decision);m.textContent=agree?'✓ coincide contigo':'✗ no coincide';m.className='match '+(agree?'agree':'disagree')}}
function count(){{const cs=[...document.querySelectorAll('.card')];const d=cs.filter(c=>st[c.dataset.hash]&&st[c.dataset.hash].label).length;
 document.getElementById('count').textContent=d+' de '+cs.length+' etiquetadas'}}
document.querySelectorAll('.card').forEach(c=>{{const h=c.dataset.hash;
 if(c.dataset.pre&&!(st[h]&&st[h].label)){{st[h]={{label:c.dataset.pre,evaluation_id:c.dataset.eval,decision:c.dataset.decision,via:'extension'}};save()}}
 const v=st[h]||{{}};
 c.querySelectorAll('input[type=radio]').forEach(r=>{{if(r.value===v.label)r.checked=true;
  r.addEventListener('change',()=>{{st[h]={{...(st[h]||{{}}),label:r.value,evaluation_id:c.dataset.eval,decision:c.dataset.decision,labeled_at:new Date().toISOString()}};save();show(c);count()}})}});
 const t=c.querySelector('.reason');t.value=v.reason||'';t.addEventListener('input',()=>{{st[h]={{...(st[h]||{{}}),reason:t.value}};save()}});
 show(c)}});count();
document.getElementById('copy').addEventListener('click',async()=>{{const txt='ETIQUETAS {SCORING_VERSION} '+JSON.stringify(st);
 const o=document.getElementById('out');o.style.display='block';o.value=txt;o.select();let ok=false;
 try{{await navigator.clipboard.writeText(txt);ok=true}}catch(e){{try{{ok=document.execCommand('copy')}}catch(e2){{}}}}
 document.getElementById('copied').textContent=ok?'Copiado: pégalo en el chat':'Selecciona el texto de abajo y cópialo'}});
</script></body></html>"""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", default="shadow",
                   help="shadow (cola + «No me interesa», por defecto), queue, discard, history o all")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--since", default="", help="solo vacantes que llegaron desde esta fecha (AAAA-MM-DD)")
    args = p.parse_args(argv)
    evals = select_evaluations(args.source, args.since)
    out = args.out or evaluation_store.store_path().parent / "etiquetado.html"
    out.write_text(build_page(evals), encoding="utf-8")
    print(f"{len(evals)} vacantes → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
