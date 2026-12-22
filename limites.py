"""
Parâmetros monitorados pelas sondas e classes de água doce da Resolução CONAMA 357/2005.

Limites conferidos no texto da resolução: art. 14 (Classe 1), art. 15 (Classe 2) e art. 16
(Classe 3). A Classe Especial não tem limite numérico (art. 13: manter as condições naturais).
Usos para abastecimento: art. 4º. Parâmetros sem limite na resolução (temperatura,
condutividade e potencial redox) são informativos.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


# =============================================================================
# PARÂMETROS
# =============================================================================

@dataclass(frozen=True)
class Parametro:
    chave: str  # nome da coluna no .dat
    rotulo: str  # nome para exibição
    unidade: str
    descricao: str
    abreviado: str = ""  # para tabela estreita; vazio = usa o rótulo
    # Faixa de plausibilidade física: valor fora dela não é medida válida e vira NaN.
    plausivel_min: float | None = None
    plausivel_max: float | None = None
    # Se True, o valor 0 literal é tratado como sem leitura (sonda desligada).
    zero_invalido: bool = False

    @property
    def rotulo_unidade(self) -> str:
        return f"{self.rotulo} ({self.unidade})" if self.unidade else self.rotulo

    @property
    def abreviado_unidade(self) -> str:
        nome = self.abreviado or self.rotulo
        return f"{nome} ({self.unidade})" if self.unidade else nome

    @property
    def faixa_plausivel(self) -> str:
        """Faixa aceita no controle de plausibilidade, por extenso; vazio se o parâmetro não tem faixa."""
        if self.plausivel_max is None:
            return ""
        maximo = f"{self.plausivel_max:,.0f}".replace(",", ".")
        return f"{self.plausivel_min:,.0f} a {maximo}".replace(",", ".")


PARAMETROS = [
    Parametro(
        chave="pH",
        rotulo="pH",
        unidade="",
        descricao="Potencial hidrogeniônico.",
        plausivel_min=4.0,
        plausivel_max=11.0,
        zero_invalido=True,
    ),
    Parametro(
        chave="OD",
        rotulo="Oxigênio dissolvido",
        abreviado="OD",
        unidade="mg/L",
        descricao="Quantidade de oxigênio dissolvida na água.",
        plausivel_min=0.0,
        plausivel_max=14.0,  # saturação em água doce fica em torno de 7 a 12 mg/L
        zero_invalido=True,
    ),
    Parametro(
        chave="Turb",
        rotulo="Turbidez",
        unidade="NTU",
        descricao="Turbidez em NTU, a mesma escala da UNT usada na resolução.",
        plausivel_min=0.0,
        plausivel_max=4000.0,  # fim de escala típico das sondas
    ),
    Parametro(
        chave="Temp",
        rotulo="Temperatura da água",
        unidade="°C",
        descricao="Informativa: sem limite numérico por classe na resolução.",
        plausivel_min=0.0,
        plausivel_max=50.0,
        zero_invalido=True,
    ),
    Parametro(
        chave="Cond",
        rotulo="Condutividade elétrica",
        unidade="µS/cm",
        descricao="Informativa: indica a quantidade de sais dissolvidos.",
        plausivel_min=0.0,
        plausivel_max=2000.0,
        zero_invalido=True,
    ),
    Parametro(
        chave="ORP",
        rotulo="Potencial redox",
        unidade="mV",
        descricao="Informativo: indica as condições de oxidação e redução da água (ORP).",
        plausivel_min=-1000.0,
        plausivel_max=1000.0,
    ),
    Parametro(
        chave="Prof",
        rotulo="Profundidade da sonda",
        unidade="m",
        descricao="Profundidade de imersão medida pela sonda.",
    ),
    Parametro(
        chave="ChuvaTotal",
        rotulo="Precipitação",
        unidade="mm",
        descricao="Precipitação total em cada intervalo de 5 minutos.",
    ),
    Parametro(
        chave="TempExt",
        rotulo="Temperatura do ar",
        unidade="°C",
        descricao="Temperatura do ar no sensor externo.",
        plausivel_min=-10.0,
        plausivel_max=50.0,
    ),
    Parametro(
        chave="UmidadeRelativa",
        rotulo="Umidade relativa do ar",
        unidade="%",
        descricao="Umidade relativa do ar, no mesmo sensor da temperatura do ar.",
        plausivel_min=0.0,
        plausivel_max=100.0,
    ),
    Parametro(
        chave="Alimentacao",
        rotulo="Alimentação do datalogger",
        unidade="V",
        descricao="Tensão de alimentação do datalogger.",
    ),
]

PARAMS_POR_CHAVE = {p.chave: p for p in PARAMETROS}

# Parâmetros medidos pela sonda na água
PARAMS_QUALIDADE = ["pH", "OD", "Turb", "Temp", "Cond", "ORP"]

# Parâmetros com limite por classe na CONAMA 357/2005
PARAMS_COM_LIMITE = ["pH", "OD", "Turb"]

# Parâmetros meteorológicos e operacionais
PARAMS_AUX = ["ChuvaTotal", "TempExt", "UmidadeRelativa", "Prof", "Alimentacao"]


# =============================================================================
# CLASSES DE ÁGUA DOCE (CONAMA 357/2005)
# =============================================================================

@dataclass(frozen=True)
class Classe:
    codigo: str
    rotulo: str
    cor: str  # mesmas cores de classe do Observatório de Outorga do comitê
    abastecimento: str  # tratamento para consumo humano previsto no art. 4º
    limites: dict[str, tuple[float | None, float | None]] | None  # chave -> (mínimo, máximo)


CLASSES = {
    "E": Classe("E", "Classe Especial", "#61399F", "com desinfecção", None),
    "1": Classe("1", "Classe 1", "#4AA3E8", "após tratamento simplificado",
                {"pH": (6.0, 9.0), "OD": (6.0, None), "Turb": (None, 40.0)}),
    "2": Classe("2", "Classe 2", "#138369", "após tratamento convencional",
                {"pH": (6.0, 9.0), "OD": (5.0, None), "Turb": (None, 100.0)}),
    "3": Classe("3", "Classe 3", "#D9A700", "após tratamento convencional ou avançado",
                {"pH": (6.0, 9.0), "OD": (4.0, None), "Turb": (None, 100.0)}),
}

# Condição padrão enquanto não há enquadramento aprovado (art. 42)
CLASSE_PADRAO = "2"

# Classe menos exigente que ainda admite abastecimento humano (art. 4º): base do alerta
CLASSE_MINIMA_ABASTECIMENTO = "3"


def classe_de_comparacao(classe: str) -> str:
    """Classe cujos limites numéricos servem à comparação: a do trecho ou, sem limite numérico, a padrão."""
    return classe if CLASSES[classe].limites else CLASSE_PADRAO


def limites_da_classe(chave: str, classe: str) -> tuple[float | None, float | None]:
    """(mínimo, máximo) do parâmetro na classe; (None, None) se a resolução não fixa limite."""
    return (CLASSES[classe].limites or {}).get(chave, (None, None))


def fora_da_classe(valores: pd.Series, chave: str, classe: str) -> pd.Series:
    """Máscara das leituras fora do limite da classe (NaN nunca conta como fora)."""
    minimo, maximo = limites_da_classe(chave, classe)
    fora = pd.Series(False, index=valores.index)
    if minimo is not None:
        fora |= valores < minimo
    if maximo is not None:
        fora |= valores > maximo
    return fora


# =============================================================================
# CONTROLE DE PLAUSIBILIDADE
# =============================================================================

def mascarar_implausiveis(df: pd.DataFrame) -> pd.DataFrame:
    """Substitui valores fisicamente implausíveis por NaN, coluna a coluna."""
    df = df.copy()
    for p in PARAMETROS:
        if p.chave not in df.columns:
            continue
        col = df[p.chave]
        invalido = col.isna()
        if p.zero_invalido:
            invalido |= col == 0
        if p.plausivel_min is not None:
            invalido |= col < p.plausivel_min
        if p.plausivel_max is not None:
            invalido |= col > p.plausivel_max
        df.loc[invalido, p.chave] = np.nan
        if p.chave == "TempExt" and "UmidadeRelativa" in df.columns:
            # Os dois vêm do mesmo sensor: sem temperatura válida, a umidade também não vale.
            df.loc[invalido, "UmidadeRelativa"] = np.nan
    return df
