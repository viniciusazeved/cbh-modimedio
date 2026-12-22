"""
Filtro de picos isolados, nível de conformidade com a classe do trecho e alerta.

Só pandas, sem Streamlit: as regras podem ser testadas fora do painel (tests/test_qualidade.py).

Filtro. Sai a leitura que salta em relação às vizinhas e volta ao patamar em até 10 minutos.
Uma subida que persiste, como a de chuva, tem três ou mais leituras seguidas e fica. No fim da
série, o salto espera a terceira leitura para ser confirmado. O salto é medido contra a
oscilação do momento: em período agitado, um pico curto pode ficar. Também sai a leitura feita
com a sonda fora da água.

Nível, por parâmetro com limite na CONAMA 357/2005. O critério é um só, a mediana de uma hora
de leituras, a que termina na última recebida, para que um valor isolado não mude o status nem
acione o alerta. É critério operacional do painel, e não da resolução:
    dentro       dentro da classe do trecho
    atencao      fora da classe do trecho e ainda na Classe 3
    alerta       abaixo da Classe 3, a menos exigente que ainda admite abastecimento humano
                 (art. 4º)
    sem_leitura  nenhuma leitura nas últimas duas horas; depois de uma pausa, o nível volta com
                 três leituras
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from limites import (
    CLASSE_MINIMA_ABASTECIMENTO,
    PARAMS_COM_LIMITE,
    PARAMS_QUALIDADE,
    classe_de_comparacao,
    fora_da_classe,
    limites_da_classe,
)

INTERVALO = pd.Timedelta(minutes=5)

# Filtro (calibrado com a série de Volta Redonda de abril a agosto de 2026)
JANELA_FILTRO = pd.Timedelta(minutes=65)  # a leitura e as vizinhas até 30 min antes e depois
MINIMO_NA_JANELA = 5
DURACAO_MAXIMA_DO_PICO = pd.Timedelta(minutes=10)  # da primeira leitura do salto à volta ao patamar
DESVIOS_ROBUSTOS = 6.0
SALTO_MINIMO = {"pH": 0.5, "OD": 1.0, "Turb": 25.0, "Temp": 1.0, "Cond": 10.0, "ORP": 50.0}
CONDUTIVIDADE_FORA_DAGUA = 10.0  # µS/cm; a água do rio fica em torno de 75 a 120
PROFUNDIDADE_FORA_DAGUA = 0.10  # m

# Nível e alerta
LEITURA_RECENTE = pd.Timedelta(hours=2)
JANELA_DO_NIVEL = pd.Timedelta(hours=1)
MINIMO_NA_HORA = 3  # leituras; depois de uma pausa, a primeira sozinha não define o nível
INTERRUPCAO_TOLERADA = pd.Timedelta(hours=1)  # volta ao limite, ou pausa, de até 1 h não encerra o episódio
HISTORICO_DO_ALERTA = pd.Timedelta(days=30)

# Percentual de conformidade: só com leitura em pelo menos um quarto da janela
COBERTURA_MINIMA = 0.25

DENTRO = "dentro"
ATENCAO = "atencao"
ALERTA = "alerta"
SEM_LEITURA = "sem_leitura"
GRAVIDADE = {SEM_LEITURA: -1, DENTRO: 0, ATENCAO: 1, ALERTA: 2}


# =============================================================================
# FILTRO
# =============================================================================

def picos_isolados(serie: pd.Series, chave: str) -> np.ndarray:
    """Máscara das leituras que saltam e voltam ao patamar em até DURACAO_MAXIMA_DO_PICO.

    `serie` é indexada pelo horário, em ordem crescente. O salto é medido até a mediana das
    leituras vizinhas e precisa passar do mínimo do parâmetro e de seis desvios robustos, para
    não cortar a oscilação natural de um evento de turbidez alta. A duração é a do relógio: se
    faltam leituras no meio e não dá para saber quando o valor voltou, ele fica.
    """
    marcadas = np.zeros(len(serie), dtype=bool)
    com_valor = serie.notna().to_numpy()
    valida = serie[com_valor]
    if len(valida) < MINIMO_NA_JANELA:
        return marcadas

    def mediana_movel(s: pd.Series) -> pd.Series:
        return s.rolling(JANELA_FILTRO, center=True, min_periods=MINIMO_NA_JANELA).median()

    distancia = (valida - mediana_movel(valida)).abs()
    dispersao = 1.4826 * mediana_movel(distancia)
    salto = (distancia > np.maximum(SALTO_MINIMO[chave], DESVIOS_ROBUSTOS * dispersao)).to_numpy()

    horario = valida.index.to_numpy()
    seguinte = np.append(horario[1:], horario[-1] + INTERVALO.to_timedelta64())
    primeiras = np.flatnonzero(salto & ~np.append(False, salto[:-1]))
    ultimas = np.flatnonzero(salto & ~np.append(salto[1:], False))
    pico = np.zeros(len(valida), dtype=bool)
    for primeira, ultima in zip(primeiras, ultimas, strict=True):
        if seguinte[ultima] - horario[primeira] <= DURACAO_MAXIMA_DO_PICO.to_timedelta64():
            pico[primeira:ultima + 1] = True
    marcadas[com_valor] = pico
    return marcadas


def sonda_fora_dagua(bruto: pd.DataFrame) -> np.ndarray:
    """Máscara das linhas com condutividade perto de zero e sonda na superfície (dado sem tratamento)."""
    if "Cond" not in bruto.columns:
        return np.zeros(len(bruto), dtype=bool)
    fora = bruto["Cond"] < CONDUTIVIDADE_FORA_DAGUA
    if "Prof" in bruto.columns:
        fora &= ~(bruto["Prof"] >= PROFUNDIDADE_FORA_DAGUA)
    return fora.to_numpy()


def filtrar(df: pd.DataFrame, fora_dagua: np.ndarray | None = None) -> pd.DataFrame:
    """Devolve a série de uma unidade sem os picos isolados e sem as leituras fora da água.

    `df` tem TIMESTAMP em ordem crescente e já passou pelo controle de plausibilidade.
    """
    filtrado = df.copy()
    chaves = [c for c in PARAMS_QUALIDADE if c in filtrado.columns]
    if fora_dagua is not None:
        filtrado.loc[np.asarray(fora_dagua), chaves] = np.nan
    horario = pd.DatetimeIndex(filtrado["TIMESTAMP"])
    for chave in chaves:
        serie = pd.Series(filtrado[chave].to_numpy(), index=horario)
        filtrado.loc[picos_isolados(serie, chave), chave] = np.nan
    return filtrado


# =============================================================================
# NÍVEL E ALERTA
# =============================================================================

@dataclass(frozen=True)
class Avaliacao:
    """Nível de um parâmetro no instante da consulta."""

    chave: str
    nivel: str
    valor: float | None = None  # última leitura, só quando recente
    quando: pd.Timestamp | None = None  # horário da última leitura válida
    mediana: float | None = None  # mediana da hora que termina em `quando`; define o nível
    desde: pd.Timestamp | None = None  # início do episódio de alerta; None se vier de antes do histórico


@dataclass(frozen=True)
class Situacao:
    """Nível da unidade: o mais grave entre os parâmetros com leitura recente."""

    nivel: str
    avaliacoes: dict[str, Avaliacao]
    ultima_sonda: pd.Timestamp | None
    ultima_telemetria: pd.Timestamp | None

    @property
    def alertas(self) -> list[Avaliacao]:
        return [a for a in self.avaliacoes.values() if a.nivel == ALERTA]


def _inicio_do_episodio(horarios: pd.DatetimeIndex, inicio_do_historico: pd.Timestamp) -> pd.Timestamp | None:
    """Primeiro horário do episódio em curso, ou None se ele vem de antes do histórico.

    `horarios` são os das medianas abaixo da Classe 3. Num evento longo a mediana oscila em torno do
    limite: a interrupção de até INTERRUPCAO_TOLERADA não abre episódio novo.
    """
    interrupcoes = np.flatnonzero(np.diff(horarios.to_numpy()) > INTERRUPCAO_TOLERADA.to_timedelta64())
    if len(interrupcoes):
        return horarios[interrupcoes[-1] + 1]
    comecou_antes = horarios[0] - inicio_do_historico <= INTERRUPCAO_TOLERADA
    return None if comecou_antes else horarios[0]


def avaliar_parametro(serie: pd.Series, chave: str, classe: str, instante: pd.Timestamp) -> Avaliacao:
    """Avalia um parâmetro; `serie` é a filtrada, indexada pelo horário em ordem crescente."""
    valida = serie.dropna()
    if valida.empty:
        return Avaliacao(chave, SEM_LEITURA)
    quando = valida.index[-1]
    if instante - quando > LEITURA_RECENTE:
        return Avaliacao(chave, SEM_LEITURA, quando=quando)

    inicio_do_historico = quando - HISTORICO_DO_ALERTA
    historico = valida[valida.index > inicio_do_historico]
    mediana = historico.rolling(JANELA_DO_NIVEL, min_periods=MINIMO_NA_HORA).median()
    valor, atual = float(valida.iloc[-1]), float(mediana.iloc[-1])
    if np.isnan(atual):
        return Avaliacao(chave, SEM_LEITURA, valor, quando)

    critica = fora_da_classe(mediana, chave, CLASSE_MINIMA_ABASTECIMENTO)
    if critica.iloc[-1]:
        inicio = _inicio_do_episodio(mediana.index[critica.to_numpy()], inicio_do_historico)
        return Avaliacao(chave, ALERTA, valor, quando, atual, inicio)
    fora = fora_da_classe(mediana.iloc[-1:], chave, classe_de_comparacao(classe)).iloc[-1]
    return Avaliacao(chave, ATENCAO if fora else DENTRO, valor, quando, atual)


def avaliar_unidade(df: pd.DataFrame, classe: str, instante: pd.Timestamp) -> Situacao:
    """Avalia a unidade com os dados filtrados dela (uma linha por horário)."""
    if df.empty:
        return Situacao(SEM_LEITURA, {c: Avaliacao(c, SEM_LEITURA) for c in PARAMS_COM_LIMITE}, None, None)
    horario = pd.DatetimeIndex(df["TIMESTAMP"])
    avaliacoes = {
        c: avaliar_parametro(pd.Series(df[c].to_numpy(), index=horario), c, classe, instante)
        for c in PARAMS_COM_LIMITE
    }
    nivel = max((a.nivel for a in avaliacoes.values()), key=GRAVIDADE.__getitem__)
    com_sonda = df[PARAMS_QUALIDADE].notna().any(axis=1).to_numpy()
    ultima_sonda = horario[com_sonda][-1] if com_sonda.any() else None
    return Situacao(nivel, avaliacoes, ultima_sonda, horario[-1])


# =============================================================================
# CONFORMIDADE NO PERÍODO
# =============================================================================

@dataclass(frozen=True)
class Conformidade:
    """Distribuição das leituras de um parâmetro pelos níveis, em % do total."""

    chave: str
    leituras: int
    dentro: float
    entre_classes: float  # fora da classe do trecho e ainda na Classe 3
    abaixo: float  # abaixo da Classe 3


def conformidade(
    df: pd.DataFrame, chave: str, classe: str, inicio: pd.Timestamp, fim: pd.Timestamp
) -> Conformidade | None:
    """Conformidade em (inicio, fim]; None se as leituras cobrem menos de COBERTURA_MINIMA da janela."""
    if df.empty:
        return None
    janela = df[(df["TIMESTAMP"] > inicio) & (df["TIMESTAMP"] <= fim)]
    valores = janela[chave].dropna()
    esperadas = max((fim - inicio) / INTERVALO, 1)
    if valores.empty or len(valores) / esperadas < COBERTURA_MINIMA:
        return None
    fora = fora_da_classe(valores, chave, classe_de_comparacao(classe))
    abaixo = fora & fora_da_classe(valores, chave, CLASSE_MINIMA_ABASTECIMENTO)
    total = len(valores)
    return Conformidade(
        chave=chave,
        leituras=total,
        dentro=100 * float((~fora).sum()) / total,
        entre_classes=100 * float((fora & ~abaixo).sum()) / total,
        abaixo=100 * float(abaixo.sum()) / total,
    )


def excedencias(df: pd.DataFrame, classe: str, chaves: Iterable[str] = PARAMS_COM_LIMITE) -> pd.DataFrame:
    """Leituras fora da classe de comparação, da mais recente para a mais antiga."""
    comparacao = classe_de_comparacao(classe)
    partes = []
    for chave in chaves:
        valores = df[chave]
        fora = fora_da_classe(valores, chave, comparacao)
        if not fora.any():
            continue
        minimo, maximo = limites_da_classe(chave, comparacao)
        abaixo_do_minimo = (valores[fora] < minimo) if minimo is not None else pd.Series(False, index=valores[fora].index)
        partes.append(pd.DataFrame({
            "TIMESTAMP": df.loc[fora, "TIMESTAMP"],
            "chave": chave,
            "valor": valores[fora],
            "sentido": np.where(abaixo_do_minimo, "mínimo", "máximo"),
            "limite": np.where(abaixo_do_minimo, minimo if minimo is not None else np.nan,
                               maximo if maximo is not None else np.nan),
            "abaixo_da_minima": fora_da_classe(valores[fora], chave, CLASSE_MINIMA_ABASTECIMENTO),
        }))
    if not partes:
        return pd.DataFrame(columns=["TIMESTAMP", "chave", "valor", "sentido", "limite", "abaixo_da_minima"])
    return pd.concat(partes).sort_values("TIMESTAMP", ascending=False, kind="stable").reset_index(drop=True)
