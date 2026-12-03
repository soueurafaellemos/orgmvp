from __future__ import annotations

import hashlib
import os
from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from branding import (
    NAVE_APP_ICON,
    apply_nave_branding,
    page_header,
)

from runtime_ui import report_service_error, require_app_access

from adaptive_briefing import (
    DELIVERABLE_COLUMNS,
    EXECUTION_COLUMNS,
    METRIC_COLUMNS,
    PRODUCT_COLUMNS,
    PROFILE_OPTIONS,
    REFERENCE_COLUMNS,
    comma_list,
    dataframe_records,
    lines_to_list,
    list_to_comma,
    list_to_lines,
    records_dataframe,
)
from briefing_diagnostic import (
    build_diagnostic,
    generate_service_agenda,
)
from briefing_pdf import build_internal_briefing_pdf
from document_io import prepare_documents
from execution_recommendation import (
    score_execution_recommendations,
)
from exporters import format_pt_br_number
from gemini_extractor import (
    GeminiQuotaError,
    parse_recommendation_brief,
    parse_recommendation_sources,
)
from recommendation_quality_gate import rank_with_coverage
from recommendation_shortlist_pdf import (
    build_recommendation_shortlist_pdf,
)
from media_library import (
    download_media_bytes,
    fetch_primary_media_assets,
    fetch_primary_media_urls,
)
from supabase_db import (
    fetch_knowledge_item,
    fetch_recommendation_candidates,
    get_supabase_client,
    save_recommendation,
)


st.set_page_config(
    page_title="NAVE by VOE | Analisar e recomendar",
    page_icon=NAVE_APP_ICON,
    layout="wide",
    initial_sidebar_state="expanded",
)

if not require_app_access():
    st.stop()

apply_nave_branding()
page_header(
    "Analisar e recomendar",
    "Qualifique o briefing e conecte as necessidades do projeto "
    "ao repertório disponível na base.",
)

try:
    gemini_key = st.secrets.get("GEMINI_API_KEY", "")
    supabase_url = st.secrets.get("SUPABASE_URL", "")
    supabase_key = st.secrets.get(
        "SUPABASE_SECRET_KEY",
        st.secrets.get("SUPABASE_SERVICE_ROLE_KEY", ""),
    )
except Exception:
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    supabase_url = os.getenv("SUPABASE_URL", "")
    supabase_key = (
        os.getenv("SUPABASE_SECRET_KEY", "")
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    )

if not gemini_key or not supabase_url or not supabase_key:
    st.error(
        "Os serviços necessários não estão disponíveis. "
        "Consulte a área de Administração."
    )
    st.stop()

client = get_supabase_client(supabase_url, supabase_key)

try:
    default_model = st.secrets.get(
        "GEMINI_MODEL",
        "gemini-3.5-flash-lite",
    )
except Exception:
    default_model = os.getenv(
        "GEMINI_MODEL",
        "gemini-3.5-flash-lite",
    )

model = st.session_state.get(
    "nave_model",
    default_model,
)

type_labels = {
    "product": "Brindes / produtos / press kits",
    "activation": "Soluções / ativações / serviços",
    "venue": "Locais / espaços",
}

campaign_options = [
    "Evento",
    "Promoção",
    "Ativação",
    "Incentivo",
    "Stand / feira",
    "Campanha 360º",
    "Digital",
    "Endomarketing",
]

service_options = [
    "Criação",
    "Arte-final",
    "Planejamento",
    "3D",
    "Produção",
    "Pré-produção",
]

production_options = [
    "VOE",
    "Cliente",
    "Fornecedor",
]

currency_options = [
    "BRL",
    "USD",
    "EUR",
    "Outro",
    "Não informado",
]

budget_status_options = [
    "Confirmado",
    "Estimado",
    "Parcial / saldo restante",
    "Não necessário",
    "Não informado",
]

competition_options = [
    "Sim",
    "Não",
    "Não informado",
]


def _set_default_state() -> None:
    defaults = {
        "rec_profile": "Entrega simples",
        "rec_profile_reason": "",
        "rec_project_name": "",
        "rec_client_brand": "",
        "rec_event_name": "",
        "rec_objective": "",
        "rec_audience_profile": "",
        "rec_quantity": 0,
        "rec_budget_total": 0.0,
        "rec_city": "",
        "rec_state": "",
        "rec_event_date": None,
        "rec_delivery_date": None,
        "rec_available_days": 0,
        "rec_desired_types": ["product"],
        "rec_desired_attributes": "",
        "rec_restrictions": "",
        "rec_key_message": "",
        "rec_expected_result": "",
        "rec_event_format": "",
        "rec_briefing_paste": "",
        "rec_job_code": "",
        "rec_job_folder": "",
        "rec_account_manager": "",
        "rec_client_contacts": "",
        "rec_competition_status": "Não informado",
        "rec_competitors": "",
        "rec_campaign_types": [],
        "rec_agency_services": [],
        "rec_production_responsibility": [],
        "rec_budget_currency": "BRL",
        "rec_budget_status": "Não informado",
        "rec_budget_scope": "",
        "rec_remaining_budget": 0.0,
        "rec_payment_terms": "",
        "rec_direct_payment": False,
        "rec_advance_payment": False,
        "rec_financial_notes": "",
        "rec_agenda_items": "",
        "rec_operational_requirements": "",
        "rec_mandatory_requirements": "",
        "rec_decisions": "",
        "rec_contradictions": "",
        "rec_products_records": [],
        "rec_deliverables_records": [],
        "rec_metrics_records": [],
        "rec_executions_records": [],
        "rec_references_records": [],
        "rec_editor_revision": 0,
        "recommendation_diagnostic": None,
        "recommendation_coverage_report": [],
        "recommendation_service_agenda": "",
        "recommendation_ai_cache": {},
        "execution_recommendation_results": {},
        "execution_recommendation_briefs": {},
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _to_date(value: Any):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _safe_index(value: str, options: list[str], fallback: str):
    return value if value in options else fallback


def _apply_parsed_brief(parsed: dict) -> None:
    agency = parsed.get("agency_context") or {}
    financial = parsed.get("financial_context") or {}

    st.session_state["rec_profile"] = _safe_index(
        parsed.get("briefing_profile"),
        PROFILE_OPTIONS,
        "Entrega simples",
    )
    st.session_state["rec_profile_reason"] = (
        parsed.get("profile_reason") or ""
    )
    st.session_state["rec_project_name"] = (
        parsed.get("project_name") or ""
    )
    st.session_state["rec_client_brand"] = (
        parsed.get("client_brand") or ""
    )
    st.session_state["rec_event_name"] = (
        parsed.get("event_name") or ""
    )
    st.session_state["rec_objective"] = (
        parsed.get("objective") or ""
    )
    st.session_state["rec_audience_profile"] = (
        parsed.get("audience_profile") or ""
    )
    st.session_state["rec_quantity"] = int(
        parsed.get("audience_quantity") or 0
    )
    st.session_state["rec_budget_total"] = float(
        parsed.get("budget_total_brl") or 0
    )
    st.session_state["rec_city"] = (
        parsed.get("location_city") or ""
    )
    st.session_state["rec_state"] = (
        parsed.get("location_state") or ""
    )
    st.session_state["rec_event_date"] = _to_date(
        parsed.get("event_date")
    )
    st.session_state["rec_delivery_date"] = _to_date(
        parsed.get("desired_delivery_date")
    )
    st.session_state["rec_available_days"] = int(
        parsed.get("available_days") or 0
    )
    st.session_state["rec_desired_types"] = (
        parsed.get("desired_types") or ["product"]
    )
    st.session_state["rec_desired_attributes"] = list_to_comma(
        parsed.get("desired_attributes")
    )
    st.session_state["rec_restrictions"] = list_to_comma(
        parsed.get("restrictions")
    )
    st.session_state["rec_key_message"] = (
        parsed.get("key_message") or ""
    )
    st.session_state["rec_expected_result"] = (
        parsed.get("expected_result") or ""
    )
    st.session_state["rec_event_format"] = (
        parsed.get("event_format") or ""
    )

    st.session_state["rec_job_code"] = (
        agency.get("job_code") or ""
    )
    st.session_state["rec_job_folder"] = (
        agency.get("job_folder") or ""
    )
    st.session_state["rec_account_manager"] = (
        agency.get("account_manager") or ""
    )
    st.session_state["rec_client_contacts"] = list_to_comma(
        agency.get("client_contacts")
    )
    st.session_state["rec_competition_status"] = _safe_index(
        agency.get("competition_status"),
        competition_options,
        "Não informado",
    )
    st.session_state["rec_competitors"] = list_to_comma(
        agency.get("competitors")
    )
    st.session_state["rec_campaign_types"] = [
        value
        for value in (agency.get("campaign_types") or [])
        if value in campaign_options
    ]
    st.session_state["rec_agency_services"] = [
        value
        for value in (agency.get("agency_services") or [])
        if value in service_options
    ]
    st.session_state["rec_production_responsibility"] = [
        value
        for value in (
            agency.get("production_responsibility") or []
        )
        if value in production_options
    ]

    st.session_state["rec_budget_currency"] = _safe_index(
        financial.get("currency"),
        currency_options,
        "Não informado",
    )
    st.session_state["rec_budget_status"] = _safe_index(
        financial.get("budget_status"),
        budget_status_options,
        "Não informado",
    )
    st.session_state["rec_budget_scope"] = (
        financial.get("budget_scope") or ""
    )
    st.session_state["rec_remaining_budget"] = float(
        financial.get("remaining_budget") or 0
    )
    st.session_state["rec_payment_terms"] = (
        financial.get("payment_terms") or ""
    )
    st.session_state["rec_direct_payment"] = bool(
        financial.get("direct_payment_required") or False
    )
    st.session_state["rec_advance_payment"] = bool(
        financial.get("advance_payment_required") or False
    )
    st.session_state["rec_financial_notes"] = (
        financial.get("notes") or ""
    )

    st.session_state["rec_agenda_items"] = list_to_lines(
        parsed.get("agenda_items")
    )
    st.session_state["rec_operational_requirements"] = (
        list_to_lines(parsed.get("operational_requirements"))
    )
    st.session_state["rec_mandatory_requirements"] = (
        list_to_lines(parsed.get("mandatory_requirements"))
    )
    st.session_state["rec_decisions"] = list_to_lines(
        parsed.get("decisions_already_made")
    )
    st.session_state["rec_contradictions"] = list_to_lines(
        parsed.get("contradictions")
    )

    st.session_state["rec_products_records"] = (
        parsed.get("products_or_brands") or []
    )
    st.session_state["rec_deliverables_records"] = (
        parsed.get("deliverables") or []
    )
    st.session_state["rec_metrics_records"] = (
        parsed.get("success_metrics") or []
    )
    st.session_state["rec_executions_records"] = (
        parsed.get("executions") or []
    )
    st.session_state["rec_references_records"] = (
        parsed.get("related_references") or []
    )
    st.session_state["rec_editor_revision"] += 1



def _briefing_fingerprint(
    raw_files: list[tuple[str, bytes, str | None]],
    pasted_text: str,
    model_name: str,
) -> str:
    digest = hashlib.sha256()
    digest.update(model_name.encode("utf-8"))
    digest.update(pasted_text.strip().encode("utf-8"))

    for name, data, mime_type in raw_files:
        digest.update(name.encode("utf-8"))
        digest.update(str(mime_type or "").encode("utf-8"))
        digest.update(data)

    return digest.hexdigest()



def _source_text_for_history(parsed: dict) -> str:
    pasted = st.session_state.get("rec_briefing_paste", "").strip()
    files = parsed.get("source_files") or []
    parts = []
    if files:
        parts.append("Arquivos: " + ", ".join(files))
    if pasted:
        parts.append(pasted)
    if not pasted:
        parts.append(parsed.get("source_summary") or "")
    return "\n\n".join(part for part in parts if part)


def _render_issues(items, empty_message):
    if not items:
        st.success(empty_message)
        return

    for item in items:
        blocking = (
            " · Bloqueia recomendação segura"
            if item.get("blocks_recommendation")
            else ""
        )
        st.markdown(
            f"**{item.get('title')}**  \n"
            f"`{item.get('category')}` · "
            f"Responsável: **{item.get('responsible')}** · "
            f"Impacto: **{item.get('impact')}**{blocking}"
        )
        st.write(item.get("finding") or "")
        st.info(item.get("question") or "")
        if item.get("source_support"):
            st.caption(
                "Apoio da fonte: "
                + str(item.get("source_support"))
            )
        st.divider()


_set_default_state()

# ================================================================
# 1. SOURCE
# ================================================================
st.subheader("1. Envie o briefing")

uploaded_briefings = st.file_uploader(
    "Arquivos do atendimento",
    type=[
        "pdf",
        "txt",
        "md",
        "json",
        "html",
        "xml",
        "doc",
        "docx",
        "rtf",
        "odt",
        "ppt",
        "pptx",
        "csv",
        "tsv",
        "xls",
        "xlsx",
        "eml",
    ],
    accept_multiple_files=True,
    help=(
        "Você pode enviar briefing, e-mail, apresentação, planilha, "
        "PDF ou documento."
    ),
    key="recommendation_brief_files",
)

st.text_area(
    "Texto do briefing ou e-mail",
    height=150,
    placeholder=(
        "Cole aqui um briefing simples ou complemente os arquivos."
    ),
    key="rec_briefing_paste",
)

read_briefing = st.button(
    "Ler briefing e preencher campos",
    type="primary",
    use_container_width=True,
)

if read_briefing:
    if not uploaded_briefings and not st.session_state[
        "rec_briefing_paste"
    ].strip():
        st.error("Envie um arquivo ou cole o briefing.")
    else:
        raw_files = [
            (file.name, file.getvalue(), file.type or None)
            for file in uploaded_briefings
        ]

        try:
            pasted_for_reading = st.session_state[
                "rec_briefing_paste"
            ]
            fingerprint = _briefing_fingerprint(
                raw_files,
                pasted_for_reading,
                model,
            )
            session_cache = st.session_state[
                "recommendation_ai_cache"
            ]

            if fingerprint in session_cache:
                parsed = dict(session_cache[fingerprint])
                st.info(
                    "Reutilizando a leitura deste briefing já feita "
                    "nesta sessão. Nenhum novo processamento foi necessário."
                )
            else:
                docs = prepare_documents(raw_files)

                with st.spinner(
                    "Lendo o briefing e escolhendo o nível de estrutura..."
                ):
                    parsed_model = parse_recommendation_sources(
                        docs,
                        pasted_text=pasted_for_reading,
                        api_key=gemini_key,
                        model=model,
                    )
                    parsed = parsed_model.model_dump()

                session_cache[fingerprint] = dict(parsed)

            _apply_parsed_brief(parsed)
            diagnostic = build_diagnostic(parsed)
            agenda = generate_service_agenda(parsed, diagnostic)

            st.session_state["recommendation_prefill"] = parsed
            st.session_state["recommendation_diagnostic"] = diagnostic
            st.session_state["recommendation_service_agenda"] = agenda
            st.session_state["recommendation_source_text"] = (
                _source_text_for_history(parsed)
            )

            st.success(
                "Briefing lido. O perfil foi detectado e os campos "
                "correspondentes foram preenchidos."
            )

        except GeminiQuotaError as exc:
            wait_seconds = exc.retry_after_seconds
            if wait_seconds:
                st.warning(
                    "O serviço de leitura atingiu o limite temporário. "
                    f"Aguarde cerca de {wait_seconds} segundos e clique "
                    "novamente em “Ler briefing e preencher campos”."
                )
            else:
                st.warning(
                    "O serviço de leitura atingiu o limite temporário. "
                    "Aguarde um pouco e tente novamente."
                )
            st.info(
                "O arquivo continua selecionado e não foi perdido. "
                "A NAVE já tentou a alternativa de menor consumo automaticamente."
            )
        except Exception as exc:
            report_service_error(
                "leitura e qualificação do briefing",
                user_message=(
                    "Não foi possível concluir a leitura do briefing."
                ),
                exception=exc,
            )

# ================================================================
# 2. PROFILE AND DIAGNOSTIC
# ================================================================
prefill = st.session_state.get("recommendation_prefill")
diagnostic = st.session_state.get("recommendation_diagnostic")

st.divider()
st.subheader("2. Nível de estrutura")

profile = st.selectbox(
    "Perfil do briefing",
    options=PROFILE_OPTIONS,
    key="rec_profile",
    help=(
        "Entrega simples mantém o formulário enxuto. Projetos únicos "
        "estruturados liberam operação e métricas. Programas liberam "
        "praças, ondas ou unidades."
    ),
)

if st.session_state.get("rec_profile_reason"):
    st.caption(
        "Motivo identificado pela IA: "
        + st.session_state["rec_profile_reason"]
    )

profile_explanations = {
    "Entrega simples": (
        "Uma entrega pontual, como press kit, brinde, peça física ou "
        "cotação isolada."
    ),
    "Projeto único estruturado": (
        "Um evento ou ativação central com várias frentes operacionais."
    ),
    "Programa multi-execução": (
        "Um projeto-mãe com várias cidades, datas, instituições, ondas "
        "ou produtos."
    ),
}
st.info(profile_explanations[profile])

if prefill and diagnostic:
    status = diagnostic.get("readiness_status")
    score = int(diagnostic.get("completeness_score") or 0)
    issues = diagnostic.get("issues") or []
    critical = [
        item for item in issues
        if item.get("severity") == "Crítica"
    ]
    important = [
        item for item in issues
        if item.get("severity") == "Importante"
    ]
    enrichment = [
        item for item in issues
        if item.get("severity") == "Enriquecimento"
    ]

    st.markdown("### Diagnóstico")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Completude", f"{score}%")
    c2.metric("Status", status)
    c3.metric("Pendências críticas", len(critical))
    c4.metric(
        "Confiança da leitura",
        f"{float(prefill.get('confidence') or 0) * 100:.0f}%",
    )

    st.progress(score / 100)
    st.write(diagnostic.get("diagnostic_summary") or "")

    tab_critical, tab_important, tab_enrichment = st.tabs(
        [
            f"Críticas ({len(critical)})",
            f"Importantes ({len(important)})",
            f"Enriquecimento ({len(enrichment)})",
        ]
    )

    with tab_critical:
        _render_issues(
            critical,
            "Nenhuma pendência crítica identificada.",
        )

    with tab_important:
        _render_issues(
            important,
            "Nenhuma pendência importante identificada.",
        )

    with tab_enrichment:
        _render_issues(
            enrichment,
            "Nenhuma provocação adicional identificada.",
        )

    agenda = st.session_state.get(
        "recommendation_service_agenda",
        "",
    )

    try:
        briefing_pdf = build_internal_briefing_pdf(
            prefill,
            diagnostic,
        )
        safe_project_name = (
            str(prefill.get("project_name") or "briefing")
            .strip()
            .replace("/", "-")
            .replace("\\", "-")
        )

        pdf_col, txt_col = st.columns(2)
        with pdf_col:
            st.download_button(
                "Baixar debriefing interno em PDF",
                data=briefing_pdf,
                file_name=(
                    f"debriefing_interno_{safe_project_name}.pdf"
                ),
                mime="application/pdf",
                use_container_width=True,
                type="primary",
            )
        with txt_col:
            st.download_button(
                "Baixar pauta em TXT",
                data=agenda.encode("utf-8"),
                file_name="pauta_complementacao_briefing.txt",
                mime="text/plain",
                use_container_width=True,
            )
    except Exception as exc:
        st.warning(
            "O diagnóstico foi gerado, mas o PDF não pôde ser montado: "
            f"{exc}"
        )
        st.download_button(
            "Baixar pauta em TXT",
            data=agenda.encode("utf-8"),
            file_name="pauta_complementacao_briefing.txt",
            mime="text/plain",
            use_container_width=True,
        )

# ================================================================
# 3. ADAPTIVE FORM
# ================================================================
st.divider()
st.subheader("3. Revise e complete")

revision = st.session_state["rec_editor_revision"]

with st.form("adaptive_recommendation_form"):
    st.markdown("### Informações centrais")

    row1, row2, row3 = st.columns(3)
    with row1:
        project_name = st.text_input(
            "Nome do projeto",
            key="rec_project_name",
        )
    with row2:
        client_brand = st.text_input(
            "Cliente / marca",
            key="rec_client_brand",
        )
    with row3:
        event_name = st.text_input(
            "Evento ou iniciativa",
            key="rec_event_name",
        )

    context1, context2 = st.columns(2)
    with context1:
        objective = st.text_area(
            "Objetivo principal",
            height=115,
            key="rec_objective",
        )
    with context2:
        audience_profile = st.text_area(
            "Perfil do público",
            height=115,
            key="rec_audience_profile",
        )

    quantity_col, budget_col, currency_col, status_col = st.columns(
        [1, 1.3, 0.8, 1.2]
    )
    with quantity_col:
        quantity = st.number_input(
            "Quantidade / público",
            min_value=0,
            step=1,
            key="rec_quantity",
        )
    with budget_col:
        budget_total = st.number_input(
            "Budget total",
            min_value=0.0,
            step=1000.0,
            key="rec_budget_total",
        )
    with currency_col:
        budget_currency = st.selectbox(
            "Moeda",
            currency_options,
            key="rec_budget_currency",
        )
    with status_col:
        budget_status = st.selectbox(
            "Status do budget",
            budget_status_options,
            key="rec_budget_status",
        )

    date1, date2, days = st.columns(3)
    with date1:
        event_date_value = st.date_input(
            "Data do evento",
            key="rec_event_date",
        )
    with date2:
        delivery_date_value = st.date_input(
            "Data desejada de entrega",
            key="rec_delivery_date",
        )
    with days:
        available_days = st.number_input(
            "Janela operacional em dias",
            min_value=0,
            step=1,
            key="rec_available_days",
            help=(
                "Não confundir com condição de pagamento."
            ),
        )

    location1, location2 = st.columns(2)
    with location1:
        city = st.text_input(
            "Cidade principal",
            key="rec_city",
        )
    with location2:
        state = st.text_input(
            "Estado principal",
            key="rec_state",
        )

    desired_types = st.multiselect(
        "O que pode entrar na recomendação?",
        options=list(type_labels.keys()),
        format_func=lambda value: type_labels[value],
        key="rec_desired_types",
    )

    message1, message2 = st.columns(2)
    with message1:
        key_message = st.text_area(
            "Mensagem principal",
            height=95,
            key="rec_key_message",
        )
    with message2:
        expected_result = st.text_area(
            "Resultado esperado",
            height=95,
            key="rec_expected_result",
        )

    attributes1, attributes2 = st.columns(2)
    with attributes1:
        desired_attributes_text = st.text_input(
            "Atributos desejados",
            key="rec_desired_attributes",
            placeholder=(
                "Ex.: tecnológico, sustentável, colecionável"
            ),
        )
    with attributes2:
        restrictions_text = st.text_input(
            "Restrições",
            key="rec_restrictions",
            placeholder=(
                "Ex.: produção nacional, sem opcional, uso de KV atual"
            ),
        )

    if budget_total and quantity:
        st.caption(
            "Budget bruto por pessoa/unidade: "
            + format_pt_br_number(
                budget_total / quantity,
                prefix=(
                    "R$ "
                    if budget_currency == "BRL"
                    else ""
                ),
            )
        )

    with st.expander(
        "Identificação da agência e escopo contratado",
        expanded=False,
    ):
        agency1, agency2, agency3 = st.columns(3)
        with agency1:
            job_code = st.text_input(
                "Código do job",
                key="rec_job_code",
            )
        with agency2:
            account_manager = st.text_input(
                "Atendimento",
                key="rec_account_manager",
            )
        with agency3:
            client_contacts_text = st.text_input(
                "Contatos do cliente",
                key="rec_client_contacts",
            )

        job_folder = st.text_input(
            "Pasta ou link do job",
            key="rec_job_folder",
        )

        agency4, agency5 = st.columns(2)
        with agency4:
            competition_status = st.selectbox(
                "Concorrência",
                competition_options,
                key="rec_competition_status",
            )
        with agency5:
            competitors_text = st.text_input(
                "Agências concorrentes",
                key="rec_competitors",
            )

        campaign_types = st.multiselect(
            "Tipos de campanha",
            campaign_options,
            key="rec_campaign_types",
        )
        agency_services = st.multiselect(
            "Disciplinas da agência",
            service_options,
            key="rec_agency_services",
        )
        production_responsibility = st.multiselect(
            "Responsabilidade pela produção",
            production_options,
            key="rec_production_responsibility",
        )

    with st.expander(
        "Financeiro e faturamento",
        expanded=bool(
            st.session_state.get("rec_payment_terms")
            or st.session_state.get("rec_budget_scope")
        ),
    ):
        budget_scope = st.text_area(
            "Escopo contemplado no budget",
            height=80,
            key="rec_budget_scope",
        )

        finance1, finance2 = st.columns(2)
        with finance1:
            remaining_budget = st.number_input(
                "Saldo restante",
                min_value=0.0,
                step=1000.0,
                key="rec_remaining_budget",
            )
        with finance2:
            payment_terms = st.text_input(
                "Condição de pagamento",
                key="rec_payment_terms",
                placeholder=(
                    "Ex.: 30 dias pós-evento; 90/120 dias; PO + NF"
                ),
            )

        payment1, payment2 = st.columns(2)
        with payment1:
            direct_payment = st.checkbox(
                "Pagamento direto a fornecedor necessário",
                key="rec_direct_payment",
            )
        with payment2:
            advance_payment = st.checkbox(
                "Adiantamento necessário",
                key="rec_advance_payment",
            )

        financial_notes = st.text_area(
            "Observações financeiras",
            height=80,
            key="rec_financial_notes",
        )

    st.markdown("### Produtos, marcas e entregáveis")

    products_df = st.data_editor(
        records_dataframe(
            st.session_state["rec_products_records"],
            PRODUCT_COLUMNS,
        ),
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key=f"rec_products_editor_{revision}",
        column_config={
            "name": st.column_config.TextColumn(
                "Produto / marca",
                required=True,
            ),
            "brand": "Marca",
            "role": st.column_config.SelectboxColumn(
                "Papel",
                options=[
                    "Principal",
                    "Secundário",
                    "Alternativo",
                    "Insumo do cliente",
                    "Outro",
                ],
            ),
            "execution_names": "Execuções relacionadas",
            "notes": "Observações",
        },
    )

    deliverables_df = st.data_editor(
        records_dataframe(
            st.session_state["rec_deliverables_records"],
            DELIVERABLE_COLUMNS,
        ),
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key=f"rec_deliverables_editor_{revision}",
        column_config={
            "name": st.column_config.TextColumn(
                "Entregável",
                required=True,
            ),
            "category": "Categoria",
            "quantity": st.column_config.NumberColumn(
                "Quantidade",
                min_value=0.0,
            ),
            "unit": "Unidade",
            "required": st.column_config.CheckboxColumn(
                "Obrigatório",
                default=True,
            ),
            "responsible": "Responsável",
            "execution_names": "Execuções relacionadas",
            "notes": "Observações",
        },
    )

    if profile in (
        "Projeto único estruturado",
        "Programa multi-execução",
    ):
        st.markdown("### Estrutura operacional")

        event_format = st.text_area(
            "Formato do evento ou experiência",
            height=90,
            key="rec_event_format",
        )

        op1, op2 = st.columns(2)
        with op1:
            agenda_items_text = st.text_area(
                "Agenda — um item por linha",
                height=150,
                key="rec_agenda_items",
            )
            mandatory_requirements_text = st.text_area(
                "Obrigatoriedades — uma por linha",
                height=130,
                key="rec_mandatory_requirements",
            )
        with op2:
            operational_requirements_text = st.text_area(
                "Requisitos operacionais — um por linha",
                height=150,
                key="rec_operational_requirements",
            )
            decisions_text = st.text_area(
                "Decisões já tomadas — uma por linha",
                height=130,
                key="rec_decisions",
            )

        metrics_df = st.data_editor(
            records_dataframe(
                st.session_state["rec_metrics_records"],
                METRIC_COLUMNS,
            ),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key=f"rec_metrics_editor_{revision}",
            column_config={
                "name": st.column_config.TextColumn(
                    "Métrica",
                    required=True,
                ),
                "target": "Meta",
                "unit": "Unidade",
                "status": st.column_config.SelectboxColumn(
                    "Status",
                    options=[
                        "Confirmada",
                        "Estimada",
                        "A definir",
                    ],
                ),
                "execution_names": "Execuções relacionadas",
                "notes": "Observações",
            },
        )
    else:
        event_format = st.session_state.get(
            "rec_event_format",
            "",
        )
        agenda_items_text = st.session_state.get(
            "rec_agenda_items",
            "",
        )
        operational_requirements_text = st.session_state.get(
            "rec_operational_requirements",
            "",
        )
        mandatory_requirements_text = st.session_state.get(
            "rec_mandatory_requirements",
            "",
        )
        decisions_text = st.session_state.get(
            "rec_decisions",
            "",
        )
        metrics_df = records_dataframe(
            st.session_state["rec_metrics_records"],
            METRIC_COLUMNS,
        )

    if profile == "Programa multi-execução":
        st.markdown("### Praças, ondas ou unidades")

        st.caption(
            "Cada linha representa uma execução. Projetos simples não "
            "precisam preencher esta tabela."
        )

        executions_df = st.data_editor(
            records_dataframe(
                st.session_state["rec_executions_records"],
                EXECUTION_COLUMNS,
            ),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key=f"rec_executions_editor_{revision}",
            column_config={
                "name": st.column_config.TextColumn(
                    "Execução / praça",
                    required=True,
                ),
                "city": "Cidade",
                "state": "UF",
                "venue": "Local",
                "institution": "Instituição",
                "status": st.column_config.SelectboxColumn(
                    "Status",
                    options=[
                        "Realizado",
                        "Referência",
                        "Em pesquisa",
                        "Em negociação",
                        "Data sugerida",
                        "Confirmado",
                        "Cancelado",
                        "Não informado",
                    ],
                ),
                "priority": st.column_config.NumberColumn(
                    "Prioridade",
                    min_value=1,
                    step=1,
                ),
                "event_date": st.column_config.DateColumn(
                    "Data",
                    format="DD/MM/YYYY",
                ),
                "product_name": "Produto",
                "audience_quantity": st.column_config.NumberColumn(
                    "Público",
                    min_value=0,
                    step=1,
                ),
                "budget_amount": st.column_config.NumberColumn(
                    "Budget",
                    min_value=0.0,
                ),
                "currency": "Moeda",
                "event_format": "Formato",
                "notes": "Observações",
            },
        )
    else:
        executions_df = records_dataframe(
            st.session_state["rec_executions_records"],
            EXECUTION_COLUMNS,
        )

    with st.expander(
        "Referências, dependências e conflitos",
        expanded=bool(
            st.session_state["rec_references_records"]
            or st.session_state.get("rec_contradictions")
        ),
    ):
        references_df = st.data_editor(
            records_dataframe(
                st.session_state["rec_references_records"],
                REFERENCE_COLUMNS,
            ),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key=f"rec_references_editor_{revision}",
            column_config={
                "title": st.column_config.TextColumn(
                    "Documento / referência",
                    required=True,
                ),
                "reference_type": st.column_config.SelectboxColumn(
                    "Tipo",
                    options=[
                        "Briefing principal",
                        "Planilha complementar",
                        "Report anterior",
                        "Apresentação",
                        "KV / identidade visual",
                        "Cotação",
                        "Link externo",
                        "Dependência futura",
                        "Outro",
                    ],
                ),
                "status": st.column_config.SelectboxColumn(
                    "Status",
                    options=[
                        "Recebido",
                        "Pendente",
                        "Referência",
                        "A atualizar",
                        "Não informado",
                    ],
                ),
                "url_or_location": "Link ou localização",
                "notes": "Observações",
            },
        )

        contradictions_text = st.text_area(
            "Conflitos ou ambiguidades — um por linha",
            height=110,
            key="rec_contradictions",
        )

    submit1, submit2 = st.columns(2)
    with submit1:
        diagnose_submitted = st.form_submit_button(
            "Atualizar diagnóstico",
            use_container_width=True,
        )
    with submit2:
        submitted = st.form_submit_button(
            "Gerar recomendação",
            type="primary",
            use_container_width=True,
        )

# ================================================================
# FORM PROCESSING
# ================================================================
if diagnose_submitted or submitted:
    source_text = st.session_state.get(
        "recommendation_source_text",
        "",
    )
    pasted_text = st.session_state.get(
        "rec_briefing_paste",
        "",
    ).strip()

    if not source_text and not pasted_text and not objective:
        st.error(
            "Envie um briefing, cole um texto ou descreva o objetivo."
        )
        st.stop()

    try:
        parsed = dict(
            st.session_state.get("recommendation_prefill") or {}
        )

        if not parsed:
            manual_context = f"""
Perfil escolhido: {profile}
Projeto: {project_name or 'não informado'}
Cliente: {client_brand or 'não informado'}
Evento: {event_name or 'não informado'}
Objetivo: {objective or 'não informado'}
Público: {audience_profile or 'não informado'}
Quantidade: {quantity or 'não informado'}
Budget: {budget_total or 'não informado'} {budget_currency}
Data do evento: {
    event_date_value.isoformat()
    if event_date_value else 'não informada'
}
Data de entrega: {
    delivery_date_value.isoformat()
    if delivery_date_value else 'não informada'
}
Cidade: {city or 'não informada'}
Estado: {state or 'não informado'}
Tipos permitidos: {', '.join(desired_types)}

Briefing:
{pasted_text or objective}
"""
            with st.spinner("Interpretando o briefing..."):
                parsed = parse_recommendation_brief(
                    manual_context,
                    api_key=gemini_key,
                    model=model,
                ).model_dump()

        products = dataframe_records(
            products_df,
            required_field="name",
            list_fields={"execution_names"},
        )
        deliverables = dataframe_records(
            deliverables_df,
            required_field="name",
            list_fields={"execution_names"},
        )
        metrics = dataframe_records(
            metrics_df,
            required_field="name",
            list_fields={"execution_names"},
        )
        executions = dataframe_records(
            executions_df,
            required_field="name",
        )
        references = dataframe_records(
            references_df,
            required_field="title",
        )

        parsed["briefing_profile"] = profile
        parsed["profile_reason"] = (
            st.session_state.get("rec_profile_reason")
            or "Perfil revisado pelo usuário."
        )
        parsed["project_name"] = project_name or None
        parsed["client_brand"] = client_brand or None
        parsed["event_name"] = event_name or None
        parsed["objective"] = objective or None
        parsed["audience_profile"] = audience_profile or None
        parsed["audience_quantity"] = quantity or None
        parsed["budget_total_brl"] = budget_total or None
        parsed["location_city"] = city or None
        parsed["location_state"] = state or None
        parsed["event_date"] = (
            event_date_value.isoformat()
            if event_date_value else None
        )
        parsed["desired_delivery_date"] = (
            delivery_date_value.isoformat()
            if delivery_date_value else None
        )
        parsed["available_days"] = available_days or None
        parsed["key_message"] = key_message or None
        parsed["expected_result"] = expected_result or None
        parsed["event_format"] = event_format or None
        parsed["desired_types"] = desired_types
        parsed["desired_attributes"] = comma_list(
            desired_attributes_text
        )
        parsed["restrictions"] = comma_list(
            restrictions_text
        )

        parsed["agency_context"] = {
            "job_code": job_code or None,
            "job_folder": job_folder or None,
            "account_manager": account_manager or None,
            "client_contacts": comma_list(
                client_contacts_text
            ),
            "competition_status": competition_status,
            "competitors": comma_list(competitors_text),
            "campaign_types": campaign_types,
            "agency_services": agency_services,
            "production_responsibility": (
                production_responsibility
            ),
        }

        parsed["financial_context"] = {
            "currency": budget_currency,
            "budget_status": budget_status,
            "budget_scope": budget_scope or None,
            "remaining_budget": remaining_budget or None,
            "payment_terms": payment_terms or None,
            "direct_payment_required": direct_payment,
            "advance_payment_required": advance_payment,
            "notes": financial_notes or None,
        }

        parsed["products_or_brands"] = products
        parsed["deliverables"] = deliverables
        parsed["success_metrics"] = metrics
        parsed["executions"] = executions
        parsed["related_references"] = references
        parsed["agenda_items"] = lines_to_list(
            agenda_items_text
        )
        parsed["operational_requirements"] = lines_to_list(
            operational_requirements_text
        )
        parsed["mandatory_requirements"] = lines_to_list(
            mandatory_requirements_text
        )
        parsed["decisions_already_made"] = lines_to_list(
            decisions_text
        )
        parsed["contradictions"] = lines_to_list(
            contradictions_text
        )

        if budget_total and quantity:
            parsed["budget_unit_brl"] = (
                budget_total / quantity
            )
        else:
            parsed["budget_unit_brl"] = None

        updated_diagnostic = build_diagnostic(parsed)
        updated_agenda = generate_service_agenda(
            parsed,
            updated_diagnostic,
        )

        st.session_state["recommendation_prefill"] = parsed
        st.session_state["recommendation_diagnostic"] = (
            updated_diagnostic
        )
        st.session_state["recommendation_service_agenda"] = (
            updated_agenda
        )

        if diagnose_submitted and not submitted:
            st.session_state["recommendation_brief"] = None
            st.session_state["recommendation_results"] = None
            st.session_state["recommendation_coverage_report"] = []
            st.session_state[
                "execution_recommendation_results"
            ] = {}
            st.session_state[
                "execution_recommendation_briefs"
            ] = {}
            st.success(
                "Diagnóstico atualizado com a estrutura revisada."
            )
        else:
            if budget_currency not in ("BRL", "Não informado"):
                st.warning(
                    "O recomendador atual compara preços em BRL. "
                    "Converta ou revise o budget antes da decisão final."
                )

            candidates = fetch_recommendation_candidates(client)

            with st.spinner("Consultando e pontuando a base..."):
                results, coverage_report = rank_with_coverage(
                    candidates,
                    parsed,
                    limit=12,
                )

                if (
                    parsed.get("briefing_profile")
                    == "Programa multi-execução"
                    and parsed.get("executions")
                ):
                    (
                        execution_results,
                        execution_briefs,
                    ) = score_execution_recommendations(
                        candidates,
                        parsed,
                        limit=12,
                    )
                else:
                    execution_results = {}
                    execution_briefs = {}

            st.session_state["recommendation_brief"] = parsed
            st.session_state["recommendation_results"] = results
            st.session_state["recommendation_coverage_report"] = coverage_report
            st.session_state[
                "execution_recommendation_results"
            ] = execution_results
            st.session_state[
                "execution_recommendation_briefs"
            ] = execution_briefs

        if not st.session_state.get(
            "recommendation_source_text"
        ):
            st.session_state["recommendation_source_text"] = (
                pasted_text
                or parsed.get("source_summary")
                or objective
            )

    except Exception as exc:
        report_service_error(
            "geração da recomendação",
            user_message=(
                "Não foi possível concluir as recomendações."
            ),
            exception=exc,
        )

def _shortlist_key(
    scope: str,
    item_type: str,
    item_id: str,
) -> str:
    scope_hash = hashlib.sha1(
        scope.encode("utf-8")
    ).hexdigest()[:10]
    return (
        f"shortlist_{scope_hash}_"
        f"{item_type}_{item_id}"
    )


def _selected_shortlist_rows(
    frame: pd.DataFrame,
    scope: str,
) -> list[dict]:
    selected = []

    for _, row in frame.iterrows():
        item_type = str(
            row.get("item_type") or ""
        )
        item_id = str(
            row.get("item_id") or ""
        )

        if st.session_state.get(
            _shortlist_key(
                scope,
                item_type,
                item_id,
            ),
            False,
        ):
            selected.append(row.to_dict())

    return selected


# ================================================================
# FINAL UNDERSTANDING AND RECOMMENDATIONS
# ================================================================
brief = st.session_state.get("recommendation_brief")
results = st.session_state.get("recommendation_results")

if brief:
    st.divider()
    st.subheader("4. Entendimento final")

    st.write(brief.get("source_summary") or "")

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric(
        "Perfil",
        brief.get("briefing_profile") or "Não informado",
    )
    m2.metric(
        "Budget total",
        format_pt_br_number(
            brief.get("budget_total_brl"),
            prefix="R$ ",
        ) or "Não informado",
    )
    m3.metric(
        "Budget unitário",
        format_pt_br_number(
            brief.get("budget_unit_brl"),
            prefix="R$ ",
        ) or "Não informado",
    )
    m4.metric(
        "Público",
        (
            f"{int(brief['audience_quantity']):,}".replace(
                ",", "."
            )
            if brief.get("audience_quantity")
            else "Não informado"
        ),
    )
    m5.metric(
        "Execuções",
        len(brief.get("executions") or []),
    )

    if brief.get("briefing_profile") == "Programa multi-execução":
        execution_count = len(
            st.session_state.get(
                "execution_recommendation_results",
                {},
            )
        )
        st.success(
            f"Foram gerados rankings específicos para "
            f"{execution_count} execução(ões), além da visão geral."
        )

# B2.16.1 — Historical Evidence Recall SHADOW; never changes candidate scoring.
if brief:
    st.divider()
    with st.expander(
        "Memória histórica — consulta auxiliar (shadow)",
        expanded=False,
    ):
        st.caption(
            "Consulta opt-in a evidências documentais de projetos anteriores. "
            "Associação por termos textuais explicáveis, não por confiança "
            "semântica. Não altera ranking, shortlist, orçamento, Human Review "
            "ou a verdade do briefing atual."
        )
        if st.button(
            "Buscar evidências históricas relacionadas",
            key="b2161_historical_recall_btn",
        ):
            from project_requirement_historical_recall_shadow import (
                build_historical_recall_shadow,
            )

            try:
                with st.spinner(
                    "Comparando briefing e evidências governadas..."
                ):
                    memory = build_historical_recall_shadow(client, brief)
            except Exception as exc:
                st.warning(
                    "A memória histórica não pôde ser consultada. "
                    "As recomendações atuais permanecem inalteradas."
                )
                st.caption(
                    "Tipo da falha (sem dados de conexão): "
                    + type(exc).__name__
                )
            else:
                if memory["status"] == "BLOCKED_SOURCE_INTEGRITY":
                    st.error(
                        "A leitura histórica foi bloqueada por divergência "
                        "de integridade. Nenhuma evidência será apresentada "
                        "como governada."
                    )
                    st.json({"blockers": memory.get("blockers", [])})
                elif memory["status"].startswith("ABSTAIN_"):
                    st.info(
                        "Nenhum sinal textual confiável foi encontrado "
                        "nos casos históricos aprovados. "
                        "Isso não é evidência de inexistência de precedentes."
                    )
                else:
                    st.success(
                        "Foram encontradas associações textuais, "
                        "sem alterar as recomendações."
                    )
                    for case in memory["matches"]:
                        with st.container(border=True):
                            st.markdown(
                                "**Caso documentado:** "
                                + case["source_title"]
                            )
                            st.caption(
                                "Projeto de origem: "
                                + case["source_project"]
                                + " · sinal textual: "
                                + ", ".join(case["overlapping_terms"])
                            )
                            st.write(case["documented_obligation"])
                            for evidence in case["evidence"]:
                                st.markdown(
                                    "**Evidência de suporte · "
                                    + (evidence.get("locator") or "localizador não informado")
                                    + "**"
                                )
                                st.write(evidence.get("text") or "")
                            st.caption(
                                "Event ID de origem: "
                                + case["event_id"]
                            )
                    st.warning(
                        "Um contrato governado comprova a resposta "
                        "documentada na origem; não certifica execução "
                        "física nem adequação automática ao novo projeto."
                    )
                st.page_link(
                    "pages/46_Respostas_Comprovadas.py",
                    label="Auditar os registros históricos originais",
                    icon="🔎",
                )

if results is not None:
    st.divider()
    st.subheader("5. Recomendações")

    execution_results_map = st.session_state.get(
        "execution_recommendation_results",
        {},
    )
    execution_briefs_map = st.session_state.get(
        "execution_recommendation_briefs",
        {},
    )

    scope_labels = ["Visão geral do projeto"]
    scope_labels.extend(execution_results_map.keys())

    if len(scope_labels) > 1:
        selected_scope = st.selectbox(
            "Escopo da recomendação",
            scope_labels,
            help=(
                "A visão geral usa o briefing central. Cada execução "
                "aplica cidade, data, público, produto e budget próprios."
            ),
        )
    else:
        selected_scope = "Visão geral do projeto"

    if selected_scope == "Visão geral do projeto":
        display_results = results
        display_brief = brief
    else:
        display_results = execution_results_map.get(
            selected_scope,
            pd.DataFrame(),
        )
        display_brief = execution_briefs_map.get(
            selected_scope,
            {},
        )

    if selected_scope != "Visão geral do projeto":
        active = display_brief.get("active_execution") or {}

        st.markdown(f"### {selected_scope}")

        e1, e2, e3, e4, e5 = st.columns(5)
        e1.metric(
            "Cidade",
            active.get("city") or "Não informada",
        )
        e2.metric(
            "Instituição / local",
            active.get("institution")
            or active.get("venue")
            or "Não informado",
        )
        e3.metric(
            "Produto",
            active.get("product_name") or "Não informado",
        )
        e4.metric(
            "Público",
            (
                f"{int(active['audience_quantity']):,}".replace(
                    ",", "."
                )
                if active.get("audience_quantity")
                else "Não informado"
            ),
        )
        e5.metric(
            "Budget local",
            format_pt_br_number(
                active.get("budget_amount"),
                prefix="R$ ",
            ) or "Não informado",
        )

        if not active.get("budget_amount"):
            st.warning(
                "Esta execução não possui budget local. O sistema não "
                "usou automaticamente o budget global como verba da praça."
            )

    if selected_scope == "Visão geral do projeto":
        report = st.session_state.get("recommendation_coverage_report") or []
        if report:
            st.markdown("#### Cobertura do briefing na base atual")
            st.caption(
                "Análise separada por tipo, sem preenchimento artificial "
                "de categorias. A NAVE não gera conceitos ou fornecedores "
                "inexistentes a partir do catálogo."
            )
            for item in report:
                label = item.get("label") or item.get("category")
                total = int(item.get("catalog_candidates") or 0)
                qualified = int(item.get("qualified") or 0)
                shown = int(item.get("displayed") or 0)
                if qualified:
                    st.info(
                        f"**{label}** · {total} itens consultados, "
                        f"{qualified} candidatos com sinais mínimos "
                        f"de aderência; {shown} apresentados para avaliação."
                    )
                else:
                    st.warning(
                        f"**{label}: lacuna de repertório comprovado** · "
                        f"{total} itens na amostra, mas nenhum qualificado "
                        "pelos critérios mínimos. Não é evidência de que "
                        "a solução não exista no mercado."
                    )
            st.caption(
                "A base considera até 2.000 itens recentes. "
                "Adequação, execução, cotação e disponibilidade "
                "permanecem pendentes de confirmação."
            )

    if display_results is None or display_results.empty:
        st.warning(
            "A base ainda não possui itens compatíveis com este escopo."
        )
    else:
        result_keys = [
            (
                str(row.get("item_type")),
                str(row.get("item_id")),
            )
            for _, row in display_results.iterrows()
        ]

        try:
            result_image_urls = fetch_primary_media_urls(
                client,
                result_keys,
                verified_only=True,
            )
        except Exception:
            result_image_urls = {}

        st.caption(
            "Marque as opções que devem entrar na shortlist. "
            "A seleção pode ser comparada e exportada em PDF."
        )

        for _, row in display_results.iterrows():
            title = (
                f"{int(row['rank'])}. {row['name']} "
                f"— {row['total_score']:.0f}/100"
            )

            item_type = str(
                row.get("item_type") or ""
            )
            item_id = str(
                row.get("item_id") or ""
            )
            image_url = result_image_urls.get(
                (item_type, item_id)
            )

            with st.expander(
                title,
                expanded=int(row["rank"]) <= 3,
            ):
                if not image_url:
                    st.caption(
                        "Imagem não exibida: não há mídia com revisão visual "
                        "explícita vinculada a este cadastro. Evitamos "
                        "associar foto potencialmente incorreta ao item."
                    )
                st.caption(
                    "Candidato para avaliação — score heurístico de catálogo, "
                    "não é uma solução recomendada ou validada para o evento."
                )
                if image_url:
                    visual_column, data_column = st.columns(
                        [1, 2.4]
                    )
                    with visual_column:
                        st.image(
                            image_url,
                            caption="Imagem principal validada",
                            width="stretch",
                        )
                    data_context = data_column
                else:
                    data_context = st.container()

                with data_context:
                    c1, c2 = st.columns(2)
                    c1.metric(
                        "Tipo",
                        type_labels.get(
                            row.get("item_type"),
                            row.get("item_type"),
                        ),
                    )
                    c2.metric(
                        "Fornecedor",
                        row.get("supplier_name")
                        or "Não informado",
                    )
                    c3, c4 = st.columns(2)
                    c3.metric(
                        "Estimativa total",
                        format_pt_br_number(
                            row.get("estimated_total"),
                            prefix={
                                "BRL": "R$ ",
                                "USD": "US$ ",
                                "EUR": "€ ",
                            }.get(
                                str(row.get("currency") or ""),
                                "",
                            ),
                        ) or "Não calculada",
                    )
                    c4.metric(
                        "Preço de referência",
                        format_pt_br_number(
                            row.get("base_price"),
                            prefix={
                                "BRL": "R$ ",
                                "USD": "US$ ",
                                "EUR": "€ ",
                            }.get(
                                str(row.get("currency") or ""),
                                "",
                            ),
                        ) or "Não informado",
                    )

                    logistic1, logistic2 = st.columns(2)
                    logistic1.metric(
                        "Cobertura",
                        row.get("coverage_status")
                        or "Não cadastrada",
                    )
                    logistic2.metric(
                        "Logística estimada",
                        format_pt_br_number(
                            row.get("logistics_estimate"),
                            prefix="R$ ",
                        ) if not any(
                            "não informado" in str(warning).casefold()
                            or "deve ser consultado" in str(warning).casefold()
                            for warning in (row.get("warnings") or [])
                            if "frete" in str(warning).casefold()
                            or "deslocamento" in str(warning).casefold()
                        ) else "A confirmar",
                    )

                st.write(row.get("description") or "")
                st.success(row.get("reason") or "")

                warnings = row.get("warnings") or []
                if warnings:
                    st.warning(" ".join(warnings))

                shortlist_key = _shortlist_key(
                    selected_scope,
                    item_type,
                    item_id,
                )
                st.checkbox(
                    "Adicionar à shortlist",
                    key=shortlist_key,
                )

                score_data = pd.DataFrame(
                    {
                        "Critério": [
                            "Relevância",
                            "Budget",
                            "Quantidade / capacidade",
                            "Prazo",
                            "Cobertura / localização",
                        ],
                        "Pontos": [
                            row.get("relevance_score"),
                            row.get("budget_score"),
                            row.get("quantity_score"),
                            row.get("time_score"),
                            row.get("location_score"),
                        ],
                    }
                )
                st.dataframe(
                    score_data,
                    use_container_width=True,
                    hide_index=True,
                )

        shortlist_rows = _selected_shortlist_rows(
            display_results,
            selected_scope,
        )

        if shortlist_rows:
            st.divider()
            st.subheader(
                f"Shortlist — {len(shortlist_rows)} opção(ões)"
            )

            shortlist_table = pd.DataFrame(
                [
                    {
                        "Rank": int(item.get("rank") or 0),
                        "Possibilidade": item.get("name"),
                        "Tipo": type_labels.get(
                            item.get("item_type"),
                            item.get("item_type"),
                        ),
                        "Fornecedor": (
                            item.get("supplier_name")
                            or "Não informado"
                        ),
                        "Aderência": (
                            f"{float(item.get('total_score') or 0):.0f}/100"
                        ),
                        "Estimativa": format_pt_br_number(
                            item.get("estimated_total"),
                            prefix={
                                "BRL": "R$ ",
                                "USD": "US$ ",
                                "EUR": "€ ",
                            }.get(
                                str(item.get("currency") or ""),
                                "",
                            ),
                        ) or "Não calculada",
                        "Cobertura": (
                            item.get("coverage_status")
                            or "Não cadastrada"
                        ),
                    }
                    for item in shortlist_rows
                ]
            )

            st.dataframe(
                shortlist_table,
                use_container_width=True,
                hide_index=True,
            )

            with st.expander(
                "Exportar shortlist em PDF",
                expanded=True,
            ):
                shortlist_title = st.text_input(
                    "Título do PDF",
                    value=(
                        f"Shortlist — "
                        f"{display_brief.get('project_name') or 'Projeto'}"
                    ),
                    key=(
                        "shortlist_pdf_title_"
                        + hashlib.sha1(
                            selected_scope.encode("utf-8")
                        ).hexdigest()[:8]
                    ),
                )

                shortlist_intro = st.text_area(
                    "Mensagem de abertura",
                    placeholder=(
                        "Ex.: Opções selecionadas de acordo "
                        "com o briefing, a verba e a praça."
                    ),
                    key=(
                        "shortlist_pdf_intro_"
                        + hashlib.sha1(
                            selected_scope.encode("utf-8")
                        ).hexdigest()[:8]
                    ),
                )

                option1, option2 = st.columns(2)
                with option1:
                    show_prices = st.checkbox(
                        "Incluir valores no PDF",
                        value=True,
                        key=(
                            "shortlist_show_prices_"
                            + hashlib.sha1(
                                selected_scope.encode("utf-8")
                            ).hexdigest()[:8]
                        ),
                    )
                with option2:
                    show_scores = st.checkbox(
                        "Incluir pontuação da NAVE",
                        value=False,
                        key=(
                            "shortlist_show_scores_"
                            + hashlib.sha1(
                                selected_scope.encode("utf-8")
                            ).hexdigest()[:8]
                        ),
                    )

                prepare_key = (
                    "prepare_shortlist_pdf_"
                    + hashlib.sha1(
                        selected_scope.encode("utf-8")
                    ).hexdigest()[:8]
                )

                if st.button(
                    "Preparar PDF da shortlist",
                    type="primary",
                    use_container_width=True,
                    key=prepare_key,
                ):
                    try:
                        with st.spinner(
                            "Preparando o PDF da shortlist..."
                        ):
                            shortlist_keys = [
                                (
                                    str(item.get("item_type")),
                                    str(item.get("item_id")),
                                )
                                for item in shortlist_rows
                            ]
                            primary_assets = (
                                fetch_primary_media_assets(
                                    client,
                                    shortlist_keys,
                                )
                            )
                            pdf_items = []

                            for item in shortlist_rows:
                                item_type = str(
                                    item.get("item_type")
                                )
                                item_id = str(
                                    item.get("item_id")
                                )
                                media_record = (
                                    primary_assets.get(
                                        (item_type, item_id)
                                    )
                                )
                                image_bytes = None

                                if media_record:
                                    try:
                                        image_bytes = (
                                            download_media_bytes(
                                                client,
                                                media_record,
                                            )
                                        )
                                    except Exception:
                                        image_bytes = None

                                pdf_items.append(
                                    {
                                        "row": item,
                                        "image_bytes": image_bytes,
                                    }
                                )

                            pdf_bytes = (
                                build_recommendation_shortlist_pdf(
                                    pdf_items,
                                    brief=display_brief,
                                    scope_label=selected_scope,
                                    title=(
                                        shortlist_title.strip()
                                        or "Shortlist de possibilidades"
                                    ),
                                    introduction=shortlist_intro,
                                    show_prices=show_prices,
                                    show_scores=show_scores,
                                )
                            )

                            session_pdf_key = (
                                "shortlist_pdf_bytes_"
                                + hashlib.sha1(
                                    selected_scope.encode("utf-8")
                                ).hexdigest()[:8]
                            )
                            st.session_state[
                                session_pdf_key
                            ] = pdf_bytes

                        st.success(
                            "PDF preparado para download."
                        )

                    except Exception as exc:
                        report_service_error(
                            "exportação da shortlist",
                            user_message=(
                                "Não foi possível preparar "
                                "o PDF da shortlist."
                            ),
                            exception=exc,
                        )

                session_pdf_key = (
                    "shortlist_pdf_bytes_"
                    + hashlib.sha1(
                        selected_scope.encode("utf-8")
                    ).hexdigest()[:8]
                )
                shortlist_pdf = st.session_state.get(
                    session_pdf_key
                )

                if shortlist_pdf:
                    st.download_button(
                        "Baixar PDF da shortlist",
                        data=shortlist_pdf,
                        file_name=(
                            "nave_shortlist_"
                            + re.sub(
                                r"[^a-z0-9]+",
                                "_",
                                str(
                                    display_brief.get(
                                        "project_name"
                                    )
                                    or "projeto"
                                ).casefold(),
                            ).strip("_")
                            + ".pdf"
                        ),
                        mime="application/pdf",
                        type="primary",
                        use_container_width=True,
                    )

        st.divider()
        st.subheader("Salvar como versão do projeto")

        if execution_results_map:
            total_execution_results = sum(
                len(frame)
                for frame in execution_results_map.values()
                if frame is not None
            )
            st.caption(
                f"O salvamento incluirá a visão geral e "
                f"{total_execution_results} resultados distribuídos "
                f"entre {len(execution_results_map)} execução(ões)."
            )

        version_notes = st.text_input(
            "Observação desta versão",
            placeholder=(
                "Ex.: budget revisado; escopo por praça confirmado."
            ),
            key="recommendation_version_notes",
        )

        if st.button(
            "Salvar consulta e resultados na base",
            type="primary",
            use_container_width=True,
        ):
            try:
                saved = save_recommendation(
                    client,
                    brief=brief,
                    briefing_text=st.session_state.get(
                        "recommendation_source_text",
                        "",
                    ),
                    results_df=results,
                    diagnostic=st.session_state.get(
                        "recommendation_diagnostic"
                    ),
                    source_files=brief.get("source_files") or [],
                    version_notes=version_notes,
                    execution_results=execution_results_map,
                    execution_briefs=execution_briefs_map,
                )

                adaptive = saved.get("adaptive_counts") or {}
                structured_count = sum(adaptive.values())

                st.success(
                    f"Versão {saved['version_number']} salva com "
                    f"{saved['results_saved']} recomendações gerais, "
                    f"{saved.get('execution_results_saved', 0)} "
                    f"recomendações por execução e "
                    f"{structured_count} itens estruturados."
                )
                st.page_link(
                    "pages/4_Historico_de_Projetos.py",
                    label="Abrir histórico do projeto",
                    icon="🕘",
                )
            except Exception as exc:
                report_service_error(
                    "salvamento do projeto",
                    user_message=(
                        "Não foi possível salvar esta versão "
                        "do projeto."
                    ),
                    exception=exc,
                )
