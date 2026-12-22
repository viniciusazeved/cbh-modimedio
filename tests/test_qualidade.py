"""
Testes das regras do painel: plausibilidade, filtro de picos, nível, alerta, conformidade e classe do rio.

Uso, na raiz do projeto:
    uv run --with pytest pytest -q tests
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import limites  # noqa: E402
import loader  # noqa: E402
import qualidade  # noqa: E402
import visual  # noqa: E402
from stations import ESTACOES, ESTACOES_POR_CODIGO  # noqa: E402

INICIO = pd.Timestamp("2026-08-01 00:00")


def serie(valores, inicio=INICIO) -> pd.Series:
    """Série de 5 em 5 minutos, indexada pelo horário."""
    return pd.Series(np.asarray(valores, dtype=float), index=pd.date_range(inicio, periods=len(valores), freq="5min"))


def tabela(inicio=INICIO, **colunas) -> pd.DataFrame:
    """Tabela com as colunas da sonda; as que não forem dadas ficam sem leitura."""
    n = len(next(iter(colunas.values())))
    base = {"TIMESTAMP": pd.date_range(inicio, periods=n, freq="5min")}
    base |= {c: colunas.get(c, [np.nan] * n) for c in limites.PARAMS_QUALIDADE + ["Prof"]}
    return pd.DataFrame(base).astype({c: float for c in base if c != "TIMESTAMP"})


def fim(s: pd.Series) -> pd.Timestamp:
    return s.index[-1]


# =============================================================================
# PLAUSIBILIDADE E FILTRO
# =============================================================================

def test_plausibilidade_do_ar():
    df = pd.DataFrame({"TempExt": [22.0, -33.5, 171.3], "UmidadeRelativa": [80.0, 4.9, 61.0]})
    limpa = limites.mascarar_implausiveis(df)
    assert limpa["TempExt"].tolist()[0] == 22.0 and limpa["TempExt"].isna().tolist() == [False, True, True]
    assert limpa["UmidadeRelativa"].isna().tolist() == [False, True, True]  # mesmo sensor da temperatura
    assert limites.mascarar_implausiveis(pd.DataFrame({"UmidadeRelativa": [277.0]}))["UmidadeRelativa"].isna().all()


@pytest.mark.parametrize("duracao", [1, 2])
def test_pico_de_ate_duas_leituras_sai(duracao):
    valores = [20.0] * 40
    valores[20:20 + duracao] = [900.0] * duracao
    marcadas = qualidade.picos_isolados(serie(valores), "Turb")
    assert np.flatnonzero(marcadas).tolist() == list(range(20, 20 + duracao))


@pytest.mark.parametrize("duracao", [3, 6, 24])
def test_subida_que_persiste_fica(duracao):
    valores = [20.0] * 60
    valores[20:20 + duracao] = [300.0] * duracao
    assert not qualidade.picos_isolados(serie(valores), "Turb").any()


def test_subida_e_descida_graduais_ficam():
    valores = np.concatenate([np.full(24, 20.0), np.linspace(20, 400, 12), np.linspace(400, 20, 48), np.full(24, 20.0)])
    assert not qualidade.picos_isolados(serie(valores), "Turb").any()


def test_oscilacao_de_evento_de_turbidez_alta_fica():
    sorteio = np.random.default_rng(7)
    valores = 350 + sorteio.normal(0, 90, 200)
    assert qualidade.picos_isolados(serie(valores), "Turb").mean() < 0.02


def test_salto_no_fim_da_serie_espera_a_terceira_leitura():
    base = [20.0] * 40
    assert qualidade.picos_isolados(serie(base + [300.0]), "Turb")[-1:].all()
    assert qualidade.picos_isolados(serie(base + [300.0] * 2), "Turb")[-2:].all()
    assert not qualidade.picos_isolados(serie(base + [300.0] * 3), "Turb").any()


def test_duracao_do_pico_conta_pelo_relogio():
    s = serie([20.0] * 40)
    s.iloc[[20, 23]] = 900.0
    # Faltam as duas leituras do meio: o valor pode ter ficado alto por 20 minutos, então permanece.
    assert not qualidade.picos_isolados(s.drop(s.index[[21, 22]]), "Turb").any()
    # Com as leituras do meio no patamar, são dois picos isolados.
    assert np.flatnonzero(qualidade.picos_isolados(s, "Turb")).tolist() == [20, 23]


def test_salto_menor_que_o_minimo_do_parametro_fica():
    valores = [20.0] * 40
    valores[20] = 20.0 + qualidade.SALTO_MINIMO["Turb"] - 1
    assert not qualidade.picos_isolados(serie(valores), "Turb").any()


def test_serie_curta_e_vazia_nao_quebram():
    assert not qualidade.picos_isolados(serie([20.0, 900.0, 20.0]), "Turb").any()
    assert not qualidade.picos_isolados(serie([np.nan] * 10), "Turb").any()
    vazia = tabela(Turb=[20.0]).iloc[:0]
    assert qualidade.filtrar(vazia).empty


def test_filtro_nao_altera_a_tabela_original_nem_os_auxiliares():
    df = tabela(Turb=[20.0] * 20 + [900.0] + [20.0] * 20, Prof=[0.5] * 41)
    filtrada = qualidade.filtrar(df)
    assert df["Turb"].notna().all()
    assert filtrada["Turb"].isna().sum() == 1
    assert filtrada["Prof"].equals(df["Prof"])


def test_sonda_fora_dagua():
    bruto = tabela(Cond=[90.0, 2.0, 2.0, 0.0], Prof=[0.5, 0.02, 0.6, np.nan])
    assert qualidade.sonda_fora_dagua(bruto).tolist() == [False, True, False, True]
    filtrada = qualidade.filtrar(tabela(pH=[7.0, 7.0], Turb=[20.0, 20.0]), np.array([False, True]))
    assert filtrada["pH"].tolist()[0] == 7.0 and np.isnan(filtrada["pH"].iloc[1])


# =============================================================================
# NÍVEL E ALERTA
# =============================================================================

def test_dentro_da_classe():
    s = serie([20.0] * 24)
    a = qualidade.avaliar_parametro(s, "Turb", "2", fim(s))
    assert (a.nivel, a.valor, a.mediana) == (qualidade.DENTRO, 20.0, 20.0)


def test_uma_leitura_alta_nao_muda_o_nivel():
    s = serie([20.0] * 24 + [500.0])
    assert qualidade.avaliar_parametro(s, "Turb", "2", fim(s)).nivel == qualidade.DENTRO


def test_alerta_quando_a_mediana_da_hora_passa_da_classe_3():
    s = serie([20.0] * 24 + [180.0] * 12)
    a = qualidade.avaliar_parametro(s, "Turb", "2", fim(s))
    assert a.nivel == qualidade.ALERTA
    assert a.desde is not None and INICIO + pd.Timedelta(hours=2) < a.desde <= fim(s)


def test_fora_da_classe_2_e_dentro_da_classe_3():
    s = serie([4.5] * 24)
    assert qualidade.avaliar_parametro(s, "OD", "2", fim(s)).nivel == qualidade.ATENCAO
    assert qualidade.avaliar_parametro(serie([3.5] * 24), "OD", "2", fim(s)).nivel == qualidade.ALERTA


@pytest.mark.parametrize("ph,nivel", [(5.9, "alerta"), (6.0, "dentro"), (9.0, "dentro"), (9.1, "alerta")])
def test_ph_no_limite(ph, nivel):
    s = serie([ph] * 24)
    assert qualidade.avaliar_parametro(s, "pH", "2", fim(s)).nivel == nivel


def test_turbidez_igual_ao_limite_atende():
    s = serie([100.0] * 24)
    assert qualidade.avaliar_parametro(s, "Turb", "2", fim(s)).nivel == qualidade.DENTRO


def test_leitura_antiga_nao_gera_nivel():
    s = serie([500.0] * 24)
    a = qualidade.avaliar_parametro(s, "Turb", "2", fim(s) + pd.Timedelta(hours=2, minutes=1))
    assert (a.nivel, a.valor, a.quando) == (qualidade.SEM_LEITURA, None, fim(s))


def test_volta_de_pausa_espera_tres_leituras():
    antes = serie([20.0] * 24)
    volta = fim(antes) + pd.Timedelta(hours=6)
    for n, nivel in ((1, qualidade.SEM_LEITURA), (2, qualidade.SEM_LEITURA), (3, qualidade.ALERTA)):
        s = pd.concat([antes, serie([500.0] * n, volta)])
        assert qualidade.avaliar_parametro(s, "Turb", "2", fim(s)).nivel == nivel


def test_inicio_do_alerta_atravessa_pausa_curta_e_reinicia_na_longa():
    def com_pausa(minutos):
        primeiro = serie([300.0] * 36)
        return pd.concat([primeiro, serie([300.0] * 36, fim(primeiro) + pd.Timedelta(minutes=minutos))])

    # Os primeiros 30 dias são o histórico consultado: põe leitura normal antes do episódio.
    normal = serie([20.0] * 48, INICIO - pd.Timedelta(hours=4))
    curta, longa = pd.concat([normal, com_pausa(45)]), pd.concat([normal, com_pausa(240)])
    assert qualidade.avaliar_parametro(curta, "Turb", "2", fim(curta)).desde < INICIO + pd.Timedelta(hours=1)
    assert qualidade.avaliar_parametro(longa, "Turb", "2", fim(longa)).desde > INICIO + pd.Timedelta(hours=6)


def test_volta_curta_ao_limite_nao_abre_episodio_novo():
    def com_intervalo(leituras_normais):
        return serie([20.0] * 24 + [180.0] * 24 + [20.0] * leituras_normais + [180.0] * 24)

    primeiro = INICIO + pd.Timedelta(hours=2)
    curto, longo = com_intervalo(8), com_intervalo(36)
    a, b = (qualidade.avaliar_parametro(s, "Turb", "2", fim(s)) for s in (curto, longo))
    assert a.nivel == b.nivel == qualidade.ALERTA
    assert a.desde < primeiro + pd.Timedelta(hours=1)
    assert b.desde > primeiro + pd.Timedelta(hours=5)


def test_alerta_de_mais_de_30_dias_nao_inventa_inicio():
    s = serie([300.0] * (288 * 31))
    assert qualidade.avaliar_parametro(s, "Turb", "2", fim(s)).desde is None


def test_unidade_fica_com_o_pior_nivel():
    df = tabela(pH=[7.0] * 24, OD=[4.5] * 24, Turb=[20.0] * 24)
    instante = df["TIMESTAMP"].iloc[-1]
    assert qualidade.avaliar_unidade(df, "2", instante).nivel == qualidade.ATENCAO
    situacao = qualidade.avaliar_unidade(df.assign(Turb=300.0), "2", instante)
    assert situacao.nivel == qualidade.ALERTA and [a.chave for a in situacao.alertas] == ["Turb"]


def test_unidade_sem_dados():
    situacao = qualidade.avaliar_unidade(tabela(pH=[7.0]).iloc[:0], "2", INICIO)
    assert situacao.nivel == qualidade.SEM_LEITURA and not situacao.alertas and situacao.ultima_sonda is None


def test_classe_especial_usa_a_classe_2_na_comparacao():
    assert limites.classe_de_comparacao("E") == "2"
    s = serie([4.5] * 24)
    assert qualidade.avaliar_parametro(s, "OD", "E", fim(s)).nivel == qualidade.ATENCAO


# =============================================================================
# CONFORMIDADE E EXCEDÊNCIAS
# =============================================================================

def test_conformidade_soma_cem_e_separa_os_niveis():
    df = tabela(OD=[6.0] * 50 + [4.5] * 30 + [3.0] * 20)
    inicio, final = INICIO - qualidade.INTERVALO, df["TIMESTAMP"].iloc[-1]
    c = qualidade.conformidade(df, "OD", "2", inicio, final)
    assert (c.leituras, c.dentro, c.entre_classes, c.abaixo) == (100, 50.0, 30.0, 20.0)


def test_conformidade_exige_um_quarto_da_janela():
    df = tabela(Turb=[20.0] * 100)
    final = df["TIMESTAMP"].iloc[-1]
    assert qualidade.conformidade(df, "Turb", "2", final - 399 * qualidade.INTERVALO, final) is not None
    assert qualidade.conformidade(df, "Turb", "2", final - 401 * qualidade.INTERVALO, final) is None


def test_excedencias():
    df = tabela(pH=[7.0, 5.0, 9.5], OD=[6.0, 4.5, 3.0], Turb=[20.0, 100.0, 130.0])
    exc = qualidade.excedencias(df, "2")
    lidas = {(r.chave, r.valor, r.sentido, r.limite, bool(r.abaixo_da_minima)) for r in exc.itertuples()}
    assert lidas == {
        ("pH", 5.0, "mínimo", 6.0, True), ("pH", 9.5, "máximo", 9.0, True),
        ("OD", 4.5, "mínimo", 5.0, False), ("OD", 3.0, "mínimo", 5.0, True),
        ("Turb", 130.0, "máximo", 100.0, True),
    }
    assert exc["TIMESTAMP"].is_monotonic_decreasing


# =============================================================================
# CLASSE DO RIO E TEXTO DO ALERTA
# =============================================================================

def test_rio_do_mapa_passa_pelas_unidades_classe_2():
    assert {e.classe for e in ESTACOES} == {limites.CLASSE_PADRAO} == {"2"}
    rio = loader.carregar_rio()["features"][0]["geometry"]
    linhas = rio["coordinates"] if rio["type"] == "MultiLineString" else [rio["coordinates"]]
    vertices = np.array([v for linha in linhas for v in linha])
    for _, p in loader.pontos_com_estacoes().iterrows():
        km = np.hypot((vertices[:, 0] - p["lon"]) * 102.9, (vertices[:, 1] - p["lat"]) * 110.7)
        assert km.min() < 0.6, p["codigo"]


def test_limites_da_resolucao():
    assert limites.CLASSES["1"].limites == {"pH": (6.0, 9.0), "OD": (6.0, None), "Turb": (None, 40.0)}
    assert limites.CLASSES["2"].limites == {"pH": (6.0, 9.0), "OD": (5.0, None), "Turb": (None, 100.0)}
    assert limites.CLASSES["3"].limites == {"pH": (6.0, 9.0), "OD": (4.0, None), "Turb": (None, 100.0)}
    assert limites.CLASSES["E"].limites is None


def test_texto_do_alerta():
    s = serie([20.0] * 24 + [180.0] * 12)
    texto = visual.texto_do_alerta(ESTACOES_POR_CODIGO["P1"], qualidade.avaliar_parametro(s, "Turb", "2", fim(s)))
    assert texto.startswith("**UMR Volta Redonda. Turbidez acima do limite da Classe 3.** Mediana de 180,0 NTU")
    assert "na hora encerrada às 02:55, para o limite de 100 NTU. Episódio iniciado em 01/08 às " in texto
    s = serie([3.0] * 24)
    texto = visual.texto_do_alerta(ESTACOES_POR_CODIGO["P2"], qualidade.avaliar_parametro(s, "OD", "2", fim(s)))
    assert "Oxigênio dissolvido abaixo do limite da Classe 3" in texto and "para o limite de 4 mg/L" in texto


@pytest.mark.parametrize("chave,valor,texto", [
    ("OD", 3.96, "3,96"), ("OD", 4.97, "4,97"), ("OD", 4.0, "4,0"), ("OD", 3.5, "3,5"),
    ("Turb", 100.03, "100,03"), ("Turb", 172.83, "172,8"), ("Turb", 2371.4, "2.371"), ("Turb", 99.98, "100,0"),
    ("pH", 5.997, "5,997"), ("pH", 7.04, "7,04"),
])
def test_mediana_perto_do_limite_nao_contradiz_o_nivel(chave, valor, texto):
    s = serie([valor] * 24)
    assert visual.fmt_mediana(qualidade.avaliar_parametro(s, chave, "2", fim(s))) == texto


def test_formatos():
    assert visual.fmt_br(1234.5, 1) == "1.234,5"
    assert visual.fmt_leitura("Turb", 2371.4) == "2.371"
    assert visual.fmt_leitura("Turb", None) == "—"
    assert visual.fmt_pct(99.97) == "99,9%" and visual.fmt_pct(100) == "100%" and visual.fmt_pct(0.02) == "menos de 0,1%"
    assert limites.PARAMS_POR_CHAVE["ORP"].faixa_plausivel == "-1.000 a 1.000"


# =============================================================================
# GRÁFICO
# =============================================================================

def test_faixas_do_oxigenio_separam_atencao_de_alerta():
    def faixas(chave, menor, maior):
        return [f[2] for f in visual._faixas_fora_do_limite(chave, ESTACOES, menor, maior)]

    assert faixas("OD", 6.0, 8.0) == []
    assert faixas("OD", 4.5, 8.0) == [qualidade.ATENCAO]
    assert faixas("OD", 3.0, 8.0) == [qualidade.ATENCAO, qualidade.ALERTA]
    assert faixas("Turb", 10.0, 130.0) == [qualidade.ALERTA]
    assert faixas("pH", 5.5, 9.5) == [qualidade.ALERTA, qualidade.ALERTA]


def test_leitura_sem_vizinha_ganha_marcador():
    nan = np.nan
    assert visual._sem_vizinha(np.array([1.0, nan, 2.0, 3.0, nan, 4.0])).tolist() == [True, False, False, False, False, True]
    df = tabela(Turb=[20.0]).assign(codigo="P1")
    figura = visual.grafico_temporal(df, "Turb", [ESTACOES_POR_CODIGO["P1"]])
    assert [t.mode for t in figura.data] == ["lines", "markers"]


def test_precipitacao_comeca_em_zero():
    p1 = ESTACOES_POR_CODIGO["P1"]
    df = tabela(pH=[7.0] * 24).assign(codigo="P1")
    for total, topo in ((0.0, 1.0), (4.0, 4.0)):
        figura = visual.grafico_temporal(df.assign(ChuvaTotal=[total] + [0.0] * 23), "ChuvaTotal", [p1])
        base, alto = figura.layout.yaxis.range
        assert -0.05 * topo < base < 0 and topo < alto < 1.1 * topo
        assert figura.data[0].name == f"UMR Volta Redonda ({visual.fmt_br(total, 1)} mm registrados)"
