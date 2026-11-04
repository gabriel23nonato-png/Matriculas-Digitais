# -*- coding: utf-8 -*-
"""
aplicar_contingencia_drive.py
─────────────────────────────
Liga o drive_manager.py ao seu app.py com UMA inserção, sem mexer no resto.

Uso (na pasta do projeto, com o sistema FECHADO):

    python aplicar_contingencia_drive.py             # aplica
    python aplicar_contingencia_drive.py --desfazer  # volta ao app.py anterior
    python aplicar_contingencia_drive.py caminho\\do\\app.py   # outro local

Segurança:
  • faz backup  app.py.bak_AAAAMMDD_HHMMSS  antes de qualquer alteração;
  • confere os pontos de encaixe; se algum não existir, NÃO altera nada;
  • confere a sintaxe ANTES de gravar; um arquivo quebrado nunca chega ao disco;
  • pode ser executado de novo sem efeito (detecta que já foi aplicado).
"""

import glob
import os
import re
import shutil
import sys
from datetime import datetime

MARCADOR = "drive_manager.init("

BLOCO = '''# ── Contingência do Drive: fila de envio, reconexão e alerta por e-mail ──────
# (inserido por aplicar_contingencia_drive.py — ver contingencia-drive.md)
try:
    import drive_manager

    if _DRIVE_IMPORT_OK:
        drive_manager.init(
            app, drive, DATABASE, UPLOAD_FOLDER, write_lock=globals().get("_write_lock")
        )
except Exception:  # a contingência nunca pode impedir o sistema de subir
    logger.exception(
        "drive_manager não pôde ser iniciado — o sistema segue sem a contingência do Drive."
    )


'''


def sair(msg: str, codigo: int = 1):
    print(msg)
    sys.exit(codigo)


def achar_app(args):
    for a in args:
        if not a.startswith("--"):
            return os.path.abspath(a)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")


def desfazer(caminho):
    baks = sorted(glob.glob(caminho + ".bak_*"))
    if not baks:
        sair("Nenhum backup encontrado para restaurar.")
    shutil.copy2(baks[-1], caminho)
    sair(f"app.py restaurado a partir de {os.path.basename(baks[-1])}.", 0)


def main():
    args = sys.argv[1:]
    caminho = achar_app(args)
    if not os.path.isfile(caminho):
        sair(f"Não encontrei o app.py em: {caminho}\nRode este script na pasta do projeto.")
    if "--desfazer" in args:
        desfazer(caminho)

    pasta = os.path.dirname(caminho)
    if not os.path.isfile(os.path.join(pasta, "drive_manager.py")):
        sair("Falta o arquivo drive_manager.py na mesma pasta do app.py. Copie-o primeiro.")

    bruto = open(caminho, "rb").read()
    bom = bruto.startswith(b"\xef\xbb\xbf")
    crlf = b"\r\n" in bruto
    texto = bruto.decode("utf-8-sig" if bom else "utf-8").replace("\r\n", "\n")

    if MARCADOR in texto:
        sair("A contingência já está aplicada neste app.py. Nada a fazer.", 0)

    # ── confere os pontos de encaixe ─────────────────────────────────────────
    problemas = []
    if len(re.findall(r"^def _servir\(", texto, re.M)) != 1:
        problemas.append("não achei exatamente uma  def _servir(  (ponto onde o bloco entra)")
    if not re.search(r"^\s*import\s+\w+\s+as\s+drive\b", texto, re.M):
        problemas.append("não achei  import <módulo> as drive  (o app importa o Drive com outro nome?)")
    for nome in ("DATABASE", "UPLOAD_FOLDER"):
        if not re.search(rf"^{nome}\s*=", texto, re.M):
            problemas.append(f"não achei a variável {nome} = ...")
    if "_DRIVE_IMPORT_OK" not in texto:
        problemas.append("não achei _DRIVE_IMPORT_OK")
    if "logger" not in texto:
        problemas.append("não achei o logger")
    if problemas:
        print("NÃO apliquei nada — este app.py é diferente do que eu conheço:")
        for p in problemas:
            print("  •", p)
        sair("Envie o app.py atual (o arquivo, não o atalho) para eu ajustar o aplicador.")

    # ── aplica ───────────────────────────────────────────────────────────────
    backup = f"{caminho}.bak_{datetime.now():%Y%m%d_%H%M%S}"
    shutil.copy2(caminho, backup)

    novo = texto.replace("def _servir(", BLOCO + "def _servir(", 1)

    # Confere a sintaxe ANTES de gravar: um arquivo quebrado nunca chega ao disco.
    try:
        compile(novo, caminho, "exec")
    except SyntaxError as exc:
        sair(f"A alteração geraria um arquivo inválido ({exc}). NÃO alterei nada.")

    backup = f"{caminho}.bak_{datetime.now():%Y%m%d_%H%M%S}"
    shutil.copy2(caminho, backup)
    if crlf:
        novo = novo.replace("\n", "\r\n")
    with open(caminho, "wb") as fh:
        fh.write((b"\xef\xbb\xbf" if bom else b"") + novo.encode("utf-8"))

    print("Contingência do Drive aplicada com sucesso.")
    print(f"  backup do original: {os.path.basename(backup)}")
    print("  Próximo passo: configure o .env (veja contingencia-drive.md) e reinicie o sistema.")
    print("  Para desfazer:  python aplicar_contingencia_drive.py --desfazer")


if __name__ == "__main__":
    main()
