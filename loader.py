"""
Camada de carregamento do painel.
Orquestra FTP -> parser -> plausibilidade -> filtro de picos, com cache do Streamlit.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st

import ftp_client
import limites
import qualidade
from parser import ler_toa5, metadados_toa5
from stations import ESTACOES
from tempo import agora

logger = logging.getLogger(__name__)

SHP_PATH = Path("SHP/MODIMEDIO UMRs.shp")
SHP_RH3_PATH = Path("SHP/RH_III.shp")
RIO_PATH = Path("SHP/rio_paraiba_do_sul.geojson")

COLUNAS_NUMERICAS = [p.chave for p in limites.PARAMETROS]


def _sem_leituras() -> pd.DataFrame:
    """Tabela vazia com as colunas esperadas, para a unidade cujo arquivo não está disponível."""
    colunas = {"TIMESTAMP": pd.Series(dtype="datetime64[ns]")}
    colunas |= {c: pd.Series(dtype="float64") for c in COLUNAS_NUMERICAS}
    return pd.DataFrame(colunas)


def _ler_unidade(caminho: Path | None, coleta: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """Leituras e cabeçalho do .dat de uma unidade; sem arquivo, ou fora do formato, devolve a tabela vazia.

    Fica de fora a linha com horário posterior à coleta (relógio do datalogger adiantado), que
    esconderia o status atual, e a linha repetida.
    """
    if caminho is None:
        return _sem_leituras(), {}
    try:
        cabecalho, leitura = metadados_toa5(caminho), ler_toa5(caminho)
    except (StopIteration, ValueError, KeyError, OSError):
        logger.exception("Arquivo %s fora do formato TOA5.", caminho.name)
        return _sem_leituras(), {}
    leitura = leitura[leitura["TIMESTAMP"] <= coleta].drop_duplicates("TIMESTAMP", keep="last")
    ausentes = [c for c in COLUNAS_NUMERICAS if c not in leitura.columns]
    return leitura.reindex(columns=[*leitura.columns, *ausentes]).reset_index(drop=True), cabecalho


@st.cache_data(ttl=300, show_spinner=False)
def carregar_dados_estacoes() -> dict:
    """
    Baixa os .dat do FTP, no máximo uma vez a cada 5 minutos, e devolve um dicionário com:
      - dados: leituras das três unidades depois do controle de plausibilidade
      - filtrado: a mesma tabela, sem os picos isolados
      - metadados: dict[codigo] -> cabeçalho TOA5
      - ao_vivo: False quando nenhum arquivo veio na coleta e valem as últimas cópias em disco
      - coletado_em: horário desta coleta

    A unidade cujo arquivo não veio usa a última cópia em disco, sem afetar as outras. A falha
    de coleta também fica no cache por 5 minutos: o painel continua navegável, sem esperar o
    tempo limite da conexão a cada clique.
    """
    arquivos = [e.arquivo_dat for e in ESTACOES]
    try:
        baixados = ftp_client.baixar_todas(arquivos)
    except Exception:
        logger.exception("A coleta no FTP do SIGA não respondeu; usando as cópias em disco, se houver.")
        baixados = {}
    caminhos = ftp_client.copias_em_disco(arquivos) | baixados
    coleta = agora()

    brutas, filtradas, metadados = [], [], {}
    for est in ESTACOES:
        leitura, metadados[est.codigo] = _ler_unidade(caminhos.get(est.arquivo_dat), coleta)
        fora_dagua = qualidade.sonda_fora_dagua(leitura)
        df = limites.mascarar_implausiveis(leitura)
        df["estacao"] = est.nome
        df["codigo"] = est.codigo
        df["municipio"] = est.municipio
        df["operadora"] = est.operadora
        brutas.append(df)
        filtradas.append(qualidade.filtrar(df, fora_dagua))

    return {
        "dados": pd.concat(brutas, ignore_index=True),
        "filtrado": pd.concat(filtradas, ignore_index=True),
        "metadados": metadados,
        "ao_vivo": bool(baixados),
        "coletado_em": coleta,
    }


def diagnostico_operacional(df_full: pd.DataFrame, df_filtrado: pd.DataFrame) -> pd.DataFrame:
    """
    Para cada (unidade, parâmetro), o intervalo com leitura válida, a cobertura e quantas
    leituras o filtro de picos retirou.
    """
    linhas = []
    for est in ESTACOES:
        bruto = df_full[df_full["codigo"] == est.codigo]
        filtrado = df_filtrado[df_filtrado["codigo"] == est.codigo]
        total = len(bruto)
        for chave in limites.PARAMS_QUALIDADE:
            validas = bruto.loc[bruto[chave].notna(), "TIMESTAMP"]
            linhas.append({
                "estacao": est.nome,
                "parametro": limites.PARAMS_POR_CHAVE[chave].rotulo,
                "n_validos": len(validas),
                "inicio": validas.min() if len(validas) else None,
                "fim": validas.max() if len(validas) else None,
                "cobertura_pct": round(100 * len(validas) / total, 1) if total else 0.0,
                "filtradas": int(bruto[chave].notna().sum() - filtrado[chave].notna().sum()),
            })
    return pd.DataFrame(linhas)


def forcar_atualizacao() -> None:
    """Descarta a coleta em cache; a próxima execução da página baixa os arquivos de novo."""
    carregar_dados_estacoes.clear()


@st.cache_data(show_spinner=False)
def carregar_pontos_geograficos() -> gpd.GeoDataFrame:
    """Carrega o shapefile das UMR e reprojeta para WGS84."""
    gdf = gpd.read_file(SHP_PATH).to_crs(epsg=4326)
    gdf["lon"] = gdf.geometry.x
    gdf["lat"] = gdf.geometry.y
    return gdf


@st.cache_data(show_spinner=False)
def carregar_limite_rh3() -> gpd.GeoDataFrame | None:
    """Carrega o polígono da RH-III (Médio Paraíba do Sul) reprojetado para WGS84."""
    if not SHP_RH3_PATH.exists():
        return None
    return gpd.read_file(SHP_RH3_PATH).to_crs(epsg=4326)


@st.cache_data(show_spinner=False)
def carregar_rio() -> dict:
    """Eixo do rio Paraíba do Sul na RH-III, em GeoJSON."""
    return json.loads(RIO_PATH.read_text(encoding="utf-8"))


def pontos_com_estacoes() -> pd.DataFrame:
    """Coordenadas de cada UMR, pela referência de localização (campo SITE do shapefile)."""
    gdf = carregar_pontos_geograficos()
    df_est = pd.DataFrame([{"codigo": e.codigo, "SITE": e.site_shp} for e in ESTACOES])
    return df_est.merge(gdf[["SITE", "lon", "lat"]], on="SITE", how="left")
