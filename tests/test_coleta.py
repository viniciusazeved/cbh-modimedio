"""
Testes da coleta: um arquivo ausente, vazio, cortado ou com horário errado não derruba o painel.

Uso, na raiz do projeto:
    uv run --with pytest pytest -q tests
"""

from __future__ import annotations

import ftplib
import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import ftp_client  # noqa: E402
import limites  # noqa: E402
import loader  # noqa: E402
from stations import ESTACOES  # noqa: E402

COLUNAS = ["TIMESTAMP", "RECORD", "ChuvaTotal", "Temp_Logger", "Alimentacao", "Prof", "Temp", "Cond", "pH", "ORP", "OD",
           "Turb", "TempExt", "UmidadeRelativa"]
COLETA = pd.Timestamp("2026-08-01 12:00")


def toa5(horarios, turbidez=20.0, colunas=COLUNAS) -> bytes:
    """Arquivo .dat com o cabeçalho do datalogger e uma linha por horário."""
    fixos = {"RECORD": 1, "ChuvaTotal": 0, "Temp_Logger": 25, "Alimentacao": 12.5, "Prof": 0.5, "Temp": 21, "Cond": 90,
             "pH": 7.0, "ORP": 300, "OD": 6.5, "Turb": turbidez, "TempExt": 20, "UmidadeRelativa": 80}
    linhas = ['"TOA5","1","CR300","35664","CR300.Std","CPU:teste.CR300","1","Dados"',
              ",".join(f'"{c}"' for c in colunas), ",".join('""' for _ in colunas), ",".join('""' for _ in colunas)]
    linhas += [",".join([f'"{h}"', *(str(fixos[c]) for c in colunas[1:])]) for h in horarios]
    return ("\r\n".join(linhas) + "\r\n").encode("latin-1")


class FTPFalso:
    """Servidor de mentira: o conteúdo de cada arquivo ou a exceção que ele provoca."""

    def __init__(self, arquivos):
        self.arquivos = arquivos

    def cwd(self, _pasta):
        pass

    def retrbinary(self, comando, gravar):
        conteudo = self.arquivos.get(comando.removeprefix("RETR "), ftplib.error_perm("550 arquivo ausente"))
        if isinstance(conteudo, Exception):
            gravar(b'"TOA5","par')  # a transferência cai no meio
            raise conteudo
        gravar(conteudo)

    def quit(self):
        pass

    close = quit


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setattr(ftp_client, "CACHE_DIR", tmp_path)
    return tmp_path


def servir(monkeypatch, arquivos):
    monkeypatch.setattr(ftp_client, "_build_ftp", lambda: FTPFalso(arquivos))


NOMES = [e.arquivo_dat for e in ESTACOES]
BOM = toa5(["2026-08-01 11:50:00", "2026-08-01 11:55:00"])


@pytest.mark.parametrize("ruim", [None, b"", b'"TOA5","1"\r\n', b"<html>erro</html>\r\n" * 5])
@pytest.mark.parametrize("posicao", [0, 1, 2])
def test_um_arquivo_com_problema_nao_impede_os_outros(pasta, monkeypatch, ruim, posicao):
    (pasta / NOMES[posicao]).write_bytes(b"copia anterior")
    arquivos = dict.fromkeys(NOMES, BOM)
    if ruim is None:
        del arquivos[NOMES[posicao]]
    else:
        arquivos[NOMES[posicao]] = ruim
    servir(monkeypatch, arquivos)
    assert set(ftp_client.baixar_todas(NOMES)) == set(NOMES) - {NOMES[posicao]}
    assert (pasta / NOMES[posicao]).read_bytes() == b"copia anterior"
    assert not list(pasta.glob("*.parcial"))


def test_queda_da_conexao_interrompe_a_coleta_e_guarda_a_copia(pasta, monkeypatch):
    (pasta / NOMES[1]).write_bytes(BOM)
    servir(monkeypatch, {NOMES[0]: BOM, NOMES[1]: TimeoutError("timed out"), NOMES[2]: BOM})
    with pytest.raises(TimeoutError):
        ftp_client.baixar_todas(NOMES)
    assert (pasta / NOMES[1]).read_bytes() == BOM and not list(pasta.glob("*.parcial"))


@pytest.mark.parametrize("conteudo,leituras", [
    (b"", 0),
    (b'"TOA5","1"\r\n', 0),
    (BOM[: BOM.rindex(b'"2026-08-01 11:55') + 9], 1),  # cortado no meio do último horário
    (BOM, 2),
])
def test_leitura_de_arquivo_vazio_ou_cortado(tmp_path, conteudo, leituras):
    arquivo = tmp_path / "P1.dat"
    arquivo.write_bytes(conteudo)
    df, _ = loader._ler_unidade(arquivo, COLETA)
    assert len(df) == leituras and set(loader.COLUNAS_NUMERICAS) <= set(df.columns)


def test_horario_adiantado_repetido_e_coluna_ausente(tmp_path):
    arquivo = tmp_path / "P1.dat"
    sem_od = [c for c in COLUNAS if c != "OD"]
    arquivo.write_bytes(toa5(["2026-08-01 11:50:00", "2026-08-01 11:50:00", "2026-12-07 08:00:00", "2026-08-01 11:55:00"],
                             colunas=sem_od))
    df, cabecalho = loader._ler_unidade(arquivo, COLETA)
    assert df["TIMESTAMP"].dt.strftime("%d/%m %H:%M").tolist() == ["01/08 11:50", "01/08 11:55"]
    assert df["OD"].isna().all() and cabecalho["modelo"] == "CR300"


@pytest.mark.parametrize("servidor,ao_vivo,com_leitura", [
    ({NOMES[0]: BOM, NOMES[2]: BOM}, True, {"P1", "P2", "P3"}),  # P2 fica com a cópia em disco
    ({}, False, {"P2"}),
])
def test_carga_completa(pasta, monkeypatch, servidor, ao_vivo, com_leitura):
    (pasta / NOMES[1]).write_bytes(BOM)
    servir(monkeypatch, servidor)
    monkeypatch.setattr(loader, "agora", lambda: COLETA)
    loader.carregar_dados_estacoes.clear()
    carga = loader.carregar_dados_estacoes()
    loader.carregar_dados_estacoes.clear()
    assert carga["ao_vivo"] is ao_vivo and set(carga["dados"]["codigo"]) == com_leitura
    assert set(limites.PARAMS_COM_LIMITE) <= set(carga["filtrado"].columns)
