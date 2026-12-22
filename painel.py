"""
Painel de Monitoramento Qualitativo em Tempo Real
Comitê de Bacia Hidrográfica do Médio Paraíba do Sul (CBH-MPS)

Streamlit + Plotly + Folium. Regras de classe em limites.py e stations.py; filtro, nível e
alerta em qualidade.py; cores, cartões, gráficos e mapa em visual.py.
"""

from __future__ import annotations

import io
import time
import zipfile
from datetime import timedelta

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from streamlit_folium import st_folium

import loader
import qualidade
import visual
from ftp_client import CACHE_DIR
from limites import (
    CLASSES,
    PARAMETROS,
    PARAMS_AUX,
    PARAMS_COM_LIMITE,
    PARAMS_POR_CHAVE,
    PARAMS_QUALIDADE,
    classe_de_comparacao,
    limites_da_classe,
)
from stations import ESTACOES
from tempo import agora

VISAO_GERAL, POR_UMR, COMPARATIVO, SOBRE = "Visão Geral", "Por UMR", "Comparativo entre UMR", "Sobre"

JANELAS = {
    "Últimas 24 h": timedelta(days=1),
    "Últimos 3 dias": timedelta(days=3),
    "Últimos 7 dias": timedelta(days=7),
    "Tudo": None,
}

RECARGA = timedelta(minutes=5)


def coluna_numerica(rotulo: str | None = None):
    """Coluna de tabela com o separador decimal do idioma do navegador, como no resto da página."""
    return st.column_config.NumberColumn(rotulo, format="localized")


# Nomes na tabela de leituras; os arquivos para baixar mantêm os nomes gravados pelo datalogger.
COLUNAS_DA_TABELA = {
    "TIMESTAMP": st.column_config.DatetimeColumn("Data e hora", format="DD/MM/YYYY HH:mm"),
    "RECORD": "Registro",
    "Temp_Logger": coluna_numerica("Temperatura do datalogger (°C)"),
    **{p.chave: coluna_numerica(p.rotulo_unidade) for p in PARAMETROS},
}


# =============================================================================
# CONFIGURAÇÃO
# =============================================================================

st.set_page_config(
    page_title="MODIMEDIO - CBH MPS",
    page_icon="logo/LOGO - CBH MPS_colorida.png",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(visual.CSS, unsafe_allow_html=True)

inicio_da_execucao = time.monotonic()
instante = agora()


@st.fragment(run_every=RECARGA)
def recarga_automatica() -> None:
    """Refaz a página a cada 5 minutos com a tela aberta: leitura nova e alerta entram sem clique."""
    if time.monotonic() - inicio_da_execucao > RECARGA.total_seconds() / 2:
        st.rerun()


# =============================================================================
# CARGA
# =============================================================================

with st.spinner("Carregando as leituras das UMR..."):
    carga = loader.carregar_dados_estacoes()
    df_pontos = loader.pontos_com_estacoes()

df_bruto, df_filtrado = carga["dados"], carga["filtrado"]

# Fim das janelas de gráfico e de percentual: agora ou, sem coleta, a última leitura recebida.
ate_agora = carga["ao_vivo"] or df_bruto.empty
fim_da_serie = instante if ate_agora else df_bruto["TIMESTAMP"].max()
rotulo_da_janela = "Janela:" if ate_agora else f"Janela até {fim_da_serie.strftime('%d/%m/%Y às %H:%M')}:"
filtrado_por_umr = {e.codigo: df_filtrado[df_filtrado["codigo"] == e.codigo] for e in ESTACOES}

# Nível e alerta usam sempre a série filtrada, com ou sem o filtro ligado nos gráficos.
situacoes = {e.codigo: qualidade.avaliar_unidade(filtrado_por_umr[e.codigo], e.classe, instante) for e in ESTACOES}


def recortar(df: pd.DataFrame, janela: str) -> pd.DataFrame:
    """Leituras da janela, sem a do instante inicial: a mesma conta do percentual de conformidade."""
    duracao = JANELAS[janela]
    return df if duracao is None else df[df["TIMESTAMP"] > fim_da_serie - duracao]


def limites_do_periodo(df: pd.DataFrame, janela: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Início e fim da janela; em "Tudo", o período com telemetria da unidade."""
    duracao = JANELAS[janela]
    if duracao is not None:
        return fim_da_serie - duracao, fim_da_serie
    return df["TIMESTAMP"].min() - qualidade.INTERVALO, df["TIMESTAMP"].max()


# =============================================================================
# BARRA LATERAL
# =============================================================================

def zip_dat_brutos() -> bytes:
    """Empacota os .dat brutos da última coleta num ZIP em memória."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for est in ESTACOES:
            arquivo = CACHE_DIR / est.arquivo_dat
            if arquivo.exists():
                zf.write(arquivo, arcname=est.arquivo_dat)
    return buf.getvalue()


def csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")


st.sidebar.image("logo/LOGO - CBH MPS_colorida.png", width=180)
st.sidebar.title("MODIMEDIO")
st.sidebar.caption("Monitoramento qualitativo em tempo real")
st.sidebar.markdown("**CBH-MPS · GT SIGA**")
st.sidebar.divider()

pagina = st.sidebar.radio("Navegação", [VISAO_GERAL, POR_UMR, COMPARATIVO, SOBRE], index=0)

# Volta ao topo ao mudar de página (sem isso, a página nova abre na rolagem da anterior)
if st.session_state.setdefault("pagina_anterior", pagina) != pagina:
    st.session_state.pagina_anterior = pagina
    components.html(
        """
        <script>
            const doc = window.parent.document;
            doc.querySelectorAll('section.main, [data-testid="stMain"], [data-testid="stAppViewContainer"]').forEach(el => {
                el.scrollTo({top: 0, behavior: 'instant'});
            });
            window.parent.scrollTo({top: 0, behavior: 'instant'});
        </script>
        """,
        height=0,
        width=0,
    )

st.sidebar.divider()

filtro_ligado = st.sidebar.toggle(
    "Filtrar picos isolados",
    value=True,
    help="Retira dos gráficos, das tabelas e dos percentuais a leitura que salta em relação às vizinhas e volta ao "
    "patamar em até 10 minutos. Subidas que persistem, como as de chuva, continuam; em período de turbidez agitada, "
    "picos curtos podem permanecer. O status e o alerta usam sempre a série filtrada. Os arquivos da seção Baixar "
    "dados não passam pelo filtro.",
)
df_vis = df_filtrado if filtro_ligado else df_bruto

# Por callback, e não por st.rerun(): a página é refeita inteira, e a unidade e a janela escolhidas ficam.
st.sidebar.button("Atualizar dados agora", width="stretch", on_click=loader.forcar_atualizacao)

momento_coleta = carga["coletado_em"].strftime("%d/%m/%Y %H:%M")
if carga["ao_vivo"]:
    st.sidebar.caption(f"Coleta: {momento_coleta}, refeita a cada 5 min.")
else:
    st.sidebar.caption(f"Última tentativa de coleta: {momento_coleta}. Nova tentativa a cada 5 min.")

st.sidebar.divider()

with st.sidebar.expander("Baixar dados", expanded=False):
    if df_bruto.empty:
        st.caption("Os arquivos ficam disponíveis aqui assim que a coleta for concluída.")
    else:
        carimbo = instante.strftime("%Y%m%d_%H%M")
        st.caption("Leituras das três UMR, sem o filtro de picos.")
        st.download_button(
            label="ZIP, arquivos .dat originais",
            data=zip_dat_brutos,
            file_name=f"modimedio_dat_{carimbo}.zip",
            mime="application/zip",
            width="stretch",
            help="Arquivos TOA5 das três UMR, como saem dos dataloggers",
        )
        st.download_button(
            label="CSV consolidado das três UMR",
            data=lambda: csv(df_bruto),
            file_name=f"modimedio_consolidado_{carimbo}.csv",
            mime="text/csv",
            width="stretch",
            help="Uma linha por leitura, depois do controle de plausibilidade",
        )

with st.sidebar.expander("Sobre os dados", expanded=False):
    st.markdown(
        """
        - **Três sondas multiparâmetro** na calha do rio Paraíba do Sul, em Resende, Volta Redonda e Paraíba do Sul.
        - Leitura a cada **5 minutos**, por datalogger Campbell CR300.
        - Transmissão para o servidor do SIGA-AGEVAP.
        - Classes e limites: **CONAMA 357/2005** (águas doces).
        """
    )

st.sidebar.caption("CBH Médio Paraíba do Sul")
st.sidebar.caption("Atualizado em dezembro/2026")


# =============================================================================
# AVISOS COMUNS ÀS PÁGINAS
# =============================================================================

def aviso_de_coleta() -> None:
    """Informa, sem termo técnico, quando a coleta automática não respondeu."""
    if carga["ao_vivo"]:
        return
    if df_bruto.empty:
        complemento = "A classe do rio e os limites continuam disponíveis para consulta."
    else:
        ultima = df_bruto["TIMESTAMP"].max().strftime("%d/%m/%Y às %H:%M")
        complemento = f"Os gráficos e percentuais são de períodos encerrados em {ultima}, a última leitura recebida."
    st.info(
        f"A coleta automática está temporariamente indisponível. {complemento} "
        "As leituras novas entram sozinhas assim que a conexão for restabelecida.",
        icon=":material/sync:",
    )


def mostrar_alertas(estacoes) -> None:
    """Alerta para o comitê, os municípios e as estações: mediana de 1 h abaixo da Classe 3."""
    textos = [visual.texto_do_alerta(e, a) for e in estacoes for a in situacoes[e.codigo].alertas]
    if textos:
        st.error("\n\n".join([
            "**Alerta de qualidade da água do rio**",
            *textos,
            "A Classe 3 é a menos exigente que a Resolução CONAMA 357/2005 destina ao abastecimento humano após "
            "tratamento (art. 4º). Aviso automático e indicativo, sobre a água do rio antes da captação e do tratamento. "
            "Não se refere à água distribuída à população.",
        ]), icon=":material/warning:")
    elif any(situacoes[e.codigo].nivel != qualidade.SEM_LEITURA for e in estacoes):
        st.caption("Nenhum alerta em curso nas UMR com leitura recente.")


def series_temporais(df: pd.DataFrame, chaves: list[str], estacoes) -> None:
    """Um gráfico por parâmetro; os que não têm leitura na janela vão numa linha só."""
    ausentes = []
    for chave in chaves:
        fig = visual.grafico_temporal(df, chave, estacoes)
        if fig is None:
            ausentes.append(PARAMS_POR_CHAVE[chave].rotulo)
        else:
            st.plotly_chart(fig, width="stretch", key=f"grafico_{chave}")
    if ausentes:
        st.caption(f"Sem leitura na janela selecionada: {', '.join(ausentes)}.")


# =============================================================================
# PÁGINA: VISÃO GERAL
# =============================================================================

if pagina == VISAO_GERAL:
    st.title("Monitoramento qualitativo do Médio Paraíba do Sul")
    st.caption(
        "Três unidades de monitoramento remoto (UMR) na calha do rio Paraíba do Sul, com leitura a cada 5 minutos. "
        "Dados transmitidos automaticamente, sujeitos a oscilações e atualizações. A comparação com as classes da "
        "Resolução CONAMA 357/2005 é indicativa; leia o aviso de uso dos dados na página Sobre."
    )
    aviso_de_coleta()
    mostrar_alertas(ESTACOES)

    periodo = "7 dias" if ate_agora else f"7 dias até {fim_da_serie.strftime('%d/%m')}"
    cartoes = []
    for est in ESTACOES:
        df_est = df_vis[df_vis["codigo"] == est.codigo]
        semana = {
            c: qualidade.conformidade(df_est, c, est.classe, fim_da_serie - timedelta(days=7), fim_da_serie)
            for c in PARAMS_COM_LIMITE
        }
        cartoes.append(visual.cartao_umr(est, situacoes[est.codigo], semana, instante, periodo))
    st.html(visual.cartoes(cartoes))
    st.caption(
        "Mediana de 1 h: leituras da hora que termina na última recebida; define o status da unidade. 7 dias: parcela "
        "das leituras do período que atende aos limites. OD: oxigênio dissolvido. Traço: sem leitura no período."
    )

    col_mapa, col_legenda = st.columns([5, 3], gap="medium")
    with col_mapa:
        st.subheader("Classe do rio e status do monitoramento")
        st_folium(
            visual.mapa(ESTACOES, df_pontos, situacoes, loader.carregar_rio(), loader.carregar_limite_rh3()),
            height=520,
            width=None,
            returned_objects=[],
        )
    with col_legenda:
        st.subheader("Como ler o mapa")
        st.html(visual.legenda_mapa(ESTACOES))
        st.caption(
            "A Classe 2 é a que a Resolução CONAMA 357/2005 adota, em regra, enquanto não há enquadramento aprovado "
            "(art. 42). Detalhes na página Sobre."
        )

    with st.expander("Diagnóstico operacional das sondas (cobertura por parâmetro)", expanded=False):
        st.caption(
            "Período com leitura de cada parâmetro depois do controle de plausibilidade, parcela da telemetria que ele "
            "cobre e número de leituras retiradas pelo filtro de picos."
        )
        diagnostico = loader.diagnostico_operacional(df_bruto, df_filtrado)
        for coluna in ("inicio", "fim"):
            diagnostico[coluna] = [x.strftime("%d/%m/%Y %H:%M") if pd.notna(x) else "—" for x in diagnostico[coluna]]
        diagnostico.columns = ["UMR", "Parâmetro", "Leituras", "Início", "Fim", "Cobertura (%)", "Retiradas pelo filtro"]
        st.dataframe(
            diagnostico, width="stretch", hide_index=True,
            column_config={c: coluna_numerica() for c in ("Leituras", "Cobertura (%)", "Retiradas pelo filtro")},
        )
        st.caption("A faixa de plausibilidade de cada parâmetro está na página Sobre.")

    st.divider()
    st.subheader("Série temporal dos parâmetros de qualidade")
    janela = st.radio(rotulo_da_janela, list(JANELAS), horizontal=True, index=2, key="janela_geral")
    df_janela = recortar(df_vis, janela)
    if df_janela.empty:
        st.info("Sem leitura na janela selecionada.")
    else:
        series_temporais(df_janela, PARAMS_QUALIDADE, ESTACOES)


# =============================================================================
# PÁGINA: POR UMR
# =============================================================================

elif pagina == POR_UMR:
    st.title("Detalhamento por UMR")
    nome = st.radio("Unidade:", [e.nome for e in ESTACOES], horizontal=True)
    est = next(e for e in ESTACOES if e.nome == nome)
    situacao = situacoes[est.codigo]
    df_est = df_vis[df_vis["codigo"] == est.codigo].drop(columns=["estacao", "codigo", "municipio", "operadora"])
    comparacao = CLASSES[classe_de_comparacao(est.classe)].rotulo

    aviso_de_coleta()
    mostrar_alertas([est])

    col_nome, col_modelo, col_telemetria = st.columns([2, 1, 1])
    with col_nome:
        st.html(
            f'<div class="discreto">Unidade de Monitoramento Remoto:</div><div class="umr-nome">{est.municipio}</div>'
            f"{visual.selo_classe(est)}{visual.selo_nivel(situacao.nivel, est)}"
        )
    col_modelo.metric("Modelo do datalogger", carga["metadados"].get(est.codigo, {}).get("modelo") or "—")
    telemetria = situacao.ultima_telemetria
    col_telemetria.metric("Última telemetria", telemetria.strftime("%d/%m/%Y %H:%M") if telemetria is not None else "—")

    st.subheader("Última leitura")
    st.html(visual.leituras_atuais(est, situacao, filtrado_por_umr[est.codigo], instante))

    st.divider()
    st.subheader("Série temporal")
    janela = st.radio(rotulo_da_janela, list(JANELAS), horizontal=True, index=2, key="janela_umr")
    df_plot = recortar(df_est, janela)

    if not df_est.empty:
        inicio, fim = limites_do_periodo(df_est, janela)
        resultados = [qualidade.conformidade(df_est, c, est.classe, inicio, fim) for c in PARAMS_COM_LIMITE]
        resultados = [r for r in resultados if r is not None]
        st.markdown(f"**Conformidade com a {comparacao} na janela**")
        if resultados:
            st.html(visual.quadro_conformidade(est, resultados))
        else:
            st.caption("O percentual aparece quando há leitura em pelo menos um quarto da janela.")

    # Nomes curtos, para as quatro abas caberem na tela do celular.
    aba_qualidade, aba_operacao, aba_excedencias, aba_tabela = st.tabs(
        ["Qualidade", "Meteorologia", "Excedências", "Tabela"]
    )
    with aba_qualidade:
        series_temporais(df_plot.assign(codigo=est.codigo), PARAMS_QUALIDADE, [est])
        if filtro_ligado:
            bruto = recortar(df_bruto[df_bruto["codigo"] == est.codigo], janela)
            retiradas = {
                PARAMS_POR_CHAVE[c].rotulo: int(bruto[c].notna().sum() - df_plot[c].notna().sum()) for c in PARAMS_QUALIDADE
            }
            texto = ", ".join(f"{rotulo} ({n})" for rotulo, n in retiradas.items() if n)
            if texto:
                st.caption(f"Leituras retiradas pelo filtro de picos na janela: {texto}.")
    with aba_operacao:
        series_temporais(df_plot.assign(codigo=est.codigo), PARAMS_AUX, [est])
    with aba_excedencias:
        st.caption(
            "Dados sob controle primário de plausibilidade, sem validação laboratorial. Excedência indicativa ao "
            f"referencial da Resolução CONAMA 357/2005 ({comparacao}) não constitui enquadramento nem caracterização "
            "de infração."
        )
        exc = qualidade.excedencias(df_plot, est.classe)
        if not df_plot[PARAMS_COM_LIMITE].notna().any(axis=None):
            st.info("Sem leitura na janela selecionada.")
        elif exc.empty:
            st.info(f"Sem excedência ao referencial da {comparacao} na janela selecionada.")
        else:
            tabela = pd.DataFrame({
                "Data e hora": exc["TIMESTAMP"],
                "Parâmetro": exc["chave"].map(lambda c: PARAMS_POR_CHAVE[c].rotulo),
                "Valor": exc["valor"],
                "Unidade": exc["chave"].map(lambda c: PARAMS_POR_CHAVE[c].unidade),
                f"Limite da {comparacao}": exc["sentido"] + " " + exc["limite"].map(visual.fmt_limite),
                "Nível": exc["abaixo_da_minima"].map({True: "abaixo da Classe 3", False: "na Classe 3"}),
            })
            st.markdown(f"**{visual.fmt_br(len(tabela), 0)}** leitura(s) fora do referencial da {comparacao} na janela.")
            st.dataframe(
                tabela, width="stretch", hide_index=True,
                column_config={
                    "Data e hora": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"), "Valor": coluna_numerica(),
                },
            )
            st.download_button(
                "Baixar excedências (CSV)",
                data=lambda: csv(tabela),
                file_name=f"excedencias_{est.codigo}_{instante.strftime('%Y%m%d_%H%M')}.csv",
                mime="text/csv",
            )
    with aba_tabela:
        st.dataframe(
            df_plot.sort_values("TIMESTAMP", ascending=False), width="stretch", hide_index=True,
            column_config=COLUNAS_DA_TABELA,
        )
        st.download_button(
            "Baixar a tabela (CSV)",
            data=lambda: csv(df_plot),
            file_name=f"leituras_{est.codigo}_{instante.strftime('%Y%m%d_%H%M')}.csv",
            mime="text/csv",
        )


# =============================================================================
# PÁGINA: COMPARATIVO
# =============================================================================

elif pagina == COMPARATIVO:
    st.title("Comparativo entre UMR")
    st.caption("Um parâmetro por vez, com as unidades que têm leitura no período escolhido.")
    aviso_de_coleta()

    chave = st.selectbox(
        "Parâmetro:",
        options=PARAMS_QUALIDADE + PARAMS_AUX,
        format_func=lambda c: PARAMS_POR_CHAVE[c].rotulo_unidade,
    )
    janela = st.radio(rotulo_da_janela, list(JANELAS), horizontal=True, index=2, key="janela_comparativo")
    df_plot = recortar(df_vis, janela)

    fig = visual.grafico_temporal(df_plot, chave, ESTACOES, altura=500)
    if fig is None:
        st.info("Sem leitura do parâmetro na janela selecionada.")
    else:
        st.plotly_chart(fig, width="stretch")

    st.subheader("Estatísticas no período")
    linhas = []
    for est in ESTACOES:
        valores = df_plot.loc[df_plot["codigo"] == est.codigo, chave].dropna()
        resumo = valores.agg(["min", "max", "mean", "median"]) if len(valores) else {}
        linhas.append({
            "UMR": est.nome,
            "Leituras": visual.fmt_br(len(valores), 0),
            "Mínimo": visual.fmt_br(resumo.get("min")),
            "Máximo": visual.fmt_br(resumo.get("max")),
            "Média": visual.fmt_br(resumo.get("mean")),
            "Mediana": visual.fmt_br(resumo.get("median")),
        })
    st.dataframe(pd.DataFrame(linhas), width="stretch", hide_index=True)


# =============================================================================
# PÁGINA: SOBRE
# =============================================================================

elif pagina == SOBRE:
    st.title("Sobre o painel")
    st.markdown(
        """
        O painel reúne, em intervalos de **5 minutos**, as leituras de **três sondas multiparâmetro** instaladas na calha
        do rio Paraíba do Sul, em Resende, Volta Redonda e Paraíba do Sul, em parceria entre o **Comitê de Bacia
        Hidrográfica do Médio Paraíba do Sul (CBH-MPS)** e os prestadores de saneamento dos três municípios. Cada Unidade
        de Monitoramento Remoto (UMR) é identificada pelo município.

        As leituras são registradas por dataloggers Campbell Scientific CR300 e transmitidas ao servidor do SIGA-AGEVAP.
        """
    )

    st.subheader("Unidades e classe do rio")
    st.dataframe(
        pd.DataFrame([
            {
                "Código": e.codigo,
                "Unidade": e.nome,
                "Prestador de saneamento": e.operadora,
                "Classe do rio": CLASSES[e.classe].rotulo,
            }
            for e in ESTACOES
        ]),
        width="stretch",
        hide_index=True,
    )
    st.markdown(
        """
        Nas três unidades, o rio Paraíba do Sul é **Classe 2**: enquanto não há enquadramento aprovado, é a classe que a
        Resolução CONAMA 357/2005 adota, em regra, para as águas doces (art. 42). São águas que podem ser destinadas ao
        abastecimento humano após tratamento convencional, à proteção das comunidades aquáticas, à recreação de contato
        primário, à irrigação e à pesca.

        A proposta de enquadramento dos rios federais aprovada pelo CEIVAP (Deliberação nº 363/2026) ainda não está em
        vigor. Ela mantém a Classe 2 em Resende e em Volta Redonda e lista como Classe Especial o trecho que passa por
        Paraíba do Sul, em razão do Refúgio de Vida Silvestre Estadual do Médio Paraíba, com a discussão em aberto para a
        etapa político-institucional.
        """
    )

    st.subheader("Classes e limites da Resolução CONAMA 357/2005")

    def faixa(chave: str, codigo: str) -> str:
        minimo, maximo = limites_da_classe(chave, codigo)
        if minimo is not None and maximo is not None:
            return f"{visual.fmt_limite(minimo)} a {visual.fmt_limite(maximo)}"
        if minimo is not None:
            return f"no mínimo {visual.fmt_limite(minimo)}"
        return f"até {visual.fmt_limite(maximo)}" if maximo is not None else "condições naturais"

    st.dataframe(
        pd.DataFrame([
            {
                "Classe": c.rotulo,
                "Abastecimento humano": c.abastecimento,
                **{PARAMS_POR_CHAVE[k].rotulo_unidade: faixa(k, c.codigo) for k in PARAMS_COM_LIMITE},
            }
            for c in CLASSES.values()
        ]),
        width="stretch",
        hide_index=True,
    )
    st.caption(
        "A Classe 4 não se destina ao abastecimento humano. NTU equivale à unidade nefelométrica de turbidez (UNT) da "
        "resolução. Temperatura, condutividade e potencial redox não têm limite por classe e são informativos."
    )

    st.subheader("Níveis de conformidade e alerta")
    st.markdown(
        """
        O status de cada unidade usa a mediana de uma hora de leituras, a que termina na última recebida, para não mudar
        com um valor isolado, e vale o parâmetro em pior nível. É um critério operacional do painel. A comparação considera
        pH, oxigênio dissolvido e turbidez, os parâmetros da sonda com limite por classe; a resolução prevê também outros.

        - **Dentro da Classe 2:** os parâmetros com leitura atendem aos limites.
        - **Fora da Classe 2:** algum parâmetro não atende ao limite dela, mas ainda atende à Classe 3.
        - **Alerta:** algum parâmetro está abaixo da Classe 3, a menos exigente que ainda admite abastecimento humano após
          tratamento (art. 4º). O aviso fica no alto da Visão Geral e da página da unidade enquanto houver leitura recente
          nessa condição. Interrupções de até 1 hora contam no mesmo episódio.
        - **Sem leitura recente:** nenhuma leitura nas últimas 2 horas. Depois de uma pausa, o status volta com três
          leituras.

        O percentual de conformidade é a parcela das leituras do período que atende aos limites da classe. Ele aparece
        quando há leitura em pelo menos um quarto da janela.
        """
    )

    st.subheader("Filtro de picos isolados")
    st.markdown(
        """
        O filtro retira a leitura que salta em relação às vizinhas e volta ao patamar em até 10 minutos, e a leitura feita
        com a sonda fora da água. A subida que persiste por três leituras ou mais, como a causada por chuva, permanece. Em
        período de turbidez agitada, picos curtos podem permanecer. Uma leitura nova que salta aparece depois de confirmada
        pelas seguintes.

        O filtro pode ser desligado na barra lateral. Os arquivos da seção Baixar dados, também na barra lateral, não passam
        por ele: o ZIP traz os originais dos dataloggers, e o CSV consolidado, as leituras depois do controle de
        plausibilidade.
        """
    )

    st.subheader("Parâmetros monitorados")
    st.dataframe(
        pd.DataFrame([
            {
                "Parâmetro": p.rotulo,
                "Unidade": p.unidade or "—",
                "Faixa de plausibilidade": p.faixa_plausivel or "—",
                "Descrição": p.descricao,
            }
            for p in PARAMETROS
        ]),
        width="stretch",
        height="content",
        hide_index=True,
    )

    st.subheader("Aviso de uso dos dados")
    st.markdown(
        """
        Os dados exibidos saem dos dataloggers a cada 5 minutos e passam apenas por um controle primário de
        plausibilidade e pelo filtro de picos isolados, sem validação laboratorial. Os valores podem oscilar e ser
        atualizados ou revistos posteriormente.

        A comparação com os limites da Resolução CONAMA 357/2005 é indicativa. Antes de qualquer uso normativo, verifique
        o enquadramento aplicável ao trecho do rio. Excedência ao referencial não constitui enquadramento nem
        caracterização de infração. O alerta trata da água do rio antes da captação e do tratamento, e não da água
        distribuída à população.
        """
    )
    st.divider()
    st.caption("CBH Médio Paraíba do Sul · GT SIGA · Dados: SIGA-AGEVAP")

recarga_automatica()
