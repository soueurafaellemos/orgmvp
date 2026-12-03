from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from recommendation_quality_gate import (
    _specific_terms,
    _scope_terms,
    _venue_qualified,
    rank_with_coverage,
)


GIS = {
    "briefing_profile": "Projeto único estruturado",
    "objective": "Posicionar Bradesco GIS como casa de investimentos",
    "audience_quantity": 500,
    "budget_total_brl": 3000000,
    "location_city": "São Paulo",
    "location_state": "SP",
    "desired_types": ["product", "activation", "venue"],
    "deliverables": [
        {"name": "Naming do evento", "category": "Branding"},
        {"name": "Aplicativo do evento", "category": "Tecnologia"},
        {"name": "Brindes", "category": "Produtos", "notes": "Mini moleskines para convidados"},
    ],
    "operational_requirements": [
        "Credenciamento facial",
        "Plenária principal para 500 pessoas",
        "Serviço de A&B para o evento",
    ],
    "agenda_items": ["Simulador Patrimônio 2045", "Painel sobre sucessão familiar"],
}


def sample_candidates() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "item_type": "product", "item_id": "wine", "name": "Kit Vinho 6 Peças",
            "description": "Saca-rolhas, casa e além. Brinde corporativo",
            "category": "Brindes", "total_score": 95, "relevance_score": 8,
            "coverage_status": "Cobertura não cadastrada",
        },
        {
            "item_type": "product", "item_id": "moleskine", "name": "Caderno Moleskine",
            "description": "Caderno de anotações de presente",
            "category": "Brindes", "total_score": 65, "relevance_score": 8,
            "coverage_status": "Cobertura não cadastrada",
        },
        {
            "item_type": "activation", "item_id": "simulator", "name": "Simulador Patrimônio",
            "description": "Simulador interativo para clientes",
            "category": "Tecnologia", "total_score": 70, "relevance_score": 8,
            "coverage_status": "Cobertura não cadastrada",
        },
        {
            "item_type": "activation", "item_id": "generic", "name": "Brinde Campanha",
            "description": "Ativação de campanha genérica",
            "category": "Eventos", "total_score": 94, "relevance_score": 4,
            "coverage_status": "Cobertura não cadastrada",
        },
        {
            "item_type": "venue", "item_id": "sp", "name": "Centro de Eventos",
            "description": "Local", "category": "Espaço", "capacity": 650,
            "total_score": 65, "relevance_score": 0,
            "coverage_status": "Local exato",
        },
        {
            "item_type": "venue", "item_id": "out", "name": "Local em Santos",
            "description": "Local", "category": "Espaço", "capacity": 850,
            "total_score": 98, "relevance_score": 0,
            "coverage_status": "Mesmo estado",
        },
    ])


def _scorer(pool, scoped, *, limit):
    assert scoped.get("budget_total_brl") is None, (
        "Full-event BRL 3M must not be treated as an item's budget."
    )
    return pool.sort_values("total_score", ascending=False).head(limit).copy()


def test_gis_ranking_covers_services_venues_products_and_rejects_wine():
    candidates = sample_candidates()
    with patch("recommendation_quality_gate.score_candidates", side_effect=_scorer):
        ranked, report = rank_with_coverage(candidates, GIS, limit=12)
    assert ranked["item_id"].tolist() == ["simulator", "sp", "moleskine"]
    assert "wine" not in ranked["item_id"].tolist()
    assert [r["category"] for r in report] == ["activation", "venue", "product"]
    assert [r["qualified"] for r in report] == [1, 1, 1]
    assert all(r["status"] == "CANDIDATES_REQUIRE_VALIDATION" for r in report)
    assert ranked["rank"].tolist() == [1, 2, 3]
    assert "verba aprovada" in ranked.iloc[0]["warnings"][-1]


def test_weak_generic_tokens_do_not_qualify_gifts():
    assert "alem" not in _specific_terms("além da casa do cliente")
    assert "casa" not in _specific_terms("além da casa do cliente")
    brief = {**GIS, "deliverables": [{"name": "Brindes", "category": "Produtos"}]}
    with patch("recommendation_quality_gate.score_candidates", side_effect=_scorer):
        ranked, report = rank_with_coverage(sample_candidates(), brief)
    assert "wine" not in ranked.get("item_id", pd.Series(dtype=str)).tolist()
    assert report[-1]["qualified"] == 0
    assert report[-1]["status"] == "GAP_NO_RELEVANT_ITEMS"


def test_no_venue_outside_city_and_no_insufficient_capacity():
    assert not _venue_qualified(
        {"coverage_status": "Mesmo estado", "capacity": 2000}, GIS
    )
    assert not _venue_qualified(
        {"coverage_status": "Local exato", "capacity": 150}, GIS
    )
    assert _venue_qualified(
        {"coverage_status": "Local exato", "capacity": 650}, GIS
    )


def test_explicit_gap_when_catalog_has_no_services_or_venues():
    only_gifts = sample_candidates().query("item_type == 'product'")
    with patch("recommendation_quality_gate.score_candidates", side_effect=_scorer):
        ranked, report = rank_with_coverage(only_gifts, GIS)
    assert report[0]["status"] == "GAP_NO_CATALOG_ITEMS"
    assert report[1]["status"] == "GAP_NO_CATALOG_ITEMS"
    assert all(x.get("item_type") == "product" for x in ranked.to_dict("records"))


def test_fair_division_does_not_promote_incompatible_venue():
    cases = sample_candidates()
    with patch("recommendation_quality_gate.score_candidates", side_effect=_scorer):
        ranked, _ = rank_with_coverage(cases, GIS, limit=2)
    assert set(ranked["item_type"]) == {"activation", "venue"}
    assert all(c in {"simulator", "sp"} for c in ranked["item_id"])


def test_no_requested_categories_no_claims():
    ranked, report = rank_with_coverage(sample_candidates(), {**GIS, "desired_types": []})
    assert ranked.empty
    assert report == []


def test_plural_matches_singular_specific_deliverable():
    assert "moleskine" in _scope_terms(GIS, "product")
