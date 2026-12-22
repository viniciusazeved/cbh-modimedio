"""
Configuração das unidades de monitoramento remoto (UMR).

Mapeamento entre os arquivos do FTP (P1/P2/P3) e os atributos do shapefile MODIMEDIO UMRs.
P1 é Volta Redonda pelo cabeçalho TOA5 do .dat. P2 e P3 vêm com cabeçalho genérico ("1");
a atribuição (P2 = Resende, P3 = Paraíba do Sul) foi confirmada pela equipe técnica do CBH-MPS.

As sondas ficam na calha do rio Paraíba do Sul e cada unidade é identificada só pelo município,
no formato pedido pelo GT Monitoramento: "Unidade de Monitoramento Remoto: [Município]". A ETA
vizinha é referência de localização: o nome dela fica apenas em site_shp, a chave de junção com
o campo SITE do shapefile, e não aparece no painel.

As três unidades são Classe 2, a que a CONAMA 357/2005 adota, em regra, enquanto não há
enquadramento aprovado (art. 42). Se for aprovado um enquadramento com outra classe, basta trocar
aqui `classe`: limites, níveis, alerta e selo acompanham.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Estacao:
    codigo: str
    municipio: str
    operadora: str  # prestador de saneamento do município, parceiro do comitê
    arquivo_dat: str
    cor: str  # cor da série da unidade nos gráficos
    site_shp: str  # valor do campo SITE no shapefile (só referência de localização)
    classe: str  # classe do rio no ponto: "E" (Especial), "1", "2" ou "3"
    rotulo_no_mapa: str  # "direita", "esquerda" ou "acima" do círculo, para não cobrir a vizinha nem sair do quadro

    @property
    def nome(self) -> str:
        """Nome curto, para alerta, mapa, legenda de gráfico e tabela; o cartão traz o nome por extenso."""
        return f"UMR {self.municipio}"


# Coordenadas: shapefile "MODIMEDIO UMRs.shp", reprojetado em tempo de execução para WGS84.
# Cores das séries: azul, laranja e verde-água, que se distinguem também no daltonismo e não
# repetem as cores de nível (azul-escuro, âmbar, vermelho e cinza) nem as de classe.
ESTACOES = [
    Estacao(
        codigo="P1",
        municipio="Volta Redonda",
        operadora="SAAE-VR",
        arquivo_dat="Dados_Estacao_P1.dat",
        cor="#257de0",
        site_shp="ETA Belmonte",
        classe="2",
        rotulo_no_mapa="direita",
    ),
    Estacao(
        codigo="P2",
        municipio="Resende",
        operadora="Águas das Agulhas Negras",
        arquivo_dat="Dados_Estacao_P2.dat",
        cor="#f47230",
        site_shp="ETA Toyota",
        classe="2",
        rotulo_no_mapa="acima",
    ),
    Estacao(
        codigo="P3",
        municipio="Paraíba do Sul",
        operadora="Águas da Condessa",
        arquivo_dat="Dados_Estacao_P3.dat",
        cor="#00b894",
        site_shp="ETA Principal",
        classe="2",
        rotulo_no_mapa="esquerda",
    ),
]

ESTACOES_POR_CODIGO = {e.codigo: e for e in ESTACOES}
