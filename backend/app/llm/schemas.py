from __future__ import annotations

from typing import Any, List

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MatcherOut(BaseModel):
    chosen_cv_id: str
    score: float
    reason: str


def _first_text(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list) and value:
            first = value[0]
            if isinstance(first, str) and first.strip():
                return first.strip()
            if isinstance(first, dict):
                nested = _first_text(
                    first.get("position"),
                    first.get("role"),
                    first.get("title"),
                    first.get("description"),
                )
                if nested:
                    return nested
    return ""


def _as_str_list(value: Any) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict):
            text = _first_text(
                item.get("description"),
                item.get("text"),
                item.get("bullet"),
                item.get("title"),
            )
            if text:
                out.append(text)
    return out


def normalize_experience_item(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {
        "company": str(raw.get("company") or "").strip(),
        "position": _first_text(
            raw.get("position"),
            raw.get("role"),
            raw.get("title"),
            raw.get("job_title"),
            raw.get("positions"),
            raw.get("roles"),
        ),
        "dates": _first_text(raw.get("dates"), raw.get("period"), raw.get("date")),
        "employment_type": _first_text(
            raw.get("employment_type"),
            raw.get("employmentType"),
            raw.get("type"),
        ),
        "bullets": _as_str_list(raw.get("bullets"))
        or _as_str_list(raw.get("achievements"))
        or _as_str_list(raw.get("responsibilities"))
        or _as_str_list(raw.get("highlights")),
    }


def _summary_text(value: Any) -> str:
    """El modelo a veces manda el resumen como lista de frases; str() lo dejaba como «['…', '…']»."""
    if isinstance(value, (list, tuple)):
        return " ".join(str(part).strip() for part in value if str(part).strip())
    return str(value or "").strip()


def normalize_optimizer_item(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    exp = raw.get("experience") or []
    if isinstance(exp, dict):
        exp = [exp]
    score = raw.get("match_score")
    if score is None:
        score = raw.get("match_percent") or 0
    return {
        "target_role": _first_text(raw.get("target_role"), raw.get("title")),
        "match_score": score,
        "summary": _summary_text(raw.get("summary")),
        "skills": _as_str_list(raw.get("skills")),
        "keywords": _as_str_list(raw.get("keywords")),
        "experience": [
            normalize_experience_item(item)
            for item in exp
            if isinstance(item, dict)
        ],
    }


class OptimizerExperienceOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    company: str
    position: str = ""
    dates: str = ""
    employment_type: str = ""
    bullets: List[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, value: Any) -> Any:
        return normalize_experience_item(value) if isinstance(value, dict) else value


class OptimizerOut(BaseModel):
    """Salida de cv-optimizer / perfil maestro (Gemini u OpenAI)."""

    model_config = ConfigDict(extra="ignore")

    target_role: str = ""
    match_score: float = 0
    summary: str = ""
    skills: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    experience: List[OptimizerExperienceOut] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, value: Any) -> Any:
        return normalize_optimizer_item(value) if isinstance(value, dict) else value

    @field_validator("match_score", mode="before")
    @classmethod
    def _score(cls, value: Any) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0


class TranslationOut(BaseModel):
    """Salida del paso de traducción validada (language_guard.repair_language)."""

    items: List[str] = Field(default_factory=list)
