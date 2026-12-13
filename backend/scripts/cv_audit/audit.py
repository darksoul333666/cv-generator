"""Revisa cada CV extraído con una lista fija de errores. Uso: python3 -I audit.py <scratchpad>"""
import collections
import csv
import json
import re
import sys
import unicodedata

S = sys.argv[1]
rows = json.load(open(S + "/cvs.json"))

COMPANIES = ["UffPay", "Grainchain", "Lumston", "Steren", "Monkey Cave", "Deva Software", "Multiplica",
             "Nano Degree", "Centro Tecnológico Zongolica", "Corus"]
# Términos que delatan una empresa aunque no se nombre.
SIGNATURES = {
    "Grainchain": [r"grainchain", r"safra", r"cr[eé]dito agr[ií]cola", r"agricultural", r"tablas de pr[eé]stamos",
                   r"loan tables", r"agtech"],
    "Steren": [r"steren", r"stebot"],
    "Lumston": [r"volaris", r"manifest", r"acolyte", r"drizline"],
    "Monkey Cave": [r"hoppi"],
}
SECTION_EXP = re.compile(r"^(PROFESSIONAL EXPERIENCE|EXPERIENCIA PROFESIONAL|EXPERIENCE|EXPERIENCIA|Professional Experience|Experiencia Profesional)\s*$", re.M)
SECTION_NEXT = re.compile(r"^(PROJECTS|PROYECTOS|TECHNICAL SKILLS|HABILIDADES T[ÉE]CNICAS|SKILLS|HABILIDADES|EDUCATION|FORMACI[ÓO]N ACAD[ÉE]MICA|EDUCACI[ÓO]N|Technical Skills|Education|Projects|Skills|LANGUAGES|IDIOMAS|CERTIFICA\w*|Certifications)\b.*$", re.M)
SECTION_SUM = re.compile(r"^(PROFESSIONAL SUMMARY|RESUMEN PROFESIONAL|Professional Summary|Resumen Profesional|SUMMARY|PERFIL)\s*$", re.M)
SECTION_SKILLS = re.compile(r"^(TECHNICAL SKILLS|HABILIDADES T[ÉE]CNICAS|Technical Skills|SKILLS|HABILIDADES)\s*$", re.M)

STOP = set("""a al and con de del el en for from in la las los of on para por the to un una using usando with y que se
sus su its their into from e o or as como mediante via""".split())


def norm(t):
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def words(t):
    return {w for w in re.findall(r"[a-z0-9]+", norm(t)) if w not in STOP and len(w) > 2}


def section(text, start_re, end_re=SECTION_NEXT):
    m = start_re.search(text)
    if not m:
        return ""
    rest = text[m.end():]
    n = end_re.search(rest)
    return rest[: n.start()] if n else rest


def split_jobs(exp):
    """Corta la experiencia por cada línea que empieza con una empresa conocida."""
    pat = re.compile(r"^(?:" + "|".join(re.escape(c) for c in COMPANIES) + r")(?:\s+Inc)?\s*(?:—|-|–|\|)", re.M)
    idx = [m.start() for m in pat.finditer(exp)]
    jobs = []
    for i, start in enumerate(idx):
        block = exp[start: idx[i + 1] if i + 1 < len(idx) else len(exp)]
        head = block.split("\n", 1)[0]
        company = next(c for c in COMPANIES if head.startswith(c))
        jobs.append((company, head, block))
    return jobs


VERB = re.compile(r"\s(?=(?:[A-ZÁÉÍÓÚ][a-záéíóúñ]+(?:ed|é|í)|Led|Built|Wrote|Ran|Set|Made|Grew|Drove)\b)")


def sentences(block):
    head, _, body = block.partition("\n")
    # A veces la primera viñeta queda en el mismo renglón que «Empresa — Puesto».
    m = VERB.search(head, head.find("—") + 1 if "—" in head else 0)
    if m and len(head) > 60:
        body = head[m.end():] + "\n" + body
    body = re.sub(r"[●•▪]\s*", "\n", body)
    body = re.sub(r"\n(?=[a-záéíóúñ0-9(])", " ", body)  # renglones partidos
    parts = re.split(r"(?<=[.])\s*\n|\n(?=[A-ZÁÉÍÓÚ])", body)
    out = []
    for p in parts:
        p = " ".join(p.split())
        if len(p) > 25 and not re.match(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Ene|Abr|Ago|Dic|January|\d{4})\b", p):
            out.append(p)
    return out


def similar(a, b):
    """Casi iguales: una contenida en la otra (>=60 %) o mismas 5 primeras palabras."""
    wa, wb = words(a), words(b)
    if min(len(wa), len(wb)) >= 4 and len(wa & wb) / min(len(wa), len(wb)) >= 0.6:
        return True
    fa, fb = re.findall(r"\w+", norm(a))[:5], re.findall(r"\w+", norm(b))[:5]
    return len(fa) == 5 and fa == fb


def jaccard(a, b):
    a, b = words(a), words(b)
    return len(a & b) / max(1, len(a | b))


METRIC = re.compile(r"(\d+(?:[.,]\d+)?)\s*s\s*(?:to|a|→)\s*(\d+(?:[.,]\d+)?)\s*s", re.I)
AWKWARD = [
    (r"^\s*accumulated\b", "«Accumulated N years»"),
    (r"^\s*desarroll[eé] \d+\+? años", "«Desarrollé N años»"),
    (r"^\s*acumul[eé]", "«Acumulé N años»"),
    (r"\bexperiencia real\b", "«Experiencia real»"),
    (r"\b(ha modernizado|ha construido|ha liderado|entreg[oó] |redujo |lider[oó] |desarroll[oó] |construy[oó] )", "resumen en 3.ª persona"),
    (r"\b(reduc[ií]|introduc[ií]|produc[ií]|traduc[ií])\b(?! a)", "conjugación «Reducí»"),
    (r"\bembeddings indexadas\b", "concordancia"),
    (r"\b(DESARROLLADOR|INGENIERO) [A-Z ]{5,}\b", "título en MAYÚSCULAS dentro del texto"),
]
EN_IN_ES = re.compile(r"\b(Senior Full Stack Developer|Senior Frontend Developer|Senior Angular Developer|Full Stack Developer|with|and the|focused on|built|led)\b")
ES_IN_EN = re.compile(r"\b(Desarroll[eé]|moderno|Ecosistema|Experiencia|agentes de IA|modelos de lenguaje|APIs REST\)|Actualidad)\b")
PADDING = [r"\bSAP\b", r"\bKotlin\b", r"SageMaker", r"JavaScript moderno", r"\(Services", r"Experiencia SQL",
           r"\(APIs REST\)", r"agentes de IA\)"]

out = []
for r in rows:
    t = r["text"]
    lang = "es" if re.search(r"RESUMEN PROFESIONAL|EXPERIENCIA PROFESIONAL|Resumen Profesional", t) else "en"
    summary = " ".join(section(t, SECTION_SUM, re.compile(r"^(PROFESSIONAL EXPERIENCE|EXPERIENCIA PROFESIONAL|Professional Experience|English:).*$", re.M)).split())
    exp = section(t, SECTION_EXP)
    skills = section(t, SECTION_SKILLS, re.compile(r"^(EDUCATION|FORMACI[ÓO]N|LANGUAGES|IDIOMAS|CERTIFICA|Education|PROJECTS|PROYECTOS)\b.*$", re.M))
    jobs = split_jobs(exp)
    shown = {c for c, _, _ in jobs}
    f = collections.OrderedDict()
    f["file"] = r["path"].split("/")[-1]
    f["created"] = r["created"][:10]
    f["commit"] = r["commit"]
    f["lang"] = lang
    f["pages"] = r["pages"]
    f["title"] = t.strip().split("\n")[1][:60] if "\n" in t.strip() else ""
    f["n_jobs"] = len(jobs)
    f["old_template"] = int("●" in t or bool(re.search(r"^Email:", t, re.M)))
    f["steren_employer"] = int("Steren" in shown)
    f["grainchain_shown"] = int("Grainchain" in shown)
    # Viñetas casi iguales dentro del mismo empleo.
    dups = []
    for c, _, block in jobs:
        ss = sentences(block)
        for i in range(len(ss)):
            for j in range(i + 1, len(ss)):
                if similar(ss[i], ss[j]):
                    dups.append(f"{c}: «{ss[i][:70]}» ≈ «{ss[j][:70]}»")
    f["dup_bullets"] = len(dups)
    f["dup_examples"] = " | ".join(dups[:2])
    # Resumen que habla de una empresa que no sale.
    absent = [c for c, pats in SIGNATURES.items() if c not in shown and any(re.search(p, summary, re.I) for p in pats)]
    f["summary_absent"] = ",".join(absent)
    # Misma métrica «X s → Y s» en dos empleos distintos.
    seen = collections.defaultdict(set)
    for c, _, block in jobs:
        for a, b in METRIC.findall(block):
            seen[(a, b)].add(c)
    f["metric_in_2_jobs"] = ",".join(f"{a}→{b}s" for (a, b), cs in seen.items() if len(cs) > 1)
    aw = [label for pat, label in AWKWARD if re.search(pat, summary if "resumen" in label or pat.startswith("^") else t, re.I if "MAYÚSCULAS" not in label else 0)]
    f["awkward"] = ";".join(aw)
    body = summary + "\n" + exp
    if lang == "es":
        f["mixed_lang"] = len(EN_IN_ES.findall(body))
    else:
        f["mixed_lang"] = len(ES_IN_EN.findall(body + skills))
    f["padding"] = ";".join(p.strip("\\b()") for p in PADDING if re.search(p, skills))
    items = [x.strip() for x in re.split(r"[,:\n]", skills) if x.strip()]
    f["skill_items"] = len(items)
    low = [norm(x) for x in items]
    f["skill_dups"] = len(low) - len(set(low))
    f["summary"] = summary[:400]
    out.append(f)

with open(S + "/audit.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
    w.writeheader()
    w.writerows(out)
json.dump(out, open(S + "/audit.json", "w"), ensure_ascii=False)
print(len(out), "CVs revisados;", sum(1 for o in out if o["n_jobs"] == 0), "sin empleos detectados")
