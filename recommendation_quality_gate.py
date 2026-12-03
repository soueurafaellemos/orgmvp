from __future__ import annotations

"""B2.17 incident containment: evidence-aware category-separated catalog matching.

Read-only. No changes to DB, Source Truth, historical memory or LLM output.
This is NOT creative ideation: unmatched briefing fronts must remain explicit gaps.
"""

from collections.abc import Mapping
from typing import Any

import pandas as pd

from recommendation_engine import (
    _candidate_text,
    normalize_text,
    score_candidates,
    tokens,
)

VERSION = "V28.7.3B2.17.0-R1"
CATEGORY_ORDER = ("activation", "venue", "product")
CATEGORY_LABELS = {
    "activation": "Ativações, soluções e serviços",
    "venue": "Locais e espaços",
    "product": "Brindes e produtos",
}
GENERIC_SCOPE_TERMS = {
    "alem", "casa", "casas", "evento", "eventos", "marca", "marcas",
    "cliente", "clientes", "pessoa", "pessoas", "publico", "convidados",
    "projeto", "projetos", "objetivo", "objetivos", "entrega", "entregas",
    "solucao", "solucoes", "servico", "servicos", "experiencia",
    "experiencias", "brinde", "brindes", "produto", "produtos",
    "kit", "kits", "item", "itens", "unidade", "unidades",
    "producao", "criacao", "novo", "nova", "principal",
    "geral", "gerais", "organizacao", "agencia", "acao", "acoes",
    "criativo", "criativa", "criativos", "criativas",
}


def _flatten(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, Mapping):
        return [
            text
            for key in ("name", "category", "notes", "description", "title")
            for text in _flatten(value.get(key))
        ]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _flatten(item)]
    return []


def _specific_terms(value: str) -> set[str]:
    raw = tokens(value)
    # Converge conservative plural forms such as 'moleskines'/'moleskine'.
    normalized = {
        token[:-1] if token.endswith("s") and len(token) > 6 else token
        for token in raw
    }
    return normalized - GENERIC_SCOPE_TERMS


def _scope_terms(brief: dict[str, Any], category: str) -> set[str]:
    deliverables = brief.get("deliverables") or []
    if category == "product":
        relevant = []
        for d in deliverables:
            if not isinstance(d, Mapping):
                continue
            combined = " ".join(_flatten(d))
            key = normalize_text(combined)
            if any(x in key for x in ("brinde", "kit", "produto", "gift", "press kit", "moleskine")):
                relevant.extend(_flatten(d))
        source = " ".join(relevant)
    else:
        source = " ".join(
            part for field in (
                "deliverables", "operational_requirements",
                "mandatory_requirements", "agenda_items", "event_format",
                "expected_result", "desired_attributes",
            ) for part in _flatten(brief.get(field))
        )
    return _specific_terms(source)


def _relevance_qualified(row: dict[str, Any], terms: set[str]) -> bool:
    if not terms:
        return False
    name = _specific_terms(str(row.get("name") or ""))
    classification = _specific_terms(
        " ".join(str(row.get(k) or "") for k in ("category", "category_nave"))
    )
    all_words = _specific_terms(_candidate_text(row))
    overlaps = terms & all_words

    # A single descriptive hit on the item name is demonstrable. Other
    # matches must have at least two distinct terms, avoiding generic blurbs.
    return bool(terms & name) or (
        bool(terms & classification) and len(overlaps) >= 2
    ) or len(overlaps) >= 2


def _venue_qualified(row: dict[str, Any], brief: dict[str, Any]) -> bool:
    status = str(row.get("coverage_status") or "")
    if brief.get("location_city"):
        if status != "Local exato":
            return False
    elif brief.get("location_state"):
        if status not in ("Local exato", "Mesmo estado"):
            return False
    else:
        # Geographic evidence is a minimum requirement for a venue shortlist.
        return False

    try:
        people = float(brief.get("audience_quantity") or 0)
        capacity = float(row.get("capacity") or 0)
    except (TypeError, ValueError):
        return False
    if people > 0 and capacity > 0 and capacity < people:
        return False
    # Unknown capacity stays a possible venue, never a confirmed fit.
    return True


def _scoped_brief(brief: dict[str, Any], category: str) -> dict[str, Any]:
    scoped = dict(brief)
    scoped["desired_types"] = [category]
    # The whole-event budget cannot prove item-level affordability.
    if brief.get("briefing_profile") == "Projeto único estruturado":
        scoped["budget_total_brl"] = None
    if category == "product":
        # Do not make every gift relevant via the event's global narrative.
        scoped["objective"] = " ".join(_flatten(brief.get("deliverables")))
        scoped["audience_profile"] = ""
        scoped["source_summary"] = ""
        scoped["keywords"] = []
        scoped["desired_attributes"] = []
    elif category == "activation":
        scoped["source_summary"] = ""
        scoped["keywords"] = []
    else:
        scoped["source_summary"] = ""
        scoped["keywords"] = []
    return scoped


def rank_with_coverage(
    candidates: pd.DataFrame,
    brief: dict[str, Any],
    *,
    limit: int = 12,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Return diverse, explained candidates plus explicit unserved categories.

    Never fills a category with poorly matching catalog items. The budget
    score is retained as a heuristic, not proof of commercial viability.
    """
    if not isinstance(brief, dict):
        raise TypeError("Briefing inválido.")
    if not isinstance(candidates, pd.DataFrame):
        raise TypeError("Base de candidatos inválida.")

    requested = [
        category for category in CATEGORY_ORDER
        if category in set(brief.get("desired_types") or [])
    ]
    per_type: dict[str, list[dict[str, Any]]] = {}
    report: list[dict[str, Any]] = []

    for category in requested:
        pool = (
            candidates[candidates["item_type"] == category]
            if "item_type" in candidates.columns
            else pd.DataFrame()
        )
        pool_size = len(pool)
        terms = _scope_terms(brief, category)
        scored = score_candidates(
            pool, _scoped_brief(brief, category),
            limit=max(pool_size, 1),
        )
        qualifying: list[dict[str, Any]] = []
        for row in scored.to_dict("records"):
            if category == "venue":
                valid = _venue_qualified(row, brief)
            else:
                valid = _relevance_qualified(row, terms)
            if valid:
                qualifying.append(row)
        if brief.get("briefing_profile") == "Projeto único estruturado":
            for row in qualifying:
                row["reason"] = str(row.get("reason") or "").replace(
                    "Budget total não informado; avaliação financeira neutra.",
                    "Budget por frente não alocado; avaliação financeira inconclusiva.",
                )
                row["warnings"] = list(row.get("warnings") or []) + [
                    "O orçamento do evento não é verba aprovada para este item."
                ]
        per_type[category] = qualifying
        report.append({
            "category": category,
            "label": CATEGORY_LABELS[category],
            "catalog_candidates": pool_size,
            "context_terms": len(terms) if category != "venue" else None,
            "qualified": len(qualifying),
            "displayed": 0,
            "status": (
                "CANDIDATES_REQUIRE_VALIDATION"
                if qualifying else
                "GAP_NO_CATALOG_ITEMS"
                if pool_size == 0 else
                "GAP_NO_RELEVANT_ITEMS"
            ),
            "explanation": (
                "Os locais dependem de confirmação de capacidade, disponibilidade e orçamento."
                if category == "venue" else
                "Correspondência lexical específica; não prova capacidade ou adequação operacional."
            ),
        })

    if not requested:
        return pd.DataFrame(), report

    output: list[dict[str, Any]] = []
    slots = {category: 0 for category in requested}
    # Equal first pass to prevent a gift-heavy catalog from crowding out venues.
    fair_share = max(0, limit // len(requested))
    for category in requested:
        selected = per_type[category][:fair_share]
        output.extend(selected)
        slots[category] += len(selected)

    # Remaining seats may go to strong candidates; no weak-match filler.
    while len(output) < limit:
        next_rows = []
        for category in requested:
            position = slots[category]
            if position < len(per_type[category]):
                next_rows.append((category, per_type[category][position]))
        if not next_rows:
            break
        category, candidate = max(
            next_rows,
            key=lambda pair: (
                float(pair[1].get("total_score") or 0),
                -requested.index(pair[0]),
            ),
        )
        output.append(candidate)
        slots[category] += 1

    for entry in report:
        entry["displayed"] = slots[entry["category"]]

    if not output:
        return pd.DataFrame(), report

    ranked = []
    # Keep types grouped, each type ordered by its score, not a cross-type
    # score comparison without calibrated evidence.
    for category in requested:
        rows = [row for row in output if row.get("item_type") == category]
        rows.sort(key=lambda row: float(row.get("total_score") or 0), reverse=True)
        ranked.extend(rows)
    for index, row in enumerate(ranked, start=1):
        row["rank"] = index
        row["review_status"] = "candidate_only_not_validated"
    return pd.DataFrame(ranked), report
