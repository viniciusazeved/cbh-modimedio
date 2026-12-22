"""
Aparência do painel: cores, selos, cartões, gráficos e mapa.

Duas escalas de cor, que não se misturam:
  - classe do rio: linha e anel no mapa e selo cheio (verde na Classe 2);
  - nível da leitura e status do monitoramento: círculo com símbolo (azul, âmbar, vermelho, cinza).
O símbolo repete a informação da cor, para quem não distingue as cores e para impressão.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

import folium
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from limites import (
    CLASSE_MINIMA_ABASTECIMENTO,
    CLASSE_PADRAO,
    CLASSES,
    PARAMS_COM_LIMITE,
    PARAMS_POR_CHAVE,
    PARAMS_QUALIDADE,
    classe_de_comparacao,
    limites_da_classe,
)
from qualidade import ALERTA, ATENCAO, DENTRO, LEITURA_RECENTE, SEM_LEITURA, Avaliacao, Conformidade, Situacao
from stations import Estacao

COR_BACIA = "#5B6470"
COR_REFERENCIA = "#5B6470"
LACUNA_NO_GRAFICO = pd.Timedelta(hours=1)
CASAS = {"pH": 2, "OD": 1, "Turb": 1, "Temp": 1, "Cond": 1, "ORP": 0}


@dataclass(frozen=True)
class Nivel:
    rotulo: str
    cor: str
    simbolo: str
    tinta: str = "#fff"  # cor do símbolo sobre o círculo


NIVEIS = {
    DENTRO: Nivel("Dentro da {classe}", "#1565C0", "✓"),
    ATENCAO: Nivel("Fora da {classe}", "#E08A00", "!", "#1F2430"),
    ALERTA: Nivel("Alerta: abaixo da Classe 3", "#C62828", "✕"),
    SEM_LEITURA: Nivel("Sem leitura recente", "#6B7480", "−"),
}

CSS = """
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 1rem;}
.block-container h1 {font-size: 2.1rem;}
[data-testid="stMetricValue"] {font-size: 1.6rem;}
div[data-testid="stCaptionContainer"] {color: inherit; opacity: 0.82;}
.selo {display: inline-block; border-radius: 6px; padding: 3px 10px; margin: 0 6px 6px 0;
       font-size: 0.86rem; font-weight: 600; line-height: 1.4;}
.selo-classe {color: #fff;}
.selo-nivel {border: 1px solid rgba(110, 120, 130, 0.35);}
.bola {display: inline-block; width: 1.35em; height: 1.35em; border-radius: 50%; text-align: center;
       font-size: 0.8em; font-weight: 700; line-height: 1.35em; margin-right: 6px;}
.discreto {opacity: 0.82; font-size: 0.84rem;}
.so-leitor {position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap;}
.umr-nome {font-size: 1.5rem; font-weight: 700; line-height: 1.25; margin-bottom: 10px;}
/* Cartões: as linhas da grade são comuns, para as tabelas ficarem na mesma altura. */
.umrs {display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); column-gap: 16px;}
.umr {display: grid; grid-row: span 2; grid-template-rows: subgrid; row-gap: 8px; margin-bottom: 12px;
      border: 1px solid rgba(110, 120, 130, 0.35); border-radius: 8px; padding: 14px 16px 8px;}
.umr table {width: 100%; table-layout: fixed; border-collapse: collapse; font-variant-numeric: tabular-nums;
            align-self: start;}
.umr th {font-size: 0.78rem; font-weight: 500; text-align: right; vertical-align: bottom; line-height: 1.3;
         padding: 4px 0 4px 8px; border-bottom: 1px solid rgba(110, 120, 130, 0.35);}
.umr td {text-align: right; padding: 7px 0 7px 6px; border-bottom: 1px solid rgba(110, 120, 130, 0.18);
         font-size: 0.92rem; height: 46px; box-sizing: border-box;}
.umr tr:last-child td {border-bottom: 0;}
.umr th:first-child, .umr td:first-child {text-align: left; padding-left: 0; width: 37%;}
.umr td .valor {font-weight: 600; white-space: nowrap;}
.leituras {display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px 18px;}
.leituras .numero {font-size: 1.6rem; line-height: 1.5; font-variant-numeric: proportional-nums;}
.leituras .numero small {font-size: 0.9rem; opacity: 0.82; margin-left: 4px;}
.barra {display: flex; gap: 2px; height: 6px; margin-top: 4px;}
.barra i {display: block; height: 100%; min-width: 2px; border-radius: 3px;}
.legenda {font-size: 0.9rem; line-height: 1.45;}
.legenda .titulo {font-weight: 600; margin: 10px 0 4px;}
.legenda .item {display: flex; align-items: flex-start; margin: 5px 0;}
.legenda .amostra {flex: 0 0 34px; margin-right: 8px; text-align: center;}
.legenda .linha {display: inline-block; width: 30px; vertical-align: middle;}
.legenda .contorno {border-top: 2px dashed;}
.legenda .anel {display: inline-block; width: 22px; height: 22px; border-radius: 50%; border: 5px solid;
                box-sizing: border-box; vertical-align: middle;}
.conf {display: grid; grid-template-columns: minmax(120px, 190px) minmax(120px, 1fr) minmax(200px, 2fr);
       gap: 6px 14px; align-items: center; font-size: 0.92rem;}
.conf .barra {height: 10px; margin: 0;}
@media (max-width: 640px) {
  .block-container h1 {font-size: 1.6rem; line-height: 1.2;}
  .conf {grid-template-columns: 1fr;}
  .conf .barra {margin-bottom: 2px;}
}
</style>
"""


# =============================================================================
# TEXTO
# =============================================================================

def fmt_br(valor: float | None, decimais: int = 2) -> str:
    """Número com vírgula decimal e ponto de milhar."""
    if valor is None or pd.isna(valor):
        return "—"
    return f"{valor:,.{decimais}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_limite(valor: float) -> str:
    return f"{valor:g}".replace(".", ",")


def fmt_pct(valor: float) -> str:
    """Percentual com uma casa, sem arredondar para 0% nem para 100% o que não chega lá."""
    if valor >= 100:
        return "100%"
    if 0 < valor < 0.1:
        return "menos de 0,1%"
    return f"{fmt_br(min(valor, 99.9), 1)}%"


def fmt_leitura(chave: str, valor: float | None) -> str:
    """Valor com as casas do parâmetro; a partir de mil, sem casa decimal."""
    casas = 0 if valor is not None and abs(valor) >= 1000 else CASAS.get(chave, 1)
    return fmt_br(valor, casas)


def fmt_horario(horario: pd.Timestamp, instante: pd.Timestamp) -> str:
    """Horário com o tempo decorrido quando a leitura é do dia; só a data e a hora quando é mais antiga."""
    minutos = (instante - horario).total_seconds() / 60
    if minutos >= 24 * 60:
        return horario.strftime("%d/%m/%Y %H:%M")
    decorrido = "agora" if minutos < 1 else f"há {int(minutos)} min" if minutos < 60 else f"há {int(minutos // 60)} h"
    return f"{horario.strftime('%d/%m %H:%M')} ({decorrido})"


def fmt_mediana(a: Avaliacao) -> str:
    """Mediana que define o nível; ganha casas quando o arredondamento a deixaria igual ao limite que ela não atende."""
    casas = CASAS[a.chave]
    if a.nivel in (ATENCAO, ALERTA):
        numericos = {v for classe in CLASSES for v in limites_da_classe(a.chave, classe) if v is not None}
        while round(a.mediana, casas) in numericos and a.mediana not in numericos and casas < 4:
            casas += 1
    return fmt_leitura(a.chave, a.mediana) if casas == CASAS[a.chave] else fmt_br(a.mediana, casas)


def rotulo_nivel(nivel: str, est: Estacao) -> str:
    return NIVEIS[nivel].rotulo.format(classe=CLASSES[classe_de_comparacao(est.classe)].rotulo)


# =============================================================================
# SELOS, CARTÕES E LEGENDA (HTML)
# =============================================================================

def bola(nivel: str) -> str:
    n = NIVEIS[nivel]
    return f'<span class="bola" style="background:{n.cor};color:{n.tinta}" aria-hidden="true">{n.simbolo}</span>'


def selo_classe(est: Estacao) -> str:
    classe = CLASSES[est.classe]
    return f'<span class="selo selo-classe" style="background:{classe.cor}">{classe.rotulo}</span>'


def selo_nivel(nivel: str, est: Estacao) -> str:
    return f'<span class="selo selo-nivel">{bola(nivel)}{escape(rotulo_nivel(nivel, est))}</span>'


def _barra(c: Conformidade) -> str:
    partes = ((c.dentro, DENTRO), (c.entre_classes, ATENCAO), (c.abaixo, ALERTA))
    blocos = "".join(f'<i style="flex:{p:.4f} 0 0;background:{NIVEIS[n].cor}"></i>' for p, n in partes if p > 0)
    return f'<div class="barra" aria-hidden="true">{blocos}</div>'


def horario_da_sonda(situacao: Situacao, instante: pd.Timestamp | None = None) -> str:
    """Horário da última leitura; com `instante`, também o tempo decorrido."""
    if situacao.ultima_sonda is None:
        return "Leituras da sonda aparecem aqui assim que chegam."
    horario = situacao.ultima_sonda
    return f"Última leitura da sonda: {fmt_horario(horario, instante) if instante else horario.strftime('%d/%m/%Y %H:%M')}"


def _mediana_com_nivel(a: Avaliacao, est: Estacao, prefixo: str = "") -> str:
    """Símbolo do nível e mediana; o nível também vai por extenso para o leitor de tela."""
    rotulo = escape(rotulo_nivel(a.nivel, est))
    return f'<span title="{rotulo}">{bola(a.nivel)}<span class="so-leitor">{rotulo}: </span>{prefixo}{fmt_mediana(a)}</span>'


def cartao_umr(
    est: Estacao, situacao: Situacao, semana: dict[str, Conformidade | None], instante: pd.Timestamp, periodo: str
) -> str:
    """Cartão da unidade: nome, classe do rio, nível atual e conformidade no `periodo` ("7 dias")."""
    comparacao = CLASSES[classe_de_comparacao(est.classe)].rotulo
    linhas = []
    for chave in PARAMS_COM_LIMITE:
        a = situacao.avaliacoes[chave]
        mediana = f'<span class="valor">{_mediana_com_nivel(a, est)}</span>' if a.mediana is not None else "—"
        c = semana.get(chave)
        percentual = f"{fmt_pct(c.dentro)}{_barra(c)}" if c else "—"
        linhas.append(
            f"<tr><td>{escape(PARAMS_POR_CHAVE[chave].abreviado_unidade)}</td><td>{fmt_leitura(chave, a.valor)}</td>"
            f"<td>{mediana}</td><td>{percentual}</td></tr>"
        )
    return (
        '<div class="umr"><div>'
        '<div class="discreto">Unidade de Monitoramento Remoto:</div>'
        f'<div class="umr-nome">{escape(est.municipio)}</div>'
        f"<div>{selo_classe(est)}{selo_nivel(situacao.nivel, est)}</div>"
        f'<div class="discreto">{horario_da_sonda(situacao, instante)}</div></div>'
        "<table><thead><tr><th>Parâmetro</th><th>Última<br>leitura</th><th>Mediana<br>de 1 h</th>"
        f"<th>{escape(periodo)} na<br>{comparacao}</th></tr></thead>"
        f"<tbody>{''.join(linhas)}</tbody></table></div>"
    )


def cartoes(cartoes_das_unidades: Sequence[str]) -> str:
    """Cartões lado a lado, com as tabelas na mesma altura."""
    return f'<div class="umrs">{"".join(cartoes_das_unidades)}</div>'


def legenda_mapa(estacoes: Sequence[Estacao]) -> str:
    """Explica as duas escalas de cor do mapa e resume cada classe em uso."""
    itens = ['<div class="titulo">Linha do rio e anel: classe</div>']
    for codigo in sorted({e.classe for e in estacoes}):
        classe = CLASSES[codigo]
        itens.append(_item(
            f'<span class="anel" style="border-color:{classe.cor}"></span>',
            f"<b>{classe.rotulo}:</b> pela resolução, águas para abastecimento humano {classe.abastecimento}.",
        ))
    itens.append(_item(f'<span class="linha contorno" style="border-color:{COR_BACIA}"></span>',
                       "Região Hidrográfica do Médio Paraíba do Sul."))
    itens.append('<div class="titulo">Círculo: status do monitoramento, pela mediana de 1 h</div>')
    comparacoes = {classe_de_comparacao(e.classe) for e in estacoes}
    classe_unica = CLASSES[comparacoes.pop()].rotulo if len(comparacoes) == 1 else "classe"
    textos = {
        DENTRO: f"<b>Dentro da {classe_unica}:</b> os parâmetros com leitura atendem aos limites.",
        ATENCAO: f"<b>Fora da {classe_unica}:</b> algum parâmetro não atende ao limite dela, mas ainda atende à Classe 3.",
        ALERTA: "<b>Alerta:</b> algum parâmetro abaixo da Classe 3, a menos exigente que ainda admite abastecimento "
                "humano após tratamento.",
        SEM_LEITURA: "<b>Sem leitura recente:</b> sem leituras suficientes nas últimas 2 horas.",
    }
    itens += [_item(bola(nivel), texto) for nivel, texto in textos.items()]
    return f'<div class="legenda">{"".join(itens)}</div>'


def leituras_atuais(est: Estacao, situacao: Situacao, df: pd.DataFrame, instante: pd.Timestamp) -> str:
    """Última leitura de cada parâmetro da sonda; nos que têm limite, o nível pela mediana de 1 h."""
    celulas = []
    for chave in PARAMS_QUALIDADE:
        p = PARAMS_POR_CHAVE[chave]
        validas = df[["TIMESTAMP", chave]].dropna()
        quando = validas["TIMESTAMP"].iloc[-1] if len(validas) else None
        avaliacao = situacao.avaliacoes.get(chave)
        if quando is None:
            numero, linha = "—", "sem leitura recente"
        elif instante - quando > LEITURA_RECENTE:
            numero, linha = "—", f"última em {quando.strftime('%d/%m/%Y')}"
        else:
            unidade = f"<small>{p.unidade}</small>" if p.unidade else ""
            numero = f"{fmt_leitura(chave, validas[chave].iloc[-1])}{unidade}"
            if avaliacao is None:
                linha = "informativo"
            elif avaliacao.mediana is None:
                linha = "status a partir de três leituras"
            else:
                linha = _mediana_com_nivel(avaliacao, est, "mediana de 1 h: ")
        celulas.append(
            f'<div><div class="discreto">{escape(p.rotulo)}</div><div class="numero">{numero}</div>'
            f'<div style="font-size:.86rem">{linha}</div></div>'
        )
    return f'<div class="leituras">{"".join(celulas)}</div>'


def _item(amostra: str, texto: str) -> str:
    return f'<div class="item"><span class="amostra">{amostra}</span><span>{texto}</span></div>'


def quadro_conformidade(est: Estacao, resultados: Sequence[Conformidade]) -> str:
    """Distribuição das leituras da janela pelos níveis, um parâmetro por linha."""
    comparacao = CLASSES[classe_de_comparacao(est.classe)].rotulo
    celulas = []
    for c in resultados:
        partes = [f"<b>{fmt_pct(c.dentro)}</b> dentro da {comparacao}"]
        if c.entre_classes > 0:
            partes.append(f"{fmt_pct(c.entre_classes)} fora dela e na Classe 3")
        if c.abaixo > 0:
            partes.append(f"{fmt_pct(c.abaixo)} abaixo da Classe 3")
        partes.append(f"{fmt_br(c.leituras, 0)} leituras")
        celulas.append(f"<div>{escape(PARAMS_POR_CHAVE[c.chave].rotulo)}</div>{_barra(c)}<div>{' · '.join(partes)}</div>")
    return f'<div class="conf">{"".join(celulas)}</div>'


def texto_do_alerta(est: Estacao, avaliacao: Avaliacao) -> str:
    """Mensagem do alerta, em Markdown: o que passou do limite primeiro, depois valor, limite e início."""
    p = PARAMS_POR_CHAVE[avaliacao.chave]
    minimo, maximo = limites_da_classe(avaliacao.chave, CLASSE_MINIMA_ABASTECIMENTO)
    acima = maximo is not None and avaliacao.mediana > maximo
    sentido, limite = ("acima", maximo) if acima else ("abaixo", minimo)
    unidade = f" {p.unidade}" if p.unidade else ""
    inicio = f"em {avaliacao.desde.strftime('%d/%m às %H:%M')}" if avaliacao.desde is not None else "há mais de 30 dias"
    return (
        f"**{est.nome}. {p.rotulo} {sentido} do limite da {CLASSES[CLASSE_MINIMA_ABASTECIMENTO].rotulo}.** "
        f"Mediana de {fmt_mediana(avaliacao)}{unidade} na hora encerrada às {avaliacao.quando.strftime('%H:%M')}, para o "
        f"limite de {fmt_limite(limite)}{unidade}. Episódio iniciado {inicio}."
    )


# =============================================================================
# GRÁFICO
# =============================================================================

def _com_lacunas(horario: pd.Series, valor: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """Interrompe a linha onde passa mais de uma hora sem leitura."""
    x, y = horario.to_numpy(), valor.to_numpy(dtype=float)
    quebras = np.flatnonzero(np.diff(x) > LACUNA_NO_GRAFICO.to_timedelta64()) + 1
    if not len(quebras):
        return x, y
    return np.insert(x, quebras, x[quebras - 1]), np.insert(y, quebras, np.nan)


def _sem_vizinha(y: np.ndarray) -> np.ndarray:
    """Máscara das leituras sem outra ao lado: a linha não as desenha, só o marcador."""
    vazio = np.concatenate(([True], np.isnan(y), [True]))
    return ~vazio[1:-1] & vazio[:-2] & vazio[2:]


def _faixas_fora_do_limite(
    chave: str, estacoes: Sequence[Estacao], menor: float, maior: float
) -> list[tuple[float, float, str]]:
    """(base, topo, nível) das faixas que as leituras alcançam: atenção até a Classe 3, alerta além dela."""
    minimo_3, maximo_3 = limites_da_classe(chave, CLASSE_MINIMA_ABASTECIMENTO)
    comparacao = [limites_da_classe(chave, classe_de_comparacao(e.classe)) for e in estacoes]
    faixas = []
    if minimo_3 is not None:
        minimo = max(c[0] for c in comparacao)
        if minimo > minimo_3 and menor < minimo:
            faixas.append((minimo_3, minimo, ATENCAO))
        if menor < minimo_3:
            faixas.append((menor - 0.05 * minimo_3, minimo_3, ALERTA))
    if maximo_3 is not None:
        maximo = min(c[1] for c in comparacao)
        if maximo < maximo_3 and maior > maximo:
            faixas.append((maximo, maximo_3, ATENCAO))
        if maior > maximo_3:
            faixas.append((maximo_3, maior * 1.05, ALERTA))
    return faixas


def _linhas_de_limite(chave: str, estacoes: Sequence[Estacao]) -> list[tuple[float, bool, str]]:
    """(valor, é mínimo?, texto) dos limites da classe de comparação e da Classe 3, sem repetir valor igual."""
    unidade = PARAMS_POR_CHAVE[chave].unidade
    classes = sorted({classe_de_comparacao(e.classe) for e in estacoes} | {CLASSE_MINIMA_ABASTECIMENTO})
    por_valor: dict[tuple[float, bool], list[str]] = {}
    for classe in classes:
        minimo, maximo = limites_da_classe(chave, classe)
        for valor, e_minimo in ((minimo, True), (maximo, False)):
            if valor is not None:
                por_valor.setdefault((valor, e_minimo), []).append(classe)
    linhas = []
    for (valor, e_minimo), codigos in por_valor.items():
        nome = f"Classe {codigos[0]}" if len(codigos) == 1 else f"Classes {' e '.join(codigos)}"
        sentido = "mínimo" if e_minimo else "máximo"
        linhas.append((valor, e_minimo, f"{nome}: {sentido} {fmt_limite(valor)} {unidade}".strip()))
    return linhas


def grafico_temporal(df: pd.DataFrame, chave: str, estacoes: Sequence[Estacao], altura: int = 320) -> go.Figure | None:
    """Série do parâmetro, uma linha por unidade, com os limites de classe quando existem."""
    p = PARAMS_POR_CHAVE[chave]
    com_legenda = len(estacoes) > 1 or chave == "ChuvaTotal"
    fig = go.Figure()
    valores = []
    for est in estacoes:
        serie = df.loc[df["codigo"] == est.codigo, ["TIMESTAMP", chave]].dropna()
        if serie.empty:
            continue
        nome = est.nome
        if chave == "ChuvaTotal":
            # Total na legenda: o gráfico em zero passa a ser lido como período sem chuva.
            nome = f"{est.nome} ({fmt_br(serie[chave].sum(), 1)} {p.unidade} registrados)"
        x, y = _com_lacunas(serie["TIMESTAMP"], serie[chave])
        fig.add_trace(go.Scatter(
            x=x, y=y, mode="lines", name=nome, showlegend=com_legenda, line=dict(color=est.cor, width=2),
            hovertemplate=f"{est.nome}: %{{y:.2f}} {p.unidade}<extra></extra>",
        ))
        isolada = _sem_vizinha(y)
        if isolada.any():
            fig.add_trace(go.Scatter(x=x[isolada], y=y[isolada], mode="markers", showlegend=False, hoverinfo="skip",
                                     marker=dict(color=est.cor, size=6)))
        valores.append(serie[chave])
    if not valores:
        return None

    if chave in PARAMS_COM_LIMITE:
        menor, maior = min(v.min() for v in valores), max(v.max() for v in valores)
        for valor, e_minimo, texto in _linhas_de_limite(chave, estacoes):
            fig.add_hline(
                y=valor, line_dash="6px,4px", line_width=1.5, line_color=COR_REFERENCIA,
                annotation_text=texto, annotation_position="bottom left" if e_minimo else "top left",
                annotation_font=dict(size=13, color=COR_REFERENCIA), annotation_bgcolor="rgba(255,255,255,0.75)",
            )
        for base, topo, nivel in _faixas_fora_do_limite(chave, estacoes, menor, maior):
            fig.add_hrect(y0=base, y1=topo, fillcolor=NIVEIS[nivel].cor, opacity=0.07, line_width=0)

    eixo_y = dict(tickfont=dict(size=12))
    if chave == "ChuvaTotal":
        # A escala começa em zero, com uma folga para a linha do período sem chuva aparecer sobre o eixo.
        topo = max(v.max() for v in valores) or 1.0
        eixo_y["range"] = [-0.03 * topo, 1.05 * topo]

    fig.update_layout(
        title=dict(text=p.rotulo_unidade, font=dict(size=16)),
        height=altura,
        hovermode="x unified",
        separators=",.",
        margin=dict(l=10, r=10, t=46, b=10),
        yaxis_title=p.unidade or p.rotulo,
        legend=dict(orientation="h", y=-0.16, font=dict(size=13)),
        yaxis=eixo_y,
        xaxis=dict(
            tickfont=dict(size=12),
            hoverformat="%d/%m/%Y %H:%M",
            tickformatstops=[
                dict(dtickrange=[None, 43_200_000], value="%H:%M<br>%d/%m"),
                dict(dtickrange=[43_200_000, "M1"], value="%d/%m"),
                dict(dtickrange=["M1", None], value="%m/%Y"),
            ],
        ),
    )
    return fig


# =============================================================================
# MAPA
# =============================================================================

def mapa(
    estacoes: Sequence[Estacao],
    pontos: pd.DataFrame,
    situacoes: dict[str, Situacao],
    rio: dict,
    limite_rh3,
) -> folium.Map:
    """Classe do rio na linha e no anel, e status do monitoramento no círculo da unidade.

    O conteúdo só muda quando chega leitura nova: o st_folium recria o mapa a cada mudança, e a
    pessoa perderia o zoom e o balão aberto.
    """
    # keyboard=False: com ele ligado, o Leaflet põe o foco no mapa ao primeiro clique, a página rola para mostrar o
    # mapa inteiro e o clique cai fora da estação. As estações e o zoom continuam acessíveis pela tecla Tab.
    m = folium.Map(
        location=[pontos["lat"].mean(), pontos["lon"].mean()], zoom_start=9, tiles=None, zoom_snap=0.25, zoom_delta=0.5,
        keyboard=False,
    )
    # Fundo esmaecido, para as cores de classe e de status sobressaírem.
    folium.TileLayer("OpenStreetMap", opacity=0.55, control=False).add_to(m)

    if limite_rh3 is not None:
        folium.GeoJson(
            limite_rh3.to_json(),
            name="RH-III",
            style_function=lambda _: {"color": COR_BACIA, "weight": 1.8, "fill": False, "dashArray": "6, 5"},
            tooltip="Região Hidrográfica III, Médio Paraíba do Sul",
        ).add_to(m)
        xmin, ymin, xmax, ymax = limite_rh3.total_bounds
        m.fit_bounds([[ymin, xmin], [ymax, xmax]], padding=(12, 12))

    # Todo o rio na cor da classe em vigor, com contorno branco para se destacar do fundo.
    classe = CLASSES[CLASSE_PADRAO]
    for cor, espessura in (("#FFFFFF", 7), (classe.cor, 4)):
        folium.GeoJson(
            rio,
            name="Rio Paraíba do Sul",
            style_function=lambda _, cor=cor, espessura=espessura: {"color": cor, "weight": espessura, "opacity": 1},
            tooltip=f"Rio Paraíba do Sul: {classe.rotulo}",
        ).add_to(m)

    por_codigo = pontos.set_index("codigo")
    for est in estacoes:
        ponto = por_codigo.loc[est.codigo]
        situacao = situacoes[est.codigo]
        folium.Marker(
            location=[ponto["lat"], ponto["lon"]],
            icon=folium.DivIcon(icon_size=(0, 0), html=_marcador(est, situacao)),
            popup=folium.Popup(_balao(est, situacao), max_width=320),
            tooltip=f"{est.nome}: {rotulo_nivel(situacao.nivel, est)}",
        ).add_to(m)
    return m


# Posição do rótulo: direção do flex e deslocamento que deixa o círculo (raio de 19 px) sobre o ponto.
POSICAO_DO_ROTULO = {
    "direita": ("row", "-19px,-19px"),
    "esquerda": ("row-reverse", "calc(-100% + 19px),-19px"),
    "acima": ("column-reverse", "-50%,calc(-100% + 19px)"),
}


def _marcador(est: Estacao, situacao: Situacao) -> str:
    """Círculo com a cor do status dentro de um anel com a cor da classe, e o rótulo ao lado."""
    n = NIVEIS[situacao.nivel]
    classe = CLASSES[est.classe]
    direcao, desloca = POSICAO_DO_ROTULO[est.rotulo_no_mapa]
    return (
        f"<div style='position:absolute;transform:translate({desloca});display:flex;flex-direction:{direcao};"
        "align-items:center;gap:5px;white-space:nowrap;font-family:sans-serif;'>"
        f"<div style='background:{classe.cor};border-radius:50%;padding:5px;"
        "box-shadow:0 0 0 1.5px #fff,0 1px 6px rgba(0,0,0,.5);'>"
        f"<div style='width:24px;height:24px;border-radius:50%;background:{n.cor};border:2px solid #fff;color:{n.tinta};"
        f"font-size:15px;font-weight:700;line-height:24px;text-align:center;'>{n.simbolo}</div></div>"
        "<div style='background:rgba(255,255,255,.92);border-radius:5px;padding:2px 8px;color:#1f2933;"
        "font-size:12px;line-height:1.35;box-shadow:0 1px 3px rgba(0,0,0,.3);'>"
        f"<b>{escape(est.nome)}</b><br><span style='display:inline-block;width:10px;height:10px;border-radius:2px;"
        f"background:{classe.cor};margin-right:4px;'></span>{classe.rotulo}</div></div>"
    )


def _balao(est: Estacao, situacao: Situacao) -> str:
    linhas = []
    for chave in PARAMS_COM_LIMITE:
        a = situacao.avaliacoes[chave]
        if a.valor is not None:
            mediana = f"; mediana de 1 h: {fmt_mediana(a)}" if a.mediana is not None else ""
            rotulo = escape(PARAMS_POR_CHAVE[chave].rotulo_unidade)
            linhas.append(f"{rotulo}: <b>{fmt_leitura(chave, a.valor)}</b>{mediana}<br>")
    return (
        "<div style='font-family:sans-serif;font-size:13px;line-height:1.5;min-width:240px;'>"
        f"<span style='color:#5b6470;'>Unidade de Monitoramento Remoto:</span><br>"
        f"<b style='font-size:15px;'>{escape(est.municipio)}</b><br>"
        f"Rio Paraíba do Sul: <b>{CLASSES[est.classe].rotulo}</b><br>"
        f"Status: <b>{escape(rotulo_nivel(situacao.nivel, est))}</b><br>{''.join(linhas)}"
        f"<span style='color:#5b6470;font-size:12px;'>{horario_da_sonda(situacao)}</span></div>"
    )
