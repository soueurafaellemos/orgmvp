from __future__ import annotations

"""B2.16.1 — interpretável, read-only, shadow historical recall.

This module does NOT alter candidate ranking, pricing, shortlists, persistence,
Requirement Truth, Human Review, or read_mode. Historical documentary evidence
is NOT proof of actual execution or suitability for a new job.
"""

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from project_requirement_response_truth_reader import (
    CHAMBINHO,
    JOVI,
    read_governed_response_truth,
)

VERSION = "V28.7.3B2.16.1"
MIN_QUERY_TOKEN_LENGTH = 5
MAX_MATCHED_CASES = 3
MAX_INPUT_CHARS = 16000

# Exclude high-frequency briefing vocabulary; do not treat it as relevance.
STOPWORDS = {
    "marca", "cliente", "projeto", "evento", "eventos", "acao", "acoes",
    "campanha", "campanhas", "experiencia", "experiencias", "publico",
    "entrega", "entregas", "realizar", "desenvolver", "produzir",
    "necessario", "necessaria", "objetivo", "objetivos", "principal",
    "atividade", "atividades", "comunicacao", "participantes",
    "empresa", "empresas", "pessoa", "pessoas", "etapa", "etapas",
    "produto", "produtos", "formato", "formatos", "possivel", "possiveis",
    "atencao", "espaco", "espacos",
}

CONTEXT_FIELDS = (
    "objective",
    "key_message",
    "expected_result",
    "mandatory_requirements",
    "operational_requirements",
    "desired_attributes",
    "deliverables",
)


def _normalize(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(character)
    )


def _terms(value: str) -> set[str]:
    raw = re.findall(r"[a-z0-9]+", _normalize(value))
    terms: set[str] = set()
    for token in raw:
        if len(token) < MIN_QUERY_TOKEN_LENGTH:
            continue
        if token in STOPWORDS:
            continue
        # Conservative, transparent plural normalization.
        if token.endswith("s") and len(token) > 6:
            token = token[:-1]
        if token not in STOPWORDS:
            terms.add(token)
    return terms


def _flatten(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, Mapping):
        return [
            text
            for key in ("name", "description", "title", "requirement")
            for text in _flatten(value.get(key))
        ]
    if isinstance(value, (list, tuple)):
        return [text for entry in value for text in _flatten(entry)]
    return []


def _query_text(brief: Mapping[str, Any]) -> str:
    # No brand, suppliers, price, or location: avoid specious association.
    values = [
        part
        for field in CONTEXT_FIELDS
        for part in _flatten(brief.get(field))
    ]
    return " ".join(values)[:MAX_INPUT_CHARS]


def match_documented_history(
    brief: Mapping[str, Any],
    historical_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Pure explanatory lexical intersection; no inferential confidence."""
    tokens = _terms(_query_text(brief))
    if not tokens:
        return {
            "status": "ABSTAIN_NO_DESCRIPTIVE_BRIEF",
            "query_term_count": 0,
            "matches": [],
            "score_affects_recommendations": False,
        }

    candidates: list[dict[str, Any]] = []
    for record in historical_records:
        if not isinstance(record, Mapping):
            continue
        source_text = " ".join(
            [
                str(record.get("title") or ""),
                str(record.get("obligation") or ""),
                *[
                    str(item.get("text") or "")
                    for item in (record.get("evidence") or [])
                    if isinstance(item, Mapping)
                ],
            ]
        )
        intersection = sorted(tokens & _terms(source_text))
        if not intersection:
            continue
        candidates.append({
            "source_project": "Festivalzinho Chambinho",
            "source_project_id": CHAMBINHO,
            "event_id": str(record.get("event_id") or ""),
            "requirement_id": str(record.get("requirement_id") or ""),
            "source_title": str(record.get("title") or ""),
            "documented_obligation": str(record.get("obligation") or ""),
            "overlapping_terms": intersection,
            "overlap_count": len(intersection),
            "evidence": [
                dict(item)
                for item in (record.get("evidence") or [])
                if isinstance(item, Mapping)
            ],
            "match_explanation": "Sobreposição textual verificável, sem equivalência semântica presumida.",
        })

    candidates.sort(
        key=lambda row: (
            -row["overlap_count"],
            row["source_title"].casefold(),
            row["event_id"],
        )
    )
    return {
        "status": (
            "SHADOW_TEXTUAL_SIGNALS_FOUND"
            if candidates else "ABSTAIN_NO_TEXTUAL_OVERLAP"
        ),
        "query_term_count": len(tokens),
        "matches": candidates[:MAX_MATCHED_CASES],
        "candidate_count": len(candidates),
        "score_affects_recommendations": False,
    }


def build_historical_recall_shadow(
    client: Any,
    brief: Mapping[str, Any],
) -> dict[str, Any]:
    """Reads B2.16.0R1 verified records; fail closed on either canary."""
    if not isinstance(brief, Mapping):
        raise TypeError("O briefing deve ser um mapeamento.")

    chambinho = read_governed_response_truth(client, CHAMBINHO)
    jovi = read_governed_response_truth(client, JOVI)

    if (
        chambinho.get("status") != "PASS_GOVERNED_CONSUMPTION"
        or jovi.get("status") != "PASS_GOVERNED_CONSUMPTION"
        or chambinho.get("counts", {}).get("verified_response") != 3
        or jovi.get("counts", {}).get("verified_response") != 0
        or chambinho.get("read_mode") != "shadow_compare"
        or jovi.get("read_mode") != "shadow_compare"
    ):
        return {
            "version": VERSION,
            "status": "BLOCKED_SOURCE_INTEGRITY",
            "blockers": sorted(set(
                list(chambinho.get("blockers") or [])
                + list(jovi.get("blockers") or [])
                + ["integridade_canarios_ou_shadow_compare"]
            )),
            "matches": [],
            "read_only": True,
            "score_affects_recommendations": False,
        }

    response = match_documented_history(brief, chambinho.get("records") or [])
    return {
        **response,
        "version": VERSION,
        "reference_projects_checked": 2,
        "source_status": "GOVERNED_RESPONSE_CONTRACT",
        "read_mode": "shadow_compare",
        "read_only": True,
        "no_new_truth_created": True,
        "source_execution_certified": False,
        "score_affects_recommendations": False,
    }
