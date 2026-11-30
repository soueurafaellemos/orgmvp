from __future__ import annotations

import streamlit as st

from branding import NAVE_APP_ICON, apply_nave_branding, page_header
from nave_data_client import get_nave_client
from runtime_ui import require_app_access
from project_requirement_response_truth_reader import (
    VERSION, PROJECTS, CHAMBINHO, JOVI, read_governed_response_truth,
)

st.set_page_config(
    page_title="Respostas Comprovadas | NAVE by VOE",
    page_icon=NAVE_APP_ICON,
    layout="wide",
)

# Unlike the legacy wrapper, this explicitly stops on failed authentication.
if not require_app_access():
    st.stop()
apply_nave_branding()

page_header(
    "Respostas comprovadas",
    (
        "O que a NAVE consegue demonstrar com evidência persistida. "
        "Uma recomendação automática não se transforma em verdade."
    ),
    eyebrow="NAVE by VOE · Memória Histórica Governada",
)

project_id = st.selectbox(
    "Projeto",
    [CHAMBINHO, JOVI],
    format_func=lambda project: PROJECTS[project]["name"],
)

st.caption(
    "Esta página consulta somente registros já persistidos e verificados. "
    "Não executa probes, não realiza novas gravações e não altera o read_mode."
)

if st.button("Consultar respostas e evidências", type="primary"):
    with st.spinner("Lendo o ledger governado sem realizar alterações..."):
        try:
            result = read_governed_response_truth(get_nave_client(), project_id)
        except Exception as exc:
            # Avoid leaking URL, API keys, response headers or connection strings.
            st.error(
                "Não foi possível consultar a memória governada neste momento. "
                "A conexão Streamlit → Supabase pode estar indisponível. "
                "Nenhum registro foi alterado."
            )
            st.caption("Tipo de erro (sem dados sensíveis): " + type(exc).__name__)
            st.stop()

    if result["status"] != "PASS_GOVERNED_CONSUMPTION":
        st.error(
            "A memória não passou na reconciliação de integridade. "
            "Nenhuma resposta será exibida como comprovada."
        )
        with st.expander("Controles que impediram a apresentação"):
            st.json({
                "version": result["version"],
                "status": result["status"],
                "blockers": result["blockers"],
            })
        st.stop()

    counts = result["counts"]
    a, b, c, d = st.columns(4)
    a.metric("Requisitos atuais", counts["requirements_current"])
    b.metric("Respostas comprovadas", counts["verified_response"])
    c.metric("Sem resposta persistida", counts["no_persisted_response_truth"])
    d.metric("Evidence links", counts["evidence_links"])

    st.caption(
        "Read side governado · não certifica a execução de todo o projeto · "
        "sem cutover, sem Human Review automática"
    )

    if not result["records"]:
        st.info(
            "Nenhuma Response Truth governada persistida para este projeto. "
            "Isso não significa que a execução não aconteceu; apenas que "
            "não há comprovação neste ledger."
        )
    else:
        for item in result["records"]:
            title = item["title"] or item["obligation"] or "Requisito sem título disponível"
            with st.container(border=True):
                st.subheader(title)
                if item["obligation"] and item["obligation"] != title:
                    st.write(item["obligation"])
                st.write("**Estado:** resposta verificada por contrato governado")
                for evidence in item["evidence"]:
                    locator = evidence["locator"] or "sem localizador disponível"
                    st.write("**Evidência de suporte** · " + locator)
                    st.write(evidence["text"])
                with st.expander("Rastreabilidade e proveniência"):
                    st.caption("Event ID: " + item["event_id"])
                    st.caption("Requirement ID: " + item["requirement_id"])
                    st.caption(
                        "Evidence Unit ID: "
                        + ", ".join(e["unit_id"] for e in item["evidence"])
                    )
                    st.caption("Contrato: " + item["source_contract_version"])
                    st.caption("Signature: " + item["event_signature"])

st.caption(
    VERSION
    + " · Somente leitura · nenhuma escrita, promoção automática a Truth "
    "ou alteração de read_mode."
)
