# -*- coding: utf-8 -*-
"""
drive_manager.py — Contingência do Google Drive (Sistema de Matrículas)
═══════════════════════════════════════════════════════════════════════
Faz quatro coisas, sem mexer nas rotas existentes do app.py:

 F) FILA DE ENVIO   Anexos salvos só no computador (porque o Drive estava fora)
                    são enviados automaticamente ao Drive quando ele volta.
 E) ALERTA E-MAIL   Um e-mail quando o Drive CAI (uma vez por queda; nenhum
                    e-mail quando ele volta).
 C) RECONECTAR      Página /admin/drive com botão "Reconectar Drive" (refaz o
                    login do Google) e envio de um novo client_secret.json.
 +) PROTEÇÃO        As chamadas ao Drive passam a ser feitas uma de cada vez
                    (ver _instalar_bloqueio) e, com o Drive fora, o sistema nem
                    tenta enviar: salva local na hora, sem esperar timeout.

Ligação com o app (feita pelo aplicar_contingencia_drive.py):

    import drive_manager
    drive_manager.init(app, drive, DATABASE, UPLOAD_FOLDER, write_lock=_write_lock)

Configuração opcional no .env (valores padrão entre parênteses):

    ALERTA_EMAIL_PARA=voce@gmail.com         (obrigatório p/ receber e-mail)
    SMTP_HOST=smtp.gmail.com                 (obrigatório p/ receber e-mail)
    SMTP_PORT=587                            (587 = STARTTLS, 465 = SSL)
    SMTP_USER=conta.que.envia@gmail.com
    SMTP_PASSWORD=senha-de-app-de-16-letras
    SMTP_FROM=                               (padrão: SMTP_USER)
    SMTP_STARTTLS=1                          (0 desliga; só para testes)
    ADMIN_USERS=gabriel,secretaria           (vazio = qualquer usuário logado)
    DRIVE_CHECK_MINUTOS=5                    (de quanto em quanto tempo testar)
    DRIVE_ALERTA_FALHAS_REDE=3               (falhas seguidas de rede até avisar)
    DRIVE_FILA_LOTE=10                       (arquivos enviados por ciclo)
    DRIVE_APAGAR_LOCAL_APOS_ENVIO=0          (1 = move o arquivo local p/ uploads/enviados)
    DRIVE_MANAGER_WORKER=1                   (0 = não inicia a rotina automática)
"""

import functools
import json
import logging
import os
import shutil
import smtplib
import socket
import sqlite3
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.message import EmailMessage

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    has_request_context,
    jsonify,
    redirect,
    render_template_string,
    request,
    url_for,
)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

logger = logging.getLogger("drive_manager")

MAX_TENTATIVAS = 10  # depois disso o arquivo espera um "Tentar de novo" manual

# ── Estado do módulo ─────────────────────────────────────────────────────────
_ctx: dict = {}
DRIVE_LOCK = threading.RLock()  # só uma chamada ao Drive por vez
_estado_lock = threading.Lock()
_ciclo_lock = threading.Lock()
_reconexao_lock = threading.Lock()
_evento = threading.Event()
_mem = {"fora": False}  # espelho em memória do estado (lido a cada request)
_ult = {"check": 0.0, "forcar": False}
_reconexao = {"ativa": False, "ok": None, "msg": "", "inicio": None}
_avisos = {"smtp_logado": False}
_worker = {"iniciado": False}


# ── Utilidades ───────────────────────────────────────────────────────────────
def _agora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _cfg_int(nome: str, padrao: int) -> int:
    try:
        return max(1, int(os.getenv(nome, padrao)))
    except (TypeError, ValueError):
        return padrao


def _drive_configurado() -> bool:
    root = os.getenv("DRIVE_ROOT_FOLDER_ID", "").strip()
    return bool(root) and root != "COLE_O_ID_DA_PASTA_RAIZ_AQUI"


def _resumo_erro(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:300]


def esta_fora() -> bool:
    """True quando o Drive está marcado como fora do ar (usado pelo app)."""
    return bool(_mem["fora"])


# ── Banco ────────────────────────────────────────────────────────────────────
def _conn():
    c = sqlite3.connect(_ctx["database"], timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout = 30000")
    c.execute("PRAGMA foreign_keys = ON")
    return c


@contextmanager
def _escrita():
    """Transação curta de escrita, serializada com o lock de escrita do app."""
    lock = _ctx.get("write_lock") or threading.Lock()
    with lock:
        c = _conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
        finally:
            c.close()


def _criar_tabelas():
    c = _conn()
    try:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS drive_status (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                estado TEXT NOT NULL DEFAULT 'ok',
                tipo TEXT, desde TEXT, ultimo_erro TEXT,
                falhas INTEGER NOT NULL DEFAULT 0,
                alerta_enviado_em TEXT, ultimo_ok TEXT, ultima_checagem TEXT
            );
            INSERT OR IGNORE INTO drive_status (id) VALUES (1);
            CREATE TABLE IF NOT EXISTS fila_drive (
                documento_id INTEGER PRIMARY KEY,
                tentativas INTEGER NOT NULL DEFAULT 0,
                ultimo_erro TEXT, proxima_tentativa TEXT, atualizado_em TEXT
            );
            """
        )
        row = c.execute("SELECT estado FROM drive_status WHERE id=1").fetchone()
        _mem["fora"] = bool(row and row["estado"] == "fora")
    finally:
        c.close()


def ler_estado() -> dict:
    c = _conn()
    try:
        return dict(c.execute("SELECT * FROM drive_status WHERE id=1").fetchone())
    finally:
        c.close()


# ── Proteção das chamadas ao Drive ───────────────────────────────────────────
def _com_lock(fn):
    @functools.wraps(fn)
    def envoltorio(*a, **k):
        with DRIVE_LOCK:
            return fn(*a, **k)

    return envoltorio


def _instalar_bloqueio(drv):
    """
    1) Serializa as chamadas de rede ao Drive. O cliente do Google (httplib2)
       NÃO é seguro para várias threads ao mesmo tempo, e agora existe uma
       thread extra (a fila). Sem isso, requisições e fila poderiam usar a
       mesma conexão simultaneamente.
    2) Com o Drive marcado como fora, drive_disponivel() responde False na hora:
       o app salva o anexo localmente sem tentar (e sem esperar timeout).
    """
    if getattr(drv, "_dm_instalado", False):
        return
    for nome in (
        "upload_documento", "deletar_arquivo", "deletar_pasta_aluno",
        "verificar_existencia", "obter_pasta_aluno", "obter_subpasta",
        "carregar_credenciais",
    ):
        fn = getattr(drv, nome, None)
        if callable(fn):
            setattr(drv, nome, _com_lock(fn))

    original = drv.drive_disponivel

    @functools.wraps(original)
    def drive_disponivel():
        if _mem["fora"]:
            if (
                has_request_context()
                and request.method == "POST"
                and any(f and f.filename for f in request.files.values())
            ):
                g._dm_aviso_local = True  # o after_request avisa o usuário
            return False
        return original()

    drv.drive_disponivel = drive_disponivel
    drv._dm_instalado = True


# ── Diagnóstico do Drive ─────────────────────────────────────────────────────
def _classificar(exc: BaseException) -> str:
    """'auth' / 'config' = precisa de uma pessoa; 'rede' = tende a voltar sozinho."""
    txt = str(exc).lower()
    try:
        from google.auth.exceptions import RefreshError, TransportError
    except Exception:  # pragma: no cover
        RefreshError = TransportError = ()
    try:
        from googleapiclient.errors import HttpError
    except Exception:  # pragma: no cover
        HttpError = ()

    if (RefreshError and isinstance(exc, RefreshError)) or any(
        s in txt for s in ("invalid_grant", "invalid_client", "unauthorized_client")
    ):
        return "auth"
    if isinstance(exc, FileNotFoundError) or any(
        s in txt for s in ("nenhum token.json", "client_secret", "token.json")
    ):
        return "config"
    if HttpError and isinstance(exc, HttpError):
        status = getattr(getattr(exc, "resp", None), "status", 0)
        if status == 401:
            return "auth"
        if status == 404:
            return "config"
        if status == 403 and "ratelimit" not in txt and "quota" not in txt:
            return "auth"
        return "rede"
    if TransportError and isinstance(exc, TransportError):
        return "rede"
    if isinstance(exc, (socket.timeout, ssl.SSLError, ConnectionError, OSError)):
        return "rede"
    return "rede"


def _checar_drive():
    """None = Drive não configurado; senão (ok, tipo, mensagem)."""
    if not _drive_configurado():
        return None
    drv = _ctx["drive"]
    root = os.getenv("DRIVE_ROOT_FOLDER_ID").strip()
    with DRIVE_LOCK:
        try:
            # drive_service guarda a PRIMEIRA falha para sempre; limpamos para
            # poder detectar a recuperação sem reiniciar o sistema.
            if getattr(drv, "_drive_service", None) is None:
                if hasattr(drv, "_auth_tentada"):
                    drv._auth_tentada = False
                if hasattr(drv, "_auth_erro"):
                    drv._auth_erro = None
            service = drv.get_drive_service()
            service.files().get(
                fileId=root, fields="id", supportsAllDrives=True
            ).execute()
            return (True, None, None)
        except Exception as exc:
            return (False, _classificar(exc), _resumo_erro(exc))


def _registrar_resultado(ok: bool, tipo=None, msg=None):
    agora = _agora()
    enviar = False
    desde = None
    with _estado_lock:
        c = _conn()
        try:
            st = dict(c.execute("SELECT * FROM drive_status WHERE id=1").fetchone())
            if ok:
                if st["estado"] == "fora":
                    logger.warning("Drive restabelecido (estava fora desde %s).", st["desde"])
                c.execute(
                    "UPDATE drive_status SET estado='ok', tipo=NULL, desde=NULL, "
                    "ultimo_erro=NULL, falhas=0, alerta_enviado_em=NULL, "
                    "ultimo_ok=?, ultima_checagem=? WHERE id=1",
                    (agora, agora),
                )
                if st["estado"] == "fora":
                    c.execute("UPDATE fila_drive SET proxima_tentativa=NULL")  # envia já
                _mem["fora"] = False
            else:
                falhas = st["falhas"] + 1
                critico = tipo in ("auth", "config")
                fora = (
                    st["estado"] == "fora"
                    or critico
                    or falhas >= _cfg_int("DRIVE_ALERTA_FALHAS_REDE", 3)
                )
                desde = st["desde"] or (agora if fora else None)
                c.execute(
                    "UPDATE drive_status SET estado=?, tipo=?, desde=?, ultimo_erro=?, "
                    "falhas=?, ultima_checagem=? WHERE id=1",
                    ("fora" if fora else "ok", tipo, desde, msg, falhas, agora),
                )
                _mem["fora"] = fora
                if fora and st["estado"] != "fora":
                    logger.error("Drive FORA DO AR (%s): %s", tipo, msg)
                enviar = fora and not st["alerta_enviado_em"]
        finally:
            c.close()
    if enviar:
        _enviar_alerta_queda(tipo, msg, desde)


# ── E-mail ───────────────────────────────────────────────────────────────────
def _smtp_configurado() -> bool:
    return bool(os.getenv("SMTP_HOST", "").strip() and _destinatarios())


def _destinatarios() -> list:
    return [e.strip() for e in os.getenv("ALERTA_EMAIL_PARA", "").split(",") if e.strip()]


def _enviar_email(assunto: str, corpo: str) -> bool:
    host = os.getenv("SMTP_HOST", "").strip()
    porta = _cfg_int("SMTP_PORT", 587)
    usuario = os.getenv("SMTP_USER", "").strip()
    senha = os.getenv("SMTP_PASSWORD", "")
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = os.getenv("SMTP_FROM", "").strip() or usuario or "matriculas@localhost"
    msg["To"] = ", ".join(_destinatarios())
    msg.set_content(corpo)
    try:
        ctx = ssl.create_default_context()
        if porta == 465:
            s = smtplib.SMTP_SSL(host, porta, timeout=30, context=ctx)
        else:
            s = smtplib.SMTP(host, porta, timeout=30)
            if os.getenv("SMTP_STARTTLS", "1") != "0":
                s.starttls(context=ctx)
        try:
            if usuario:
                s.login(usuario, senha)
            s.send_message(msg)
        finally:
            try:
                s.quit()
            except Exception:
                pass
        return True
    except Exception as exc:
        logger.error("Falha ao enviar e-mail (%s:%s): %s", host, porta, _resumo_erro(exc))
        return False


def _enviar_alerta_queda(tipo, msg, desde):
    if not _smtp_configurado():
        if not _avisos["smtp_logado"]:
            logger.warning(
                "Drive caiu, mas o e-mail NÃO foi enviado: configure SMTP_HOST e "
                "ALERTA_EMAIL_PARA no .env."
            )
            _avisos["smtp_logado"] = True
        return
    host = socket.gethostname()
    pend = resumo_fila(limite_lista=0)["pendentes"]
    if tipo in ("auth", "config"):
        causa = "autenticação/credenciais (alguém precisa refazer o login no Google)"
        acao = (
            "O que fazer:\n"
            "  1. No computador do sistema, abra  http://localhost:5000/admin/drive\n"
            "  2. Clique em 'Reconectar Drive' e faça o login na conta dona da pasta.\n"
            "  (Se a mensagem técnica citar 'invalid_client', envie antes o novo "
            "client_secret.json na mesma página.)"
        )
    else:
        causa = "conexão (internet fora ou instabilidade do Google)"
        acao = (
            "O que fazer: normalmente nada — o sistema testa de novo sozinho e "
            "envia os arquivos pendentes quando o Drive voltar. Se persistir por "
            "horas, verifique a internet do computador."
        )
    corpo = (
        "O Google Drive parou de responder ao Sistema de Matrículas.\n\n"
        f"Desde:        {desde}\n"
        f"Computador:   {host}\n"
        f"Causa:        {causa}\n"
        f"Detalhe:      {msg}\n"
        f"Arquivos aguardando envio: {pend}\n\n"
        "Enquanto isso o sistema continua funcionando: os anexos novos ficam "
        "guardados no computador (pasta uploads) e sobem sozinhos quando o Drive voltar.\n\n"
        f"{acao}\n\n"
        "Este é o único aviso desta queda; não haverá novo e-mail quando o Drive voltar."
    )
    if _enviar_email(f"[Matrículas] Google Drive FORA DO AR — {host}", corpo):
        c = _conn()
        try:
            c.execute(
                "UPDATE drive_status SET alerta_enviado_em=? WHERE id=1", (_agora(),)
            )
        finally:
            c.close()
        logger.warning("E-mail de alerta enviado para %s.", ", ".join(_destinatarios()))


# ── Fila de envio ────────────────────────────────────────────────────────────
_SQL_PENDENTES = """
    SELECT d.id, d.aluno_id, d.campo, d.nome, a.nome_completo,
           (SELECT ano  FROM matricula WHERE aluno_id = a.id ORDER BY id DESC LIMIT 1) AS ano,
           (SELECT sala FROM matricula WHERE aluno_id = a.id ORDER BY id DESC LIMIT 1) AS sala
      FROM documento d JOIN aluno a ON a.id = d.aluno_id
     WHERE d.drive_id IS NULL OR d.drive_id = ''
     ORDER BY d.id
"""


def _caminho_local(r) -> str:
    # Mesma regra do processar_uploads() do app: {aluno_id}_{campo}_{nome original}
    nome = secure_filename(f"{r['aluno_id']}_{r['campo']}_{r['nome']}")
    return os.path.join(_ctx["upload_folder"], nome)


def resumo_fila(limite_lista: int = 30) -> dict:
    c = _conn()
    try:
        rows = c.execute(_SQL_PENDENTES).fetchall()
        filas = {r["documento_id"]: dict(r) for r in c.execute("SELECT * FROM fila_drive")}
    finally:
        c.close()
    itens, sem_arquivo, com_erro = [], 0, 0
    for r in rows:
        if not os.path.isfile(_caminho_local(r)):
            sem_arquivo += 1
            continue
        f = filas.get(r["id"], {})
        if f.get("tentativas", 0) >= MAX_TENTATIVAS:
            com_erro += 1
        itens.append(
            {
                "id": r["id"], "aluno": r["nome_completo"], "campo": r["campo"],
                "arquivo": r["nome"], "tentativas": f.get("tentativas", 0),
                "ultimo_erro": f.get("ultimo_erro") or "",
            }
        )
    return {
        "pendentes": len(itens), "com_erro": com_erro,
        "sem_arquivo": sem_arquivo, "itens": itens[:limite_lista],
    }


def _anotar_falha(doc_id: int, exc: BaseException):
    c = _conn()
    try:
        row = c.execute(
            "SELECT tentativas FROM fila_drive WHERE documento_id=?", (doc_id,)
        ).fetchone()
        n = (row["tentativas"] if row else 0) + 1
        proxima = (datetime.now() + timedelta(minutes=min(2 ** n, 360))).strftime("%Y-%m-%d %H:%M:%S")
        c.execute(
            "INSERT INTO fila_drive (documento_id, tentativas, ultimo_erro, proxima_tentativa, atualizado_em) "
            "VALUES (?,?,?,?,?) ON CONFLICT(documento_id) DO UPDATE SET "
            "tentativas=excluded.tentativas, ultimo_erro=excluded.ultimo_erro, "
            "proxima_tentativa=excluded.proxima_tentativa, atualizado_em=excluded.atualizado_em",
            (doc_id, n, _resumo_erro(exc), proxima, _agora()),
        )
    finally:
        c.close()


def _finalizar_envio(doc_id: int, res: dict, caminho: str):
    with _escrita() as c:
        cur = c.execute(
            "UPDATE documento SET drive_id=?, drive_url=?, subpasta=COALESCE(?, subpasta) "
            "WHERE id=? AND (drive_id IS NULL OR drive_id='')",
            (res.get("drive_id"), res.get("drive_url"), res.get("subpasta"), doc_id),
        )
        alterou = cur.rowcount
        c.execute("DELETE FROM fila_drive WHERE documento_id=?", (doc_id,))
    if not alterou:
        # O documento foi excluído/alterado enquanto subia: não deixa órfão no Drive.
        try:
            _ctx["drive"].deletar_arquivo(res["drive_id"])
        except Exception as exc:
            logger.warning("Não consegui remover envio órfão do Drive: %s", _resumo_erro(exc))
        return
    if os.getenv("DRIVE_APAGAR_LOCAL_APOS_ENVIO", "0") == "1" and os.path.isfile(caminho):
        pasta = os.path.join(_ctx["upload_folder"], "enviados")
        os.makedirs(pasta, exist_ok=True)
        destino = os.path.join(pasta, os.path.basename(caminho))
        if os.path.exists(destino):
            destino = f"{destino}.{int(time.time())}"
        shutil.move(caminho, destino)


def processar_fila(limite: int = None) -> dict:
    out = {"enviados": 0, "falhas": 0}
    if not _drive_configurado() or _mem["fora"]:
        return out
    limite = limite or _cfg_int("DRIVE_FILA_LOTE", 10)
    drv = _ctx["drive"]
    c = _conn()
    try:
        rows = c.execute(_SQL_PENDENTES).fetchall()
        filas = {r["documento_id"]: dict(r) for r in c.execute("SELECT * FROM fila_drive")}
        c.execute("DELETE FROM fila_drive WHERE documento_id NOT IN (SELECT id FROM documento)")
    finally:
        c.close()

    agora = _agora()
    rede_seguidas = 0
    for r in rows:
        if out["enviados"] + out["falhas"] >= limite:
            break
        caminho = _caminho_local(r)
        if not os.path.isfile(caminho):
            continue
        f = filas.get(r["id"])
        if f and (f["tentativas"] >= MAX_TENTATIVAS or (f["proxima_tentativa"] or "") > agora):
            continue
        try:
            with open(caminho, "rb") as fh:
                res = drv.upload_documento(
                    file_stream=fh,
                    filename=r["nome"],
                    campo=r["campo"],
                    ano=str(r["ano"] or "SEM_ANO"),
                    sala=str(r["sala"] or "SEM_SALA"),
                    nome_aluno=r["nome_completo"],
                )
        except Exception as exc:
            out["falhas"] += 1
            tipo = _classificar(exc)
            logger.warning("Fila: falha ao enviar '%s' (%s): %s", r["nome"], tipo, _resumo_erro(exc))
            if tipo in ("auth", "config"):
                # A culpa é do login do Drive, não do arquivo: não conta tentativa.
                _registrar_resultado(False, tipo, _resumo_erro(exc))
                break
            _anotar_falha(r["id"], exc)
            rede_seguidas += 1
            if rede_seguidas >= 2:  # evita esperar timeout em cada arquivo
                break
            continue
        rede_seguidas = 0
        _finalizar_envio(r["id"], res, caminho)
        out["enviados"] += 1
        logger.info("Fila: '%s' (aluno %s) enviado ao Drive.", r["nome"], r["aluno_id"])
    return out


def resetar_tentativas():
    c = _conn()
    try:
        c.execute("UPDATE fila_drive SET tentativas=0, proxima_tentativa=NULL")
    finally:
        c.close()


# ── Ciclo automático ─────────────────────────────────────────────────────────
def ciclo(forcar: bool = False):
    """Um passo da rotina: testa o Drive (se for a hora) e esvazia a fila."""
    if not _drive_configurado():
        return
    with _ciclo_lock:
        agora = time.monotonic()
        intervalo = _cfg_int("DRIVE_CHECK_MINUTOS", 5) * 60
        if forcar or agora - _ult["check"] >= intervalo:
            r = _checar_drive()
            _ult["check"] = agora
            if r is not None:
                _registrar_resultado(*r)
        if not _mem["fora"]:
            processar_fila()


def solicitar_ciclo(forcar: bool = True):
    _ult["forcar"] = forcar
    _evento.set()


def _loop():
    time.sleep(5)  # deixa o sistema terminar de subir
    while True:
        try:
            forcar, _ult["forcar"] = _ult["forcar"], False
            ciclo(forcar)
        except Exception:
            logger.exception("Erro no ciclo do drive_manager")
        _evento.wait(timeout=60)
        _evento.clear()


def _iniciar_worker():
    if _worker["iniciado"]:
        return
    _worker["iniciado"] = True
    threading.Thread(target=_loop, name="drive_manager", daemon=True).start()


# ── Reconexão (C) ────────────────────────────────────────────────────────────
def _criar_flow(drv):
    from google_auth_oauthlib.flow import InstalledAppFlow

    return InstalledAppFlow.from_client_secrets_file(drv.CLIENT_SECRET_FILE, drv.SCOPES)


def _backup_arquivo(caminho: str):
    if os.path.exists(caminho):
        shutil.copy2(caminho, f"{caminho}.bak_{datetime.now():%Y%m%d_%H%M%S}")
        antigos = sorted(
            f for f in os.listdir(os.path.dirname(caminho) or ".")
            if f.startswith(os.path.basename(caminho) + ".bak_")
        )
        for velho in antigos[:-5]:  # mantém só os 5 mais recentes
            try:
                os.remove(os.path.join(os.path.dirname(caminho) or ".", velho))
            except OSError:
                pass


def _gravar_atomico(caminho: str, conteudo: str):
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(conteudo)
    os.replace(tmp, caminho)


def _reconexao_worker():
    drv = _ctx["drive"]
    try:
        if not os.path.exists(drv.CLIENT_SECRET_FILE):
            raise FileNotFoundError("client_secret.json não encontrado — envie-o nesta página.")
        flow = _criar_flow(drv)
        kwargs = dict(
            port=0,
            open_browser=True,
            authorization_prompt_message="Abrindo o navegador para login no Google...",
            success_message="Drive reconectado! Pode fechar esta aba e voltar ao sistema.",
        )
        try:
            creds = flow.run_local_server(timeout_seconds=300, **kwargs)
        except TypeError:  # versões antigas do google-auth-oauthlib
            creds = flow.run_local_server(**kwargs)
        _backup_arquivo(drv.TOKEN_FILE)
        _gravar_atomico(drv.TOKEN_FILE, creds.to_json())
        with DRIVE_LOCK:
            drv._drive_service = None
            if hasattr(drv, "_auth_tentada"):
                drv._auth_tentada = False
            if hasattr(drv, "_auth_erro"):
                drv._auth_erro = None
        r = _checar_drive()
        if r is not None:
            _registrar_resultado(*r)
        if r is not None and not r[0]:
            raise RuntimeError(f"Login feito, mas o Drive ainda não responde: {r[2]}")
        _reconexao.update(ok=True, msg="Drive reconectado com sucesso. Arquivos pendentes serão enviados.")
        logger.warning("Drive reconectado pela página de administração.")
        solicitar_ciclo(forcar=False)
    except Exception as exc:
        logger.error("Reconexão do Drive falhou: %s", _resumo_erro(exc))
        _reconexao.update(ok=False, msg=f"Não foi possível reconectar: {exc}")
    finally:
        _reconexao["ativa"] = False


def iniciar_reconexao() -> bool:
    with _reconexao_lock:
        if _reconexao["ativa"]:
            return False
        _reconexao.update(
            ativa=True, ok=None, inicio=_agora(),
            msg="Aguardando o login no navegador do computador onde o sistema está instalado...",
        )
    threading.Thread(target=_reconexao_worker, name="drive_reconectar", daemon=True).start()
    return True


# ── Página de administração ──────────────────────────────────────────────────
bp = Blueprint("drive_admin", __name__, url_prefix="/admin/drive")


def _eh_admin() -> bool:
    lista = [u.strip().lower() for u in os.getenv("ADMIN_USERS", "").split(",") if u.strip()]
    if not lista:
        return True
    return (getattr(current_user, "username", "") or "").lower() in lista


def admin_required(f):
    @functools.wraps(f)
    @login_required
    def envoltorio(*a, **k):
        if not _eh_admin():
            abort(403)
        return f(*a, **k)

    return envoltorio


def _csrf() -> str:
    try:
        from flask_wtf.csrf import generate_csrf

        return generate_csrf()
    except Exception:
        return ""


def _estado_publico() -> dict:
    st = ler_estado()
    return {
        "configurado": _drive_configurado(),
        "fora": bool(_mem["fora"]),
        "tipo": st["tipo"], "desde": st["desde"], "ultimo_erro": st["ultimo_erro"],
        "ultimo_ok": st["ultimo_ok"], "ultima_checagem": st["ultima_checagem"],
        "alerta_enviado_em": st["alerta_enviado_em"],
        "reconexao": dict(_reconexao),
        "fila": resumo_fila(),
        "email_configurado": _smtp_configurado(),
    }


@bp.get("/")
@admin_required
def index():
    d = _estado_publico()
    rotulos = getattr(_ctx["drive"], "CAMPO_NOME_DISPLAY", {})
    return render_template_string(
        _TEMPLATE, d=d, csrf=_csrf(), rotulos=rotulos,
        destinos=", ".join(_destinatarios()),
        admins=os.getenv("ADMIN_USERS", "").strip(),
    )


@bp.get("/status.json")
@admin_required
def status_json():
    return jsonify(_estado_publico())


@bp.post("/verificar")
@admin_required
def verificar():
    solicitar_ciclo(forcar=True)
    flash("Verificação solicitada. Atualize a página em alguns segundos.", "info")
    return redirect(url_for("drive_admin.index"))


@bp.post("/reconectar")
@admin_required
def reconectar():
    if iniciar_reconexao():
        flash(
            "Uma janela de login do Google vai abrir NO COMPUTADOR ONDE O SISTEMA ESTÁ "
            "INSTALADO. Entre com a conta dona da pasta do Drive.",
            "info",
        )
    else:
        flash("Já existe uma reconexão em andamento.", "warning")
    return redirect(url_for("drive_admin.index"))


@bp.post("/enviar_pendentes")
@admin_required
def enviar_pendentes():
    solicitar_ciclo(forcar=True)
    flash("Envio dos pendentes solicitado.", "info")
    return redirect(url_for("drive_admin.index"))


@bp.post("/resetar_fila")
@admin_required
def resetar_fila():
    resetar_tentativas()
    solicitar_ciclo(forcar=False)
    flash("Tentativas zeradas; os arquivos com erro serão enviados de novo.", "info")
    return redirect(url_for("drive_admin.index"))


@bp.post("/email_teste")
@admin_required
def email_teste():
    if not _smtp_configurado():
        flash("E-mail não configurado: defina SMTP_HOST e ALERTA_EMAIL_PARA no .env.", "danger")
    elif _enviar_email(
        f"[Matrículas] Teste do alerta — {socket.gethostname()}",
        "Este é um e-mail de teste. Você só receberá o alerta real se o Google Drive cair.",
    ):
        flash(f"E-mail de teste enviado para {', '.join(_destinatarios())}.", "success")
    else:
        flash("Falha ao enviar o e-mail de teste. Veja o servidor.log.", "danger")
    return redirect(url_for("drive_admin.index"))


@bp.post("/client_secret")
@admin_required
def enviar_client_secret():
    drv = _ctx["drive"]
    arq = request.files.get("arquivo")
    if not arq or not arq.filename:
        flash("Selecione o arquivo client_secret.json.", "warning")
        return redirect(url_for("drive_admin.index"))
    try:
        dados = json.loads(arq.read(50_000).decode("utf-8-sig"))
        inst = dados.get("installed")
        obrigatorios = ("client_id", "client_secret", "auth_uri", "token_uri")
        if not isinstance(inst, dict) or not all(inst.get(k) for k in obrigatorios):
            raise ValueError(
                "o arquivo não é um client_secret.json do tipo 'Aplicativo para computador' (Desktop app)"
            )
    except Exception as exc:
        flash(f"Arquivo recusado: {exc}", "danger")
        return redirect(url_for("drive_admin.index"))
    _backup_arquivo(drv.CLIENT_SECRET_FILE)
    _gravar_atomico(drv.CLIENT_SECRET_FILE, json.dumps(dados, indent=2))
    logger.warning(
        "client_secret.json substituído por %s.", getattr(current_user, "username", "?")
    )
    flash("client_secret.json atualizado. Agora clique em 'Reconectar Drive'.", "success")
    return redirect(url_for("drive_admin.index"))


# Avisa na tela quando um anexo foi guardado só no computador por causa do Drive fora.
def _after_request(resp):
    if getattr(g, "_dm_aviso_local", False):
        flash(
            "O Google Drive está fora do ar: os anexos foram guardados no computador "
            "e serão enviados ao Drive automaticamente quando ele voltar.",
            "warning",
        )
    return resp


# ── Inicialização ────────────────────────────────────────────────────────────
def init(app, drive_module, database_path: str, upload_folder: str, write_lock=None):
    _ctx.update(
        drive=drive_module, database=database_path,
        upload_folder=upload_folder, write_lock=write_lock,
    )
    _criar_tabelas()
    _instalar_bloqueio(drive_module)
    if "drive_admin" not in app.blueprints:
        app.register_blueprint(bp)
        app.after_request(_after_request)
    if os.getenv("DRIVE_MANAGER_WORKER", "1") != "0":
        _iniciar_worker()
    logger.info(
        "drive_manager iniciado (checagem a cada %s min; e-mail %s).",
        _cfg_int("DRIVE_CHECK_MINUTOS", 5),
        "configurado" if _smtp_configurado() else "NÃO configurado",
    )


_TEMPLATE = """{% extends "base.html" %}
{% block titulo %}Google Drive — contingência{% endblock %}
{% block conteudo %}
<div class="container my-4" style="max-width: 980px">
  <h3 class="mb-3">Google Drive — status e contingência</h3>

  {% if not d.configurado %}
    <div class="alert alert-secondary">O Drive não está configurado neste computador
      (<code>DRIVE_ROOT_FOLDER_ID</code> vazio no <code>.env</code>). Nada a fazer aqui.</div>
  {% elif d.fora %}
    <div class="alert alert-danger">
      <strong>Drive FORA DO AR</strong> desde {{ d.desde or '—' }}
      ({{ 'login/credenciais' if d.tipo in ('auth','config') else 'conexão' }}).<br>
      <small>{{ d.ultimo_erro }}</small><br>
      O sistema continua funcionando: os anexos novos ficam guardados no computador.
    </div>
  {% else %}
    <div class="alert alert-success"><strong>Drive funcionando.</strong>
      Último teste: {{ d.ultima_checagem or 'ainda não testado' }}.</div>
  {% endif %}

  {% if d.reconexao.msg %}
    <div class="alert {{ 'alert-info' if d.reconexao.ativa else ('alert-success' if d.reconexao.ok else 'alert-warning') }}"
         id="msg-reconexao">{{ d.reconexao.msg }}</div>
  {% endif %}

  <div class="d-flex flex-wrap gap-2 mb-4">
    <form method="post" action="{{ url_for('drive_admin.verificar') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <button class="btn btn-outline-primary">Verificar agora</button></form>
    <form method="post" action="{{ url_for('drive_admin.reconectar') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <button class="btn btn-warning" {{ 'disabled' if d.reconexao.ativa }}>Reconectar Drive</button></form>
    <form method="post" action="{{ url_for('drive_admin.enviar_pendentes') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <button class="btn btn-outline-secondary">Enviar pendentes agora</button></form>
    <form method="post" action="{{ url_for('drive_admin.email_teste') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <button class="btn btn-outline-secondary">Enviar e-mail de teste</button></form>
  </div>

  <div class="card mb-4"><div class="card-body">
    <h5>Reconectar o Drive</h5>
    <p class="mb-1">Use quando o Drive estiver fora por <strong>login/credenciais</strong>.
    Ao clicar em <em>Reconectar Drive</em>, o navegador abre <strong>no computador onde o sistema está
    instalado</strong> (não no computador de quem clicou). Entre com a conta Google dona da pasta e aceite.</p>
    <p class="text-muted small mb-0">Se o erro citar <code>invalid_client</code>, envie primeiro um
    <code>client_secret.json</code> novo (Google Cloud Console → Credenciais → cliente OAuth →
    tipo "Aplicativo para computador") e depois clique em Reconectar.</p>
    <form class="row g-2 mt-2" method="post" enctype="multipart/form-data"
          action="{{ url_for('drive_admin.enviar_client_secret') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <div class="col-auto"><input class="form-control form-control-sm" type="file" name="arquivo" accept=".json"></div>
      <div class="col-auto"><button class="btn btn-sm btn-outline-danger">Enviar client_secret.json</button></div>
    </form>
  </div></div>

  <h5>Fila de envio ao Drive</h5>
  <p>
    <span class="badge text-bg-primary">{{ d.fila.pendentes }} aguardando</span>
    <span class="badge text-bg-danger">{{ d.fila.com_erro }} com erro (parados)</span>
    <span class="badge text-bg-secondary">{{ d.fila.sem_arquivo }} sem arquivo no computador</span>
  </p>
  {% if d.fila.itens %}
  <div class="table-responsive"><table class="table table-sm table-striped">
    <thead><tr><th>Aluno</th><th>Documento</th><th>Arquivo</th><th>Tentativas</th><th>Último erro</th></tr></thead>
    <tbody>{% for i in d.fila.itens %}
      <tr><td>{{ i.aluno }}</td><td>{{ rotulos.get(i.campo, i.campo) }}</td><td>{{ i.arquivo }}</td>
          <td>{{ i.tentativas }}</td><td class="small text-danger">{{ i.ultimo_erro }}</td></tr>
    {% endfor %}</tbody></table></div>
  {% endif %}
  {% if d.fila.com_erro %}
    <form method="post" action="{{ url_for('drive_admin.resetar_fila') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf }}">
      <button class="btn btn-sm btn-outline-danger">Tentar de novo os que pararam</button></form>
  {% endif %}

  <hr>
  <p class="text-muted small">
    E-mail de alerta: {{ ('enviado para ' ~ destinos) if d.email_configurado else 'NÃO configurado (SMTP_HOST / ALERTA_EMAIL_PARA no .env)' }}.
    Você recebe 1 e-mail por queda e nenhum quando o Drive volta.
    Acesso a esta página: {{ admins if admins else 'qualquer usuário logado (defina ADMIN_USERS no .env para restringir)' }}.
  </p>
</div>
{% if d.reconexao.ativa %}
<script>
  // enquanto o login do Google não termina, confere o andamento
  var t = setInterval(function () {
    fetch("{{ url_for('drive_admin.status_json') }}").then(function (r) { return r.json(); })
      .then(function (j) { if (!j.reconexao.ativa) { clearInterval(t); location.reload(); } });
  }, 3000);
</script>
{% endif %}
{% endblock %}
"""
