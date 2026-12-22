"""
Cliente FTPS explicito (FTP_TLS) para baixar os arquivos .dat das 3 estacoes.

Le credenciais de st.secrets (Streamlit Cloud) ou de variaveis de ambiente / .env (local).
Quem evita bater no FTP a cada rerun e o cache do loader (5 min); a copia em disco fica para
quando o servidor nao responde.
"""

from __future__ import annotations

import ftplib
import logging
import os
import ssl
import threading
from ftplib import FTP_TLS
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

CACHE_DIR = Path("data/cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

TIMEOUT_CONEXAO = 10  # s: servidor fora do ar nao pode segurar a abertura do painel
TIMEOUT_TRANSFERENCIA = 30  # s


def _cred(chave: str, default: str = "") -> str:
    """Le credencial de st.secrets se disponivel, senao de variavel de ambiente."""
    try:
        import streamlit as st
        if hasattr(st, "secrets") and chave in st.secrets:
            return str(st.secrets[chave])
    except Exception:
        pass
    return os.getenv(chave, default)


def _build_ftp() -> FTP_TLS:
    host = _cred("FTP_HOST", "54.94.199.217")
    port = int(_cred("FTP_PORT", "21"))
    user = _cred("FTP_USER", "transfer")
    pwd = _cred("FTP_PASS", "")

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    ftp = FTP_TLS(context=ctx, timeout=TIMEOUT_TRANSFERENCIA)
    ftp.connect(host, port, timeout=TIMEOUT_CONEXAO)
    ftp.timeout = TIMEOUT_TRANSFERENCIA
    ftp.sock.settimeout(TIMEOUT_TRANSFERENCIA)
    ftp.login(user, pwd)
    ftp.prot_p()
    return ftp


def _tem_cabecalho_toa5(caminho: Path) -> bool:
    """As quatro linhas de cabecalho do TOA5 estao no arquivo."""
    with open(caminho, "rb") as f:
        linhas = [f.readline() for _ in range(4)]
    return linhas[0].startswith(b'"TOA5"') and linhas[3].endswith(b"\n")


def _gravar(ftp: FTP_TLS, nome: str, destino: Path) -> None:
    """Baixa para um arquivo parcial e so entao substitui a copia anterior, se o formato conferir."""
    # Nome proprio de cada sessao: duas coletas ao mesmo tempo nao escrevem no mesmo parcial.
    parcial = destino.with_name(f"{destino.name}.{threading.get_ident()}.parcial")
    try:
        with open(parcial, "wb") as f:
            ftp.retrbinary(f"RETR {nome}", f.write)
        if not _tem_cabecalho_toa5(parcial):
            raise ValueError(f"{nome}: arquivo recebido sem o cabecalho TOA5")
        os.replace(parcial, destino)
    finally:
        parcial.unlink(missing_ok=True)


def copias_em_disco(arquivos: list[str]) -> dict[str, Path]:
    """Ultimas copias baixadas, de qualquer idade, para quando o servidor nao responde."""
    return {nome: CACHE_DIR / nome for nome in arquivos if (CACHE_DIR / nome).exists()}


def baixar_todas(arquivos: list[str]) -> dict[str, Path]:
    """Baixa os arquivos numa conexao so e devolve os que vieram.

    O arquivo ausente ou fora do formato fica de fora e nao impede os demais. Falha de conexao,
    de login ou de tempo limite interrompe a coleta e sobe para quem chamou.
    """
    resultado: dict[str, Path] = {}
    ftp = _build_ftp()
    try:
        ftp.cwd(_cred("FTP_REMOTE_DIR", "/upload"))
        for nome in arquivos:
            destino = CACHE_DIR / nome
            try:
                _gravar(ftp, nome, destino)
            except (ftplib.error_perm, ftplib.error_temp, ValueError) as erro:
                logger.warning("Arquivo %s nao atualizado nesta coleta: %s", nome, erro)
                continue
            resultado[nome] = destino
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return resultado
