"""Textos del perfil escritos una vez en otro idioma: ``translations`` del perfil maestro.

Hasta el 2026-12-28 cada CV en inglés traducía en el momento, con el modelo, la línea de descripción
del empleo, las viñetas repuestas tras la compuerta, las líneas de proyecto y cualquier viñeta que el
modelo dejara en español. Ahí fallaron dos generaciones (términos protegidos «perdidos» al traducir)
y de ahí salían las frases torpes. Ahora el perfil guarda la versión en inglés de cada hecho, línea
de descripción, logro y línea de proyecto, revisada por el usuario, y el código la usa tal cual:

- el prompt manda los hechos ya en inglés cuando el CV es en inglés (el modelo redacta sobre texto
  revisado, no traduce);
- la línea de descripción y la línea de proyecto salen del perfil sin pasar por el traductor;
- el traductor del pipeline responde desde esta tabla y solo llama al modelo para lo que no está
  (una viñeta reescrita por el modelo, por ejemplo).

La clave es el texto en español con espacios normalizados. Si el texto en español cambia, su
traducción deja de encontrarse y vuelve el traductor del modelo: ``missing_translations`` lo lista y
una prueba lo exige vacío para los empleos y proyectos que salen en el CV.
"""

from __future__ import annotations

from typing import Callable, Optional

Translator = Callable[[list[str], str], list[str]]


def _key(text: object) -> str:
    return " ".join(str(text or "").split())


def _table(master: dict, locale: str) -> dict[str, str]:
    translations = master.get("translations") or {}
    table = translations.get(locale) if isinstance(translations, dict) else None
    return table if isinstance(table, dict) else {}


# Conector con el que cv_facts pega el «cómo» de un logro a su resultado («<resultado> mediante <cómo>»).
_HOW_JOINER = {"es": " mediante ", "en": " by "}


def curated(master: dict, text: object, locale: str) -> Optional[str]:
    """La traducción revisada de ``text`` al ``locale``, o None si no la hay (o si el locale es el del perfil).

    Tolera lo que el pipeline añade al texto del perfil antes de traducirlo: el punto final de la
    viñeta, la inicial en minúscula del «cómo» de un logro, y la forma compuesta
    «<resultado> mediante <cómo>» (cv_facts), que se traduce por partes si ambas están revisadas.
    """
    if locale == "es" or not text:
        return None
    table = _table(master, locale)

    def get(k: str) -> Optional[str]:
        # La clave del perfil puede llevar punto final (líneas de descripción) o no (hechos).
        return table.get(k) or table.get(k + ".") or table.get(k[:1].upper() + k[1:]) or table.get(k[:1].upper() + k[1:] + ".")

    key = _key(text)
    dot = key.endswith(".")
    key = key.rstrip(".")
    hit = get(key)
    if not hit and " mediante " in key:
        result, how = key.split(" mediante ", 1)
        result_hit = get(result)
        how_hit = get(how)
        if result_hit and how_hit:
            how_en = _key(how_hit)
            if not (len(how_en) > 1 and how_en[1].isupper()):  # sigla o nombre propio: se queda
                how_en = how_en[:1].lower() + how_en[1:]
            hit = f"{_key(result_hit).rstrip('.')}{_HOW_JOINER.get(locale, ' by ')}{how_en}"
    if not hit:
        return None
    hit = _key(hit).rstrip(".")
    return hit + "." if dot else hit


def curated_or_same(master: dict, text: str, locale: str) -> str:
    return curated(master, text, locale) or text


def curated_translator(master: dict, inner: Optional[Translator]) -> Optional[Translator]:
    """Un traductor que responde desde el perfil y manda al modelo solo lo que no está.

    Sin modelo (``inner`` None) devuelve sin cambios lo que no encuentra: el validador de idioma lo
    reporta como no resuelto, igual que antes, en vez de perder también lo que sí tenía traducción.
    """
    if not (master.get("translations") or {}):
        return inner

    def translate(texts: list[str], locale: str) -> list[str]:
        out: list[Optional[str]] = [curated(master, text, locale) for text in texts]
        pending = [i for i, value in enumerate(out) if value is None]
        if pending and inner is not None:
            got = inner([texts[i] for i in pending], locale)
            if len(got) != len(pending):
                raise ValueError("translator returned a different number of items")
            for i, value in zip(pending, got):
                out[i] = str(value)
        return [value if value is not None else texts[i] for i, value in enumerate(out)]

    return translate


def translatable_texts(master: dict, visible_companies: Optional[set[str]] = None) -> list[str]:
    """Todo lo que un CV puede mostrar tal cual: hechos, logros (texto y cómo), líneas de descripción
    y líneas de proyecto. Con ``visible_companies`` (claves normalizadas) solo esos empleos."""
    from .llm.cv_roles import _norm

    texts: list[str] = []

    def add(value: object) -> None:
        key = _key(value)
        if key and key not in texts:
            texts.append(key)

    for job in master.get("experience") or []:
        if visible_companies is not None and _norm(job.get("company") or "") not in visible_companies:
            continue
        for fact in job.get("responsibilities") or []:
            add(fact)
        for variant in (job.get("lane_variants") or {}).values():
            for fact in (variant or {}).get("responsibilities") or []:
                add(fact)
        for ach in job.get("achievements") or []:
            if isinstance(ach, dict):
                add(ach.get("description"))
                add((ach.get("detail") or {}).get("action"))
        add(job.get("cv_context"))
    for project in master.get("projects") or []:
        if (project.get("engagement") or "") in {"freelance", "personal"}:
            add(project.get("cv_line"))
    return texts


def missing_translations(master: dict, locale: str, visible_only: bool = True) -> list[str]:
    """Textos que un CV en ``locale`` puede mostrar y no tienen traducción revisada."""
    visible: Optional[set[str]] = None
    if visible_only:
        from .llm.cv_facts import visible_companies
        from .llm.cv_roles import _norm

        # Lo que sale en algún carril (Grainchain solo sale en el de Angular): la unión de todos.
        lanes = {""} | {lane for job in master.get("experience") or [] for lane in (job.get("lane_variants") or {})}
        visible = {_norm(c) for lane in lanes for c in visible_companies(master, "", lane)}
    table = _table(master, locale)
    return [text for text in translatable_texts(master, visible) if not table.get(text)]
