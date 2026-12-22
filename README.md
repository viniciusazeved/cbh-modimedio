# MODIMEDIO: painel de monitoramento qualitativo em tempo real

Painel Streamlit que reúne as leituras de **três Unidades de Monitoramento Remoto (UMR)** instaladas na calha do rio
Paraíba do Sul, em Resende, Volta Redonda e Paraíba do Sul, no âmbito do **Comitê de Bacia Hidrográfica do Médio Paraíba
do Sul (CBH-MPS)**.

Caminho do dado: datalogger Campbell CR300 (leitura a cada 5 minutos), FTPS do SIGA-AGEVAP, parser TOA5, controle de
plausibilidade, filtro de picos e painel.

## Unidades e classe do rio

| Código | Unidade | Prestador de saneamento | Classe do rio |
|--------|---------|-------------------------|---------------|
| P1 | UMR Volta Redonda | SAAE-VR | Classe 2 |
| P2 | UMR Resende | Águas das Agulhas Negras | Classe 2 |
| P3 | UMR Paraíba do Sul | Águas da Condessa | Classe 2 |

Enquanto não há enquadramento aprovado, a Classe 2 é a que a Resolução CONAMA 357/2005 adota, em regra, para as águas doces
(art. 42). A proposta de enquadramento dos rios federais aprovada pelo CEIVAP (Deliberação nº 363/2026) ainda não está em
vigor: mantém a Classe 2 em Resende e em Volta Redonda e lista como Classe Especial o trecho que passa por Paraíba do Sul,
com a discussão em aberto. Se for aprovado um enquadramento com outra classe, basta trocar `classe` em `stations.py`.

O nome completo na tela é "Unidade de Monitoramento Remoto: [município]"; em mapa, legenda e tabela, "UMR [município]".
A captação vizinha é só referência de localização: entra no campo SITE do shapefile, usado na junção (`site_shp` em
`stations.py`). Os arquivos TOA5 oferecidos para download mantêm o cabeçalho gravado no datalogger. A correspondência
entre P1, P2, P3 e os municípios está em `stations.py`.

## Regras do painel

- **Controle de plausibilidade:** o valor fora da faixa física do parâmetro (`limites.py`) não entra no painel.
- **Filtro de picos:** sai a leitura que salta em relação às vizinhas e volta ao patamar em até 10 minutos, e a leitura
  feita com a sonda fora da água. Subida de três leituras ou mais, como a de chuva, fica; em período de turbidez agitada,
  picos curtos podem ficar. O filtro pode ser desligado na barra lateral, e os arquivos da seção "Baixar dados" não passam
  por ele.
- **Nível de cada parâmetro** (pH, oxigênio dissolvido e turbidez), pela mediana da hora que termina na última leitura:
  dentro da classe do rio; fora dela e ainda na Classe 3; ou alerta, quando fica abaixo da Classe 3, a menos exigente
  que ainda admite abastecimento humano (CONAMA 357/2005, art. 4º). Sem leitura nas últimas 2 horas, o status é "Sem
  leitura recente".
- **Status da unidade:** o nível mais grave entre os parâmetros com leitura.
- **Alerta:** aviso no alto da Visão Geral e da página da unidade enquanto houver leitura recente nessa condição. Trata da
  água do rio antes da captação e do tratamento. Interrupções de até 1 hora contam no mesmo episódio.
- **Conformidade no período:** parcela das leituras que atende aos limites da classe, quando há leitura em pelo menos um
  quarto da janela.

Os números dessas regras (janela, salto mínimo por parâmetro, desvios) estão no começo de `qualidade.py`.

## Estrutura do projeto

```
CBH_Modimedio/
├── painel.py            # páginas do Streamlit
├── loader.py            # FTP, parser, plausibilidade e filtro, com cache
├── ftp_client.py        # cliente FTPS com cópia em disco
├── parser.py            # leitor TOA5 (Campbell Scientific)
├── qualidade.py         # filtro de picos, nível, alerta e conformidade
├── limites.py           # parâmetros e classes da CONAMA 357/2005
├── stations.py          # as três UMR e a classe do rio
├── visual.py            # cores, cartões, gráficos e mapa
├── tempo.py             # hora de Brasília
├── tests/               # testes das regras e da coleta
├── pyproject.toml       # dependências (uv)
├── .env                 # credenciais do FTP (não vai para o git)
├── data/cache/          # cópia local dos .dat (não vai para o git)
├── logo/                # logos do CBH-MPS
└── SHP/                 # UMR, limite da RH-III e eixo do rio Paraíba do Sul
```

## Rodar localmente

```powershell
# Instalar dependências (Python 3.11+)
uv sync

# Configurar credenciais: copiar o modelo e preencher host, usuário e senha do FTP do SIGA-AGEVAP
cp .env.example .env

# Subir o painel
$env:PYTHONUTF8=1
.venv\Scripts\python -m streamlit run painel.py
```

O painel abre em http://localhost:8501.

Testes das regras do painel e da coleta:

```powershell
uv run --with pytest pytest -q tests
```

## Páginas

- **Visão Geral.** Alerta, cartão de cada UMR com a classe do rio, o status e a conformidade em 7 dias, mapa com as
  classes e o status, legenda e séries temporais.
- **Por UMR.** Última leitura, conformidade na janela escolhida, séries, meteorologia, excedências e tabela.
- **Comparativo entre UMR.** Um parâmetro por vez, com as unidades no mesmo gráfico e estatísticas do período.
- **Sobre.** Classes, limites, níveis, filtro e aviso de uso dos dados.

## Coleta e atualização

- Os `.dat` são baixados por FTPS no máximo uma vez a cada **5 minutos** (cache do Streamlit, em `loader.py`), qualquer que
  seja o número de visitantes. Com a tela aberta, a página se refaz sozinha a cada 5 minutos.
- O botão **"Atualizar dados agora"** baixa os arquivos na hora.
- A última cópia de cada arquivo fica em `data/cache/`. Se o FTP não responde, o painel usa essas cópias, avisa até que
  horário vão as leituras e tenta de novo a cada 5 minutos. O arquivo que não vem, ou vem fora do formato TOA5, não afeta
  as outras unidades.

## Deploy

### Streamlit Community Cloud (recomendado)

1. Acessar [share.streamlit.io](https://share.streamlit.io) e logar com GitHub.
2. **New app** → selecionar o repositório `viniciusazeved/cbh-modimedio`, branch `main`, arquivo principal `painel.py`.
3. Em **Advanced settings → Secrets**, colar o conteúdo do `.streamlit/secrets.toml.example` substituindo pelos valores reais (host, usuário e senha do FTP do SIGA-AGEVAP).
4. Deploy. URL final: `https://cbh-modimedio.streamlit.app` (ou variação).

Observações:
- No Streamlit Cloud, `data/cache/` é apagado a cada reinício do servidor; nesse caso as leituras aparecem depois da primeira coleta.
- Depois de um push, os módulos importados (`loader.py`, `qualidade.py` e os demais) podem continuar na versão anterior até
  o app reiniciar. Para forçar o reinício junto com o push, alterar o comentário da primeira linha de `requirements.txt`.

### Servidor local / rede interna

Ver [`DEPLOY_SERVIDOR.md`](DEPLOY_SERVIDOR.md).

## Parâmetros monitorados

| Coluna do .dat | Parâmetro | Unidade | Classe 2 | Classe 3 |
|----------------|-----------|---------|----------|----------|
| `pH` | pH | | 6 a 9 | 6 a 9 |
| `OD` | Oxigênio dissolvido | mg/L | no mínimo 5 | no mínimo 4 |
| `Turb` | Turbidez | NTU | até 100 | até 100 |
| `Temp` | Temperatura da água | °C | informativo | informativo |
| `Cond` | Condutividade elétrica | µS/cm | informativo | informativo |
| `ORP` | Potencial redox | mV | informativo | informativo |
| `Prof` | Profundidade da sonda | m | operacional | operacional |
| `ChuvaTotal` | Precipitação (total em 5 min) | mm | meteorológico | meteorológico |
| `TempExt` | Temperatura do ar | °C | meteorológico | meteorológico |
| `UmidadeRelativa` | Umidade relativa do ar | % | meteorológico | meteorológico |
| `Alimentacao` | Alimentação do datalogger | V | operacional | operacional |

## Créditos

CBH Médio Paraíba do Sul · GT SIGA · Dados: SIGA-AGEVAP.
