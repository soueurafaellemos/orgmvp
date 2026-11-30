from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from project_requirement_historical_recall_shadow import (
    CHAMBINHO, JOVI, match_documented_history,
    build_historical_recall_shadow, _terms,
)


def _record():
    return {
        "event_id": "reviewed-event",
        "requirement_id": "reviewed-requirement",
        "title": "Brindes",
        "obligation": "Brindes para oficina criativa",
        "evidence": [{
            "locator": "page 31",
            "text": "Oficinas criativas com brindes para os visitantes."
        }],
    }


def _governed(status="PASS_GOVERNED_CONSUMPTION", verified=3, read_mode="shadow_compare"):
    return {
        "status": status, "counts": {"verified_response": verified},
        "read_mode": read_mode, "records": [_record()],
        "blockers": [] if status == "PASS_GOVERNED_CONSUMPTION" else ["bad_source"]
    }


def test_terms_normalize_portuguese_accents_and_plurals():
    tokens = _terms("Brindes e oficinas criativas. EXPERIÊNCIAS")
    assert "brinde" in tokens
    assert "oficina" in tokens
    assert "criativa" in tokens
    assert "experiencia" not in tokens


def test_specific_brief_returns_provenance_not_score():
    result = match_documented_history(
        {"objective": "Criar brindes com oficinas criativas"},
        [_record()],
    )
    assert result["status"] == "SHADOW_TEXTUAL_SIGNALS_FOUND"
    assert len(result["matches"]) == 1
    assert result["matches"][0]["event_id"] == "reviewed-event"
    assert "brinde" in result["matches"][0]["overlapping_terms"]
    assert result["score_affects_recommendations"] is False


def test_generic_brief_abstains():
    result = match_documented_history(
        {"objective": "Projeto de evento para a marca com público e campanha"},
        [_record()],
    )
    assert result["status"] == "ABSTAIN_NO_DESCRIPTIVE_BRIEF"
    assert not result["matches"]


def test_no_match_abstains():
    result = match_documented_history(
        {"objective": "Instalar hologramas e drones noturnos"},
        [_record()],
    )
    assert result["status"] == "ABSTAIN_NO_TEXTUAL_OVERLAP"
    assert not result["matches"]


def test_does_not_query_beyond_governed_canaries():
    def reader(client, project_id):
        if project_id == CHAMBINHO:
            return _governed(verified=3)
        if project_id == JOVI:
            return _governed(verified=0)
        raise AssertionError("unexpected project")

    with patch(
        "project_requirement_historical_recall_shadow.read_governed_response_truth",
        side_effect=reader,
    ) as spy:
        result = build_historical_recall_shadow(
            object(), {"objective": "Oficinas criativas e brindes"}
        )

    assert spy.call_count == 2
    assert result["status"] == "SHADOW_TEXTUAL_SIGNALS_FOUND"
    assert result["read_only"] and result["no_new_truth_created"]
    assert result["source_execution_certified"] is False


def test_source_integrity_blocked():
    def reader(client, project_id):
        return _governed(
            status="BLOCKED_GOVERNED_CONSUMPTION",
            verified=3,
        ) if project_id == CHAMBINHO else _governed(verified=0)

    with patch(
        "project_requirement_historical_recall_shadow.read_governed_response_truth",
        side_effect=reader,
    ):
        result = build_historical_recall_shadow(
            object(), {"objective": "Brindes e oficinas"}
        )
    assert result["status"] == "BLOCKED_SOURCE_INTEGRITY"
    assert result["matches"] == []
    assert result["score_affects_recommendations"] is False


def test_jovi_negative_control_required():
    def reader(client, project_id):
        return _governed(verified=3) if project_id == CHAMBINHO else _governed(verified=1)

    with patch(
        "project_requirement_historical_recall_shadow.read_governed_response_truth",
        side_effect=reader,
    ):
        result = build_historical_recall_shadow(
            object(), {"objective": "Brindes e oficinas"}
        )
    assert result["status"] == "BLOCKED_SOURCE_INTEGRITY"
    assert not result["matches"]


if __name__ == "__main__":
    for test in (
        test_terms_normalize_portuguese_accents_and_plurals,
        test_specific_brief_returns_provenance_not_score,
        test_generic_brief_abstains,
        test_no_match_abstains,
        test_does_not_query_beyond_governed_canaries,
        test_source_integrity_blocked,
        test_jovi_negative_control_required,
    ):
        test()
        print("PASS", test.__name__)
