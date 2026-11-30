from __future__ import annotations

"""B2.16.0R1: only read the reviewed, persisted Response Truth canary.

Read-only, fail-closed. This does not adjudicate Human Review, promote
recommendations, alter Requirement Truth, or change read_mode.
"""

from hashlib import sha256
from typing import Any, Mapping

VERSION = "V28.7.3B2.16.0R1"
CHAMBINHO = "0d9f1608-4bf7-4fd0-81ab-f303fdb0c136"
JOVI = "01415104-72f2-4b8e-aeca-2dd24c231a7d"
EXPECTED_CANARY_RUN = "49405ab0-bb66-51f3-a9d6-1c9ee16e3460"
EXPECTED_FINGERPRINT = "3b8e51f72b973634eea541e4387834c25700c2ccdb1667bfe75af3800b5e9a5f"
EXPECTED_CONTRACT = "V28.7.3B2.7.1"
EXPECTED_WRITER = "V28.7.3B2.15.3.2.1"

PROJECTS = {
    CHAMBINHO: {
        "name": "Festivalzinho Chambinho",
        "expected_requirements": 13,
        "expected_truth": 3,
    },
    JOVI: {
        "name": "Lançamento Jovi X300",
        "expected_requirements": 69,
        "expected_truth": 0,
    },
}

# Frozen identities verified independently by B2.15.5P3 (30/30 checks).
EXPECTED_CHAMBINHO = {
    "4b4f0c58-8a0c-5222-a627-c12239ec28fb": {
        "requirement_id": "40433db9-3b46-4d68-9add-18eb5d479ef8",
        "entity_id": "8ee4eb4f-a7f0-4c5b-a3af-20e1cca5f3a1",
        "signature": "5e10aa21557995b7ca4864fbd6cea22c006fad2d94124b85bd00c2c4ac068b90",
        "evidence_id": "7bfc9e2f-1bb6-416e-b9a8-f54034964e47",
        "text_sha256": "54e396148c4266d1899049afa483a0a0bd67943ebceeb8a5e30b09841fe5f5a3",
    },
    "faaf9a44-b8ed-5f9d-933b-5688d35e4819": {
        "requirement_id": "be3b3716-95bc-4689-b646-95cfe872988c",
        "entity_id": "eaf72d76-6d09-4bf9-9b70-bcb10af2487c",
        "signature": "ffea16d21e7549476a8f8b25283200f879b5ae174c813b4490ef7cd240d7e11a",
        "evidence_id": "7bfc9e2f-1bb6-416e-b9a8-f54034964e47",
        "text_sha256": "54e396148c4266d1899049afa483a0a0bd67943ebceeb8a5e30b09841fe5f5a3",
    },
    "fe35b053-3767-52d3-9105-38aa92f036fe": {
        "requirement_id": "cf0516d7-4cf4-49c2-94dd-858dd3ab907c",
        "entity_id": "24fe6aa2-9233-4b43-ab8d-f63f18b2a2af",
        "signature": "60ca0b23a8b4384503e291c22845e5c968086ab04fd8db78eab03cdeca1fb4be",
        "evidence_id": "884f4586-c46a-4624-9fa5-c89f63fc1f2e",
        "text_sha256": "6c3fe5350bb0d09ba2524ec63e0a417441e3bf8bb30688d1248001917119f537",
    },
}


def _data(query: Any) -> list[dict[str, Any]]:
    response = query.execute()
    raw = getattr(response, "data", None)
    if raw is None:
        raise RuntimeError("Consulta retornou resultado nulo; não tratar como ledger vazio.")
    if not isinstance(raw, list) or any(not isinstance(row, Mapping) for row in raw):
        raise RuntimeError("Formato inesperado de retorno do Supabase.")
    return [dict(row) for row in raw]


def _read_project(client: Any, table: str, project_id: str) -> list[dict[str, Any]]:
    return _data(client.table(table).select("*").eq("project_id", project_id).range(0, 999))


def _read_links(client: Any, event_ids: list[str]) -> list[dict[str, Any]]:
    if not event_ids:
        return []
    return _data(
        client.table("project_requirement_response_truth_evidence")
        .select("*").in_("event_id", event_ids).range(0, 999)
    )


def _read_runs(client: Any, run_ids: list[str]) -> list[dict[str, Any]]:
    if not run_ids:
        return []
    return _data(
        client.table("intelligence_runs")
        .select("id,status,pipeline_version,input_signature,metadata")
        .in_("id", run_ids).range(0, 999)
    )


def read_governed_response_truth(client: Any, project_id: str) -> dict[str, Any]:
    """Read and reconcile the exact Golden canaries, never write."""
    if project_id not in PROJECTS:
        raise ValueError("B2.16.0R1 aceita somente Chambinho e JOVI.")

    spec = PROJECTS[project_id]
    events = _read_project(client, "project_requirement_response_truth_events", project_id)
    current = _read_project(client, "project_requirement_response_current_truth", project_id)
    statuses = _read_project(client, "project_requirement_response_truth_status", project_id)
    cutovers = _data(
        client.table("project_domain_cutover_readiness")
        .select("project_id,domain_key,read_mode")
        .eq("project_id", project_id)
        .eq("domain_key", "requirements")
        .range(0, 2)
    )
    event_ids = [str(event.get("id") or "") for event in events]
    links = _read_links(client, event_ids)
    run_ids = sorted({
        str(event.get("source_run_id") or "")
        for event in events if event.get("source_run_id")
    })
    runs = _read_runs(client, run_ids)
    problems: list[str] = []

    if len(statuses) != spec["expected_requirements"]:
        problems.append("denominador_current_divergente")
    if len(events) != spec["expected_truth"]:
        problems.append("quantidade_de_eventos_fora_do_canario")
    if len(current) != spec["expected_truth"]:
        problems.append("quantidade_de_current_truth_fora_do_canario")
    if len(cutovers) != 1 or cutovers[0].get("read_mode") != "shadow_compare":
        problems.append("read_mode_fora_de_shadow_compare")

    verified = [s for s in statuses if s.get("response_truth_status") == "verified_response"]
    pending = [s for s in statuses if s.get("response_truth_status") == "no_persisted_response_truth"]
    if len(verified) != len(events) or len(pending) != len(statuses) - len(events):
        problems.append("status_de_resposta_nao_conciliado")

    if len(set(event_ids)) != len(events) or any(not value for value in event_ids):
        problems.append("id_de_evento_duplicado_ou_vazio")
    signatures = [str(event.get("event_signature") or "") for event in events]
    if len(set(signatures)) != len(events) or any(not value for value in signatures):
        problems.append("event_signature_duplicada_ou_vazia")

    current_by_id = {str(row.get("response_truth_event_id") or ""): row for row in current}
    if len(current_by_id) != len(current):
        problems.append("current_truth_event_id_duplicado")
    status_by_entity = {str(row.get("requirement_entity_id") or ""): row for row in statuses}
    if len(status_by_entity) != len(statuses):
        problems.append("requirement_entity_id_status_duplicado")

    link_by_event: dict[str, list[dict[str, Any]]] = {}
    for link in links:
        link_by_event.setdefault(str(link.get("event_id") or ""), []).append(link)
    if any(eid not in event_ids for eid in link_by_event):
        problems.append("evidence_aponta_para_evento_fora_do_projeto")

    if project_id == CHAMBINHO:
        if set(event_ids) != set(EXPECTED_CHAMBINHO):
            problems.append("identidade_exata_dos_eventos_divergente")
        if len(links) != 3:
            problems.append("quantidade_de_evidence_links_fora_do_canario")
        if run_ids != [EXPECTED_CANARY_RUN] or len(runs) != 1:
            problems.append("source_run_id_nao_conciliado")
        else:
            run = runs[0]
            if (
                str(run.get("id") or "") != EXPECTED_CANARY_RUN
                or run.get("status") != "completed"
                or run.get("pipeline_version") != EXPECTED_WRITER
                or run.get("input_signature") != EXPECTED_FINGERPRINT
            ):
                problems.append("auditoria_do_writer_nao_corresponde_ao_canario")
    elif events or links or runs:
        problems.append("jovi_nao_e_mais_controle_negativo")

    records: list[dict[str, Any]] = []
    for event in events:
        eid = str(event.get("id") or "")
        entity_id = str(event.get("requirement_entity_id") or "")
        expected = EXPECTED_CHAMBINHO.get(eid) if project_id == CHAMBINHO else None
        support = link_by_event.get(eid, [])
        crt = current_by_id.get(eid)
        status = status_by_entity.get(entity_id)
        provenance = event.get("provenance_snapshot") or {}

        if not isinstance(provenance, Mapping):
            problems.append(f"proveniencia_invalida:{eid}")
            provenance = {}
        if expected and (
            str(event.get("requirement_id") or "") != expected["requirement_id"]
            or entity_id != expected["entity_id"]
            or str(event.get("event_signature") or "") != expected["signature"]
            or str(event.get("source_run_id") or "") != EXPECTED_CANARY_RUN
        ):
            problems.append(f"identidade_ou_proveniencia_do_evento_divergente:{eid}")

        if (
            not crt
            or str(crt.get("requirement_entity_id") or "") != entity_id
            or crt.get("response_truth_state") != "verified_response"
        ):
            problems.append(f"current_truth_nao_conciliado:{eid}")
        if not status or status.get("response_truth_status") != "verified_response":
            problems.append(f"requirement_status_nao_conciliado:{eid}")
        if (
            event.get("truth_state") != "verified_response"
            or event.get("event_action") != "assertion"
            or event.get("provenance_type") != "governed_response_contract"
            or event.get("actor_type") != "system_contract"
            or event.get("human_review_id") is not None
            or event.get("source_contract_version") != EXPECTED_CONTRACT
        ):
            problems.append(f"origem_ou_estado_invalido:{eid}")
        if len(support) != 1:
            problems.append(f"evidence_nao_conciliada:{eid}")

        evidence_display: list[dict[str, Any]] = []
        for link in support:
            snapshot = link.get("evidence_snapshot") or {}
            if not isinstance(snapshot, Mapping):
                problems.append(f"evidence_snapshot_formato_invalido:{eid}")
                snapshot = {}
            evidence_text = str(snapshot.get("evidence_text") or "")
            evidence_sha = sha256(evidence_text.encode("utf-8")).hexdigest()
            if (
                not evidence_text
                or evidence_sha != snapshot.get("evidence_text_sha256")
                or (expected is not None and (
                    str(link.get("evidence_unit_id") or "") != expected["evidence_id"]
                    or evidence_sha != expected["text_sha256"]
                ))
                or link.get("evidence_role") != "supports"
                or link.get("verdict") != "verified_response"
                or not str(link.get("entailment_status") or "").startswith("SUPPORTED_")
            ):
                problems.append(f"evidence_snapshot_invalido:{eid}")
            evidence_display.append({
                "unit_id": str(link.get("evidence_unit_id") or ""),
                "locator": str(snapshot.get("evidence_locator") or ""),
                "text": evidence_text,
                "entailment_status": str(link.get("entailment_status") or ""),
            })

        records.append({
            "event_id": eid,
            "requirement_id": str(event.get("requirement_id") or ""),
            "title": str(provenance.get("requirement_title") or ""),
            "obligation": str(provenance.get("canonical_obligation_text") or ""),
            "source_contract_version": str(event.get("source_contract_version") or ""),
            "event_signature": str(event.get("event_signature") or ""),
            "evidence": evidence_display,
        })

    if any(len(items) >= 1000 for items in (events, current, statuses, links, runs)):
        problems.append("paginacao_nao_suportada_no_canario")

    problems = sorted(set(problems))
    return {
        "version": VERSION,
        "project_id": project_id,
        "project_name": spec["name"],
        "status": (
            "PASS_GOVERNED_CONSUMPTION"
            if not problems else "BLOCKED_GOVERNED_CONSUMPTION"
        ),
        "blockers": problems,
        "counts": {
            "requirements_current": len(statuses),
            "verified_response": len(verified),
            "no_persisted_response_truth": len(pending),
            "current_response_truth": len(current),
            "persisted_events": len(events),
            "evidence_links": len(links),
        },
        "records": records if not problems else [],
        "read_mode": (
            "shadow_compare"
            if len(cutovers) == 1 and cutovers[0].get("read_mode") == "shadow_compare"
            else "unknown"
        ),
        "read_only": True,
        "truth_write_performed": False,
        "machine_recommendation_promoted": False,
    }
