import re, unicodedata
STOP = set("""a al and con de del el en for from in la las los of on para por the to un una using usando with y que se
sus su its their into e o or as como mediante via""".split())
def norm(t):
    t = unicodedata.normalize("NFKD", t.lower()); return "".join(c for c in t if not unicodedata.combining(c))
def words(t):
    return {w for w in re.findall(r"[a-z0-9]+", norm(t)) if w not in STOP and len(w) > 2}
def similar(a, b):
    wa, wb = words(a), words(b)
    if min(len(wa), len(wb)) >= 4 and len(wa & wb) / min(len(wa), len(wb)) >= 0.6: return True
    fa, fb = re.findall(r"\w+", norm(a))[:5], re.findall(r"\w+", norm(b))[:5]
    return len(fa) == 5 and fa == fb
