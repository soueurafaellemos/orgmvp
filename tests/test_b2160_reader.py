from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from project_requirement_response_truth_reader import (
    CHAMBINHO, JOVI, EXPECTED_CANARY_RUN, EXPECTED_FINGERPRINT,
    read_governed_response_truth,
)


class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def select(self, *args):
        return self

    def eq(self, field, value):
        self.rows = [row for row in self.rows if str(row.get(field)) == str(value)]
        return self

    def in_(self, field, values):
        self.rows = [row for row in self.rows if str(row.get(field)) in set(map(str, values))]
        return self

    def range(self, low, high):
        self.rows = self.rows[low:high + 1]
        return self

    def execute(self):
        return FakeResponse(self.rows)


class FakeClient:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return FakeQuery(list(self.tables[name]))


def _client():
    baseline = ROOT / "baselines" / (
        "NAVE_B2_15_2_1_RESPONSE_TRUTH_PROJECTION_"
        "0d9f1608-4bf7-4fd0-81ab-f303fdb0c136.json"
    )
    golden = json.loads(baseline.read_text(encoding="utf-8"))
    assert len(golden["event_plans"]) == 3

    events, links, current, statuses = [], [], [], []
    for plan in golden["event_plans"]:
        event_id = plan["projected_event_id"]
        events.append({**plan, "id": event_id, "source_run_id": EXPECTED_CANARY_RUN})
        current.append({
            "response_truth_event_id": event_id,
            "project_id": CHAMBINHO,
            "requirement_entity_id": plan["requirement_entity_id"],
            "response_truth_state": "verified_response",
        })
        statuses.append({
            "project_id": CHAMBINHO,
            "requirement_id": plan["requirement_id"],
            "requirement_entity_id": plan["requirement_entity_id"],
            "response_truth_status": "verified_response",
        })
        for link in plan["evidence_links"]:
            links.append({**link, "event_id": event_id})

    for index in range(10):
        statuses.append({
            "project_id": CHAMBINHO,
            "requirement_id": f"unverified{index}",
            "requirement_entity_id": f"unverified_entity{index}",
            "response_truth_status": "no_persisted_response_truth",
        })
    for index in range(69):
        statuses.append({
            "project_id": JOVI,
            "requirement_id": f"jovi_req{index}",
            "requirement_entity_id": f"jovi_entity{index}",
            "response_truth_status": "no_persisted_response_truth",
        })

    return FakeClient({
        "project_requirement_response_truth_events": events,
        "project_requirement_response_truth_evidence": links,
        "project_requirement_response_current_truth": current,
        "project_requirement_response_truth_status": statuses,
        "project_domain_cutover_readiness": [
            {"project_id": item, "domain_key": "requirements", "read_mode": "shadow_compare"}
            for item in (CHAMBINHO, JOVI)
        ],
        "intelligence_runs": [{
            "id": EXPECTED_CANARY_RUN,
            "status": "completed",
            "pipeline_version": "V28.7.3B2.15.3.2.1",
            "input_signature": EXPECTED_FINGERPRINT,
            "metadata": {},
        }],
    })


def test_chambinho_reader():
    result = read_governed_response_truth(_client(), CHAMBINHO)
    assert result["status"] == "PASS_GOVERNED_CONSUMPTION", result["blockers"]
    assert result["counts"] == {
        "requirements_current": 13,
        "verified_response": 3,
        "no_persisted_response_truth": 10,
        "current_response_truth": 3,
        "persisted_events": 3,
        "evidence_links": 3,
    }
    assert len(result["records"]) == 3
    assert result["read_only"] is True


def test_jovi_control():
    result = read_governed_response_truth(_client(), JOVI)
    assert result["status"] == "PASS_GOVERNED_CONSUMPTION", result["blockers"]
    assert result["counts"]["requirements_current"] == 69
    assert result["counts"]["verified_response"] == 0
    assert result["records"] == []


def test_tampered_evidence_blocks():
    fake = _client()
    link = fake.tables["project_requirement_response_truth_evidence"][0]
    link["evidence_snapshot"] = {
        **link["evidence_snapshot"],
        "evidence_text": "invalid replacement",
    }
    result = read_governed_response_truth(fake, CHAMBINHO)
    assert result["status"] == "BLOCKED_GOVERNED_CONSUMPTION"
    assert result["records"] == []


def test_extra_event_blocks():
    fake = _client()
    fake.tables["project_requirement_response_truth_events"].append({
        **fake.tables["project_requirement_response_truth_events"][0],
        "id": "unexpected-event",
    })
    result = read_governed_response_truth(fake, CHAMBINHO)
    assert result["status"] == "BLOCKED_GOVERNED_CONSUMPTION"
    assert result["records"] == []


def test_event_identity_substitution_blocks():
    fake = _client()
    fake.tables["project_requirement_response_truth_events"][0][
        "event_signature"
    ] = "another-signature"
    result = read_governed_response_truth(fake, CHAMBINHO)
    assert result["status"] == "BLOCKED_GOVERNED_CONSUMPTION"
    assert any(
        "identidade_ou_proveniencia_do_evento_divergente" in blocker
        for blocker in result["blockers"]
    )


def test_self_consistent_but_unreviewed_evidence_blocks():
    fake = _client()
    link = fake.tables["project_requirement_response_truth_evidence"][0]
    link["evidence_unit_id"] = "wrong-evidence-unit-id"
    text = "replacement"
    link["evidence_snapshot"]["evidence_text"] = text
    link["evidence_snapshot"]["evidence_text_sha256"] = hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()
    result = read_governed_response_truth(fake, CHAMBINHO)
    assert result["status"] == "BLOCKED_GOVERNED_CONSUMPTION"
    assert result["records"] == []


if __name__ == "__main__":
    for check in (
        test_chambinho_reader,
        test_jovi_control,
        test_tampered_evidence_blocks,
        test_extra_event_blocks,
        test_event_identity_substitution_blocks,
        test_self_consistent_but_unreviewed_evidence_blocks,
    ):
        check()
        print("PASS", check.__name__)
