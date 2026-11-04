r"""
backup_banco.py — backup seguro do banco (funciona com o sistema LIGADO).

 • Cria  backups\matriculas_AAAA-MM-DD_HHMM.db  (mantém os 30 mais recentes).
 • Se existir a variável BACKUP_COPIA_EXTRA no .env (ou --extra "pasta"), copia o
   backup também para essa pasta — aponte para uma pasta sincronizada com a
   nuvem (Google Drive para computador, OneDrive, Dropbox...).
   ⚠ Use a pasta da nuvem SÓ para as cópias de backup; nunca para o banco em uso.
 • Código de saída 0 = tudo certo; 2 = backup local ok, mas a cópia extra falhou.
"""
import argparse
import glob
import os
import shutil
import sqlite3
import sys
from datetime import datetime

base = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
try:  # lê o .env se o python-dotenv estiver instalado
    from dotenv import load_dotenv

    load_dotenv(os.path.join(base, ".env"))
except Exception:
    pass

ap = argparse.ArgumentParser()
ap.add_argument("--extra", default=os.getenv("BACKUP_COPIA_EXTRA", "").strip(),
                help="pasta para uma segunda cópia (ex.: pasta sincronizada com a nuvem)")
args = ap.parse_args()

banco = os.path.join(base, "database", "database", "alunosv3_novo.db")
if not os.path.exists(banco):
    sys.exit(f"Banco não encontrado: {banco}")
pasta = os.path.join(base, "backups")
os.makedirs(pasta, exist_ok=True)
nome = f"matriculas_{datetime.now():%Y-%m-%d_%H%M}.db"
destino = os.path.join(pasta, nome)

origem = sqlite3.connect(banco, timeout=30)
copia = sqlite3.connect(destino)
origem.backup(copia)  # cópia consistente mesmo com o sistema em uso (modo WAL)
copia.close()
origem.close()
conferencia = sqlite3.connect(destino)
ok = conferencia.execute("PRAGMA integrity_check").fetchone()[0]
conferencia.close()
if ok != "ok":
    sys.exit(f"ATENÇÃO: o backup foi criado mas falhou na verificação de integridade: {ok}")


def limpar(p):
    for velho in sorted(glob.glob(os.path.join(p, "matriculas_*.db")))[:-30]:
        os.remove(velho)


limpar(pasta)
print("Backup criado:", destino)

if args.extra:
    try:
        os.makedirs(args.extra, exist_ok=True)
        shutil.copy2(destino, os.path.join(args.extra, nome))
        limpar(args.extra)
        print("Cópia extra:", os.path.join(args.extra, nome))
    except Exception as exc:
        print(f"AVISO: o backup local foi feito, mas a cópia extra FALHOU ({exc}).")
        sys.exit(2)
