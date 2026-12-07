import csv
import hmac
import html
import io
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import secrets
import smtplib
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from flask import Flask, render_template, jsonify, request, send_file, send_from_directory, redirect, url_for, flash, session
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.middleware.proxy_fix import ProxyFix
import config
import database
import report

# ── Pastas do projeto ────────────────────────────────────────────────────────
_DIR_SCRIPT = Path(__file__).resolve().parent
_DIR_PROJETO = _DIR_SCRIPT.parent
PASTA_EXPORTACOES = _DIR_PROJETO / "Exportações"
PASTA_EXPORTACOES.mkdir(exist_ok=True)
PASTA_LOGS = _DIR_PROJETO / "Logs"
PASTA_LOGS.mkdir(exist_ok=True)
PASTA_ASSET = _DIR_SCRIPT / "asset"
PASTA_FONTES = _DIR_SCRIPT / "fonts"
_EXTENSOES_FONTE_PERMITIDAS = {".ttf", ".otf", ".woff", ".woff2"}

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG if config.FLASK_DEBUG else logging.INFO,
    format="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

security_log = logging.getLogger("budgetcontrol.security")
if not security_log.handlers:
    try:
        _sec_handler = RotatingFileHandler(
            PASTA_LOGS / "security.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        _sec_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)-8s] %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        security_log.addHandler(_sec_handler)
    except Exception as _sec_err:
        log.warning(f"Não foi possível inicializar arquivo Logs/security.log: {_sec_err}")

app = Flask(__name__)
if config.TRUSTED_PROXY_COUNT > 0:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=config.TRUSTED_PROXY_COUNT,
        x_proto=config.TRUSTED_PROXY_COUNT,
        x_host=config.TRUSTED_PROXY_COUNT,
    )
app.secret_key = config.SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE
app.config["REMEMBER_COOKIE_HTTPONLY"] = True
app.config["REMEMBER_COOKIE_SAMESITE"] = "Lax"
app.config["REMEMBER_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800  # 7 dias para arquivos estáticos (/static/css/style.css)

# ── Rate Limiting (Redis Distribuído Opcional + Fallback em Memória) ─────────
_rate_limit_lock = threading.Lock()
_rate_limit_buckets: dict[str, list[float]] = {}
_RATE_LIMIT_MAX_KEYS = 5000

_redis_lock = threading.Lock()
_redis_client = None
_redis_pid: int | None = None
_redis_init_failed = False

_REDIS_RL_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return current
"""


def _obter_redis_client():
    """Retorna cliente Redis fork-safe quando REDIS_URL estiver configurado, ou None para usar memória local."""
    global _redis_client, _redis_pid, _redis_init_failed
    if not config.REDIS_URL or _redis_init_failed:
        return None
    pid_atual = os.getpid()
    if _redis_client is not None and _redis_pid == pid_atual:
        return _redis_client
    with _redis_lock:
        if _redis_client is not None and _redis_pid == pid_atual:
            return _redis_client
        try:
            import redis as _redis_mod
            _redis_client = _redis_mod.Redis.from_url(
                config.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                health_check_interval=30,
            )
            _redis_pid = pid_atual
            log.info("Rate limiting distribuído inicializado com Redis.")
            return _redis_client
        except Exception as e:
            _redis_init_failed = True
            log.warning(f"Redis indisponível para rate limiting (usando fallback em memória): {e}")
            return None


def _obter_ip_cliente() -> str:
    """Retorna o IP do cliente já resolvido com segurança pelo ProxyFix (impede spoof de X-Forwarded-For)."""
    return request.remote_addr or "unknown"


def _registrar_evento_seguranca(evento: str, detalhes: str, nivel: str = "warning") -> None:
    """Registra eventos críticos de segurança (logins suspeitos, CSRF, CORS, 403) em Logs/security.log e stdout."""
    ip = _obter_ip_cliente()
    ua = (request.headers.get("User-Agent") or "-")[:160].replace("\n", " ").replace("\r", " ")
    rota = f"{request.method} {request.path}"
    msg = f"event={evento} ip={ip} route=\"{rota}\" ua=\"{ua}\" {detalhes}"
    if nivel == "error":
        security_log.error(msg)
    elif nivel == "info":
        security_log.info(msg)
    else:
        security_log.warning(msg)


def _verificar_rate_limit(chave: str, max_tentativas: int, janela_segundos: int) -> bool:
    """Retorna True se dentro do limite, False se excedeu a cota na janela de tempo (Redis ou memória)."""
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            chave_redis = f"{config.RATE_LIMIT_KEY_PREFIX}{chave}"
            contagem = int(cliente_redis.eval(_REDIS_RL_LUA, 1, chave_redis, int(janela_segundos)))
            return contagem <= max_tentativas
        except Exception as e:
            log.warning(f"Falha temporária no Redis de rate limiting (fallback em memória): {e}")

    agora = time.monotonic()
    with _rate_limit_lock:
        if len(_rate_limit_buckets) > 1000:
            chaves_expiradas = [
                k for k, ts in _rate_limit_buckets.items()
                if not ts or (agora - ts[-1]) >= janela_segundos
            ]
            for k in chaves_expiradas:
                _rate_limit_buckets.pop(k, None)

            if len(_rate_limit_buckets) >= _RATE_LIMIT_MAX_KEYS:
                mais_antigas = sorted(
                    _rate_limit_buckets.items(),
                    key=lambda item: item[1][-1] if item[1] else 0.0,
                )[: len(_rate_limit_buckets) - _RATE_LIMIT_MAX_KEYS + 100]
                for k, _ in mais_antigas:
                    _rate_limit_buckets.pop(k, None)

        timestamps = _rate_limit_buckets.get(chave, [])
        timestamps = [t for t in timestamps if (agora - t) < janela_segundos]
        if len(timestamps) >= max_tentativas:
            _rate_limit_buckets[chave] = timestamps
            return False
        timestamps.append(agora)
        _rate_limit_buckets[chave] = timestamps
        return True


def _limpar_rate_limit(chave: str) -> None:
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            cliente_redis.delete(f"{config.RATE_LIMIT_KEY_PREFIX}{chave}")
        except Exception:
            pass
    with _rate_limit_lock:
        _rate_limit_buckets.pop(chave, None)


def _gerar_csrf_token() -> str:
    """Gera (ou retorna) o token CSRF criptográfico associado à sessão atual."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def _injetar_csrf_templates():
    """Disponibiliza csrf_token() e empresa_config em todos os templates Jinja2."""
    return {
        "csrf_token": _gerar_csrf_token,
        "empresa_config": database.obter_configuracao_empresa(),
    }


def _url_redirecionamento_segura(destino: str | None) -> bool:
    """Garante que o parâmetro next aponte apenas para caminhos relativos locais (evita Open Redirect)."""
    if not destino:
        return False
    destino = destino.strip()
    if not destino.startswith("/") or destino.startswith("//") or destino.startswith("/\\"):
        return False
    partes = urlsplit(destino)
    return not partes.scheme and not partes.netloc


def _origem_autorizada(origin: str, host_valido: str) -> bool:
    """Verifica se o cabeçalho Origin pertence ao próprio host ou à whitelist explícita ALLOWED_ORIGINS."""
    if not origin or origin == "null":
        return False
    origin_limpa = origin.strip().rstrip("/")
    if origin_limpa in config.ALLOWED_ORIGINS:
        return True
    partes = urlsplit(origin_limpa)
    return partes.scheme in ("http", "https") and partes.netloc == host_valido


@app.before_request
def _proteger_csrf_e_rate_limit_api():
    """Força HTTPS em produção, valida CORS/Origin em /api/*, token CSRF em mutações e rate limit global."""
    if config.FORCE_HTTPS and not config.FLASK_DEBUG and not request.is_secure:
        url_https = request.url.replace("http://", "https://", 1)
        return redirect(url_https, code=301)

    origin = request.headers.get("Origin")
    referer = request.headers.get("Referer")
    host_valido = request.host

    if request.path.startswith("/api/"):
        if origin and not _origem_autorizada(origin, host_valido):
            _registrar_evento_seguranca("cors_blocked", f"origin=\"{origin[:120]}\"")
            return jsonify({"erro": "Requisição bloqueada: origem CORS não autorizada."}), 403

        if request.method == "OPTIONS":
            resp_opt = app.make_response(("", 204))
            return resp_opt

        chave_api = f"api_global:{current_user.id}" if current_user.is_authenticated else f"api_global_ip:{_obter_ip_cliente()}"
        if not _verificar_rate_limit(chave_api, max_tentativas=120, janela_segundos=60):
            _registrar_evento_seguranca("api_rate_limit", f"bucket={chave_api}")
            return jsonify({"erro": "Limite de requisições excedido. Aguarde alguns segundos e tente novamente."}), 429

    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        if origin:
            if not _origem_autorizada(origin, host_valido):
                _registrar_evento_seguranca("csrf_invalid_origin", f"origin=\"{origin[:120]}\"")
                return jsonify({"erro": "Requisição bloqueada: origem inválida (CSRF)."}), 403
        elif referer:
            if urlsplit(referer).netloc != host_valido:
                _registrar_evento_seguranca("csrf_invalid_referer", f"referer=\"{referer[:120]}\"")
                return jsonify({"erro": "Requisição bloqueada: referenciador inválido (CSRF)."}), 403

        token_sessao = session.get("_csrf_token")
        token_enviado = request.headers.get("X-CSRF-Token") or request.form.get("_csrf_token")
        if not token_sessao or not token_enviado or not hmac.compare_digest(str(token_sessao), str(token_enviado)):
            _registrar_evento_seguranca("csrf_invalid_token", "reason=missing_or_mismatch")
            return jsonify({"erro": "Requisição bloqueada: token CSRF ausente ou inválido."}), 403


@app.after_request
def _aplicar_headers_seguranca(response):
    """Adiciona cabeçalhos HTTP de segurança (incluindo CSP, HSTS, COOP/CORP e CORS estrito) e políticas de cache."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "object-src 'none'",
    )
    if not config.FLASK_DEBUG and (request.is_secure or config.SESSION_COOKIE_SECURE or config.FORCE_HTTPS):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    origin = (request.headers.get("Origin") or "").strip().rstrip("/")
    if origin and origin in config.ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
        vary_orig = response.headers.get("Vary", "")
        if "origin" not in vary_orig.lower():
            response.headers["Vary"] = f"{vary_orig}, Origin".lstrip(", ")

    if request.path.startswith("/fonts/") or request.path == "/favicon.ico" or request.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=604800, immutable")
    elif (
        request.path.startswith("/api/")
        or request.path in ("/", "/login", "/logout", "/esqueci-senha")
        or request.path.startswith("/redefinir-senha/")
    ):
        response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        response.headers.setdefault("Pragma", "no-cache")
        vary_atual = response.headers.get("Vary", "")
        if "cookie" not in vary_atual.lower():
            response.headers["Vary"] = f"{vary_atual}, Cookie".lstrip(", ")

    return response


# ── Flask-Login ───────────────────────────────────────────────────────────────

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Faça login para acessar o sistema."


class Usuario(UserMixin):
    """Representa o usuário autenticado na sessão Flask, incluindo suas permissões granulares e versão de sessão."""
    def __init__(self, data: dict):
        self.id = str(data["id"])
        self.username = data["username"]
        self.nome_completo = data["nome_completo"]
        self.email = data.get("email", "")
        self.tipo = data["tipo"]
        self.permissoes = database.normalizar_permissoes(data.get("permissoes"), self.tipo)
        self.session_version = int(data.get("session_version", 1))

    def get_id(self) -> str:
        """Retorna identificador composto (id:session_version) para permitir revogação imediata de sessões."""
        return f"{self.id}:{self.session_version}"

    def tem_permissao(self, chave: str) -> bool:
        """Retorna True se o usuário for admin ou possuir a permissão especificada."""
        if self.tipo == "admin":
            return True
        return bool(self.permissoes.get(chave, False))


@login_manager.user_loader
def load_user(session_id: str):
    """Callback do flask-login: recarrega o usuário e valida a versão da sessão contra o banco."""
    try:
        uid_str, sep, ver_str = str(session_id).partition(":")
        if not sep or not uid_str.isdigit() or not ver_str.isdigit():
            return None
        usuario = database.buscar_usuario_por_username_por_id(int(uid_str))
        if usuario and int(usuario.get("session_version", 1)) == int(ver_str):
            return Usuario(usuario)
    except Exception:
        pass
    return None


# ── Envio de E-mail de Recuperação de Senha (SMTP + Fallback Dev) ────────────

def _montar_url_reset_senha(token: str) -> str:
    """Constrói a URL absoluta para o link de redefinição de senha usando APP_BASE_URL (evita Host Header Injection)."""
    caminho = url_for("redefinir_senha_token", token=token)
    if config.APP_BASE_URL:
        return f"{config.APP_BASE_URL}{caminho}"
    if config.FLASK_DEBUG:
        return url_for("redefinir_senha_token", token=token, _external=True)
    raise RuntimeError(
        "APP_BASE_URL não configurada em produção; recusando gerar link de recuperação a partir do cabeçalho Host."
    )


def _enviar_email_recuperacao_senha(
    destinatario_email: str,
    nome_usuario: str,
    username: str,
    link_reset: str,
    expira_minutos: int,
) -> bool:
    """
    Envia o e-mail de redefinição de senha via SMTP configurado no .env.
    Caso SMTP_HOST não esteja configurado (ambiente de desenvolvimento), registra o link no log.
    """
    assunto = "Redefinição de Senha — Controle de Despesas"
    nome_seguro = html.escape(nome_usuario or username)
    user_seguro = html.escape(username)
    link_seguro = html.escape(link_reset, quote=True)

    corpo_texto = (
        f"Olá, {nome_usuario or username} (@{username})!\n\n"
        f"Recebemos uma solicitação para redefinir a senha da sua conta no Controle de Despesas.\n\n"
        f"Para criar uma nova senha, acesse o link abaixo (válido por {expira_minutos} minutos e de uso único):\n"
        f"{link_reset}\n\n"
        f"Se você não solicitou esta alteração, ignore este e-mail com segurança. Sua senha atual permanecerá ativa.\n"
    )

    corpo_html = f"""\
<!DOCTYPE html>
<html lang="pt-BR">
<body style="margin:0; padding:0; background-color:#f4f4f5; font-family:Arial, Helvetica, sans-serif; color:#18181b;">
  <table width="100%" cellpadding="0" cellspacing="0" style="padding:32px 16px;">
    <tr>
      <td align="center">
        <table width="100%" cellpadding="0" cellspacing="0" style="max-width:520px; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #e4e4e7;">
          <tr>
            <td>
              <h2 style="margin:0 0 12px 0; font-size:20px; color:#09090b;">Redefinição de Senha</h2>
              <p style="margin:0 0 16px 0; font-size:14px; line-height:1.6; color:#3f3f46;">
                Olá, <strong>{nome_seguro}</strong> (usuário: <code>{user_seguro}</code>),
              </p>
              <p style="margin:0 0 24px 0; font-size:14px; line-height:1.6; color:#3f3f46;">
                Recebemos uma solicitação para redefinir a senha da sua conta no <strong>Controle de Despesas</strong>.
                Clique no botão abaixo para definir uma nova senha:
              </p>
              <p style="text-align:center; margin:0 0 24px 0;">
                <a href="{link_seguro}" style="display:inline-block; background:#09090b; color:#ffffff; text-decoration:none; font-weight:700; font-size:14px; padding:12px 28px; border-radius:8px;">
                  Redefinir Minha Senha
                </a>
              </p>
              <p style="margin:0 0 12px 0; font-size:12px; line-height:1.5; color:#71717a;">
                Este link é de <strong>uso único</strong> e expira em <strong>{expira_minutos} minutos</strong>.
                Caso o botão não funcione, copie e cole o endereço abaixo no navegador:
              </p>
              <p style="margin:0 0 20px 0; font-size:12px; word-break:break-all; color:#2563eb;">
                {link_seguro}
              </p>
              <hr style="border:none; border-top:1px solid #e4e4e7; margin:20px 0;" />
              <p style="margin:0; font-size:12px; color:#71717a;">
                Se você não solicitou a redefinição de senha, nenhuma ação é necessária — sua senha atual permanece protegida.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    if not config.SMTP_HOST:
        if config.FLASK_DEBUG:
            log.warning(
                "========================================================================\n"
                f"[MODO DEV / SMTP NÃO CONFIGURADO] Link de recuperação para '{username}' ({destinatario_email}):\n"
                f"  -> {link_reset}\n"
                "  Configure SMTP_HOST, SMTP_PORT, SMTP_USER e SMTP_PASSWORD no .env para envio real por e-mail.\n"
                "========================================================================"
            )
            return True
        log.error(
            f"SMTP_HOST não configurado em produção: e-mail de recuperação para '{username}' não enviado (link suprimido dos logs)."
        )
        return False

    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = config.SMTP_FROM
    msg["To"] = destinatario_email
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")

    try:
        contexto_ssl = ssl.create_default_context()
        if config.SMTP_USE_SSL:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=15, context=contexto_ssl) as server:
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as server:
                server.ehlo()
                if config.SMTP_USE_TLS:
                    server.starttls(context=contexto_ssl)
                    server.ehlo()
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)

        log.info(f"E-mail de recuperação de senha enviado para '{destinatario_email}' (usuário: {username})")
        return True
    except Exception as e:
        log.error(f"Falha ao enviar e-mail SMTP para '{destinatario_email}': {e}")
        return False


_mail_executor: ThreadPoolExecutor | None = None
_mail_executor_pid: int | None = None
_mail_executor_lock = threading.Lock()


def _obter_mail_executor() -> ThreadPoolExecutor:
    """Pool limitado (max_workers=2) e fork-safe para envio assíncrono de e-mails SMTP."""
    global _mail_executor, _mail_executor_pid
    pid_atual = os.getpid()
    if _mail_executor is None or _mail_executor_pid != pid_atual:
        with _mail_executor_lock:
            if _mail_executor is None or _mail_executor_pid != pid_atual:
                _mail_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="reset-mail")
                _mail_executor_pid = pid_atual
    return _mail_executor


def _disparar_email_recuperacao_async(dados_token: dict, link_reset: str) -> None:
    """Envia o e-mail em pool limitado de threads para evitar Timing Attack e exaustão de threads sob flood."""
    _obter_mail_executor().submit(
        _enviar_email_recuperacao_senha,
        dados_token["email"],
        dados_token["nome_completo"],
        dados_token["username"],
        link_reset,
        dados_token["expira_minutos"],
    )


def _enviar_alerta_seguranca_email(assunto: str, corpo_texto: str) -> None:
    """Envia alerta de segurança para SECURITY_ALERT_EMAIL (se SMTP estiver configurado)."""
    if not config.SECURITY_ALERT_EMAIL or not config.SMTP_HOST:
        return
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = config.SMTP_FROM
    msg["To"] = config.SECURITY_ALERT_EMAIL
    msg.set_content(corpo_texto)
    try:
        contexto_ssl = ssl.create_default_context()
        if config.SMTP_USE_SSL:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=15, context=contexto_ssl) as server:
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as server:
                server.ehlo()
                if config.SMTP_USE_TLS:
                    server.starttls(context=contexto_ssl)
                    server.ehlo()
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
        security_log.info(f"event=security_alert_sent to={config.SECURITY_ALERT_EMAIL}")
    except Exception as e:
        log.error(f"Falha ao enviar alerta de segurança por e-mail: {e}")


def _alertar_login_suspeito_async(ip_cliente: str, username: str, motivo: str) -> None:
    """Registra evento de segurança e dispara alerta por e-mail com cooldown de 15 minutos por IP/usuário."""
    chave_cooldown = f"sec_alert:{ip_cliente}:{(username or '').lower()}"
    if not _verificar_rate_limit(chave_cooldown, max_tentativas=1, janela_segundos=900):
        return
    if not config.SECURITY_ALERT_EMAIL or not config.SMTP_HOST:
        return
    assunto = "[BudgetControl] Alerta de segurança: tentativa suspeita de acesso"
    corpo = (
        f"Detectamos atividade suspeita de autenticação no BudgetControl.\n\n"
        f"Motivo: {motivo}\n"
        f"IP de origem: {ip_cliente}\n"
        f"Usuário informado: {username or '(vazio)'}\n"
        f"Horário (servidor): {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"Consulte Logs/security.log para mais detalhes."
    )
    _obter_mail_executor().submit(_enviar_alerta_seguranca_email, assunto, corpo)


# ── Rotas de Autenticação ────────────────────────────────────────────────────

@app.route("/login", methods=["GET", "POST"])
def login():
    """Exibe e processa o formulário de login."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    erro = None
    sucesso = None
    if request.method == "GET":
        # Pré-aquece o pool no worker atual do Gunicorn enquanto o usuário digita a senha
        database.preaquecer_pool_async()
        if request.args.get("reset") == "1":
            sucesso = "Sua senha foi redefinida com sucesso! Faça login com a nova senha."
        return render_template("login.html", erro=erro, sucesso=sucesso)

    try:
        ip_cliente = _obter_ip_cliente()
        username = (request.form.get("username") or "").strip()
        username_key = username.lower()
        senha = request.form.get("senha") or ""

        chave_rl_ip = f"login_ip:{ip_cliente}"
        chave_rl_user = f"login_user:{username_key}" if username_key else chave_rl_ip

        if not _verificar_rate_limit(chave_rl_ip, max_tentativas=10, janela_segundos=60) or (
            username_key and not _verificar_rate_limit(chave_rl_user, max_tentativas=6, janela_segundos=60)
        ):
            erro = "Muitas tentativas de login. Aguarde 1 minuto e tente novamente."
            log.warning(f"Rate limit atingido no login para IP={ip_cliente}, user='{username}'")
            _registrar_evento_seguranca("login_rate_limited", f"user=\"{username[:60]}\"")
            _alertar_login_suspeito_async(ip_cliente, username, "Bloqueio por excesso de tentativas de login (rate limit)")
            return render_template("login.html", erro=erro), 429

        usuario_data = database.buscar_usuario_por_username(username)
        if usuario_data:
            senha_valida = database.verificar_senha(senha, usuario_data["senha_hash"])
        else:
            database.verificar_senha_dummy(senha)
            senha_valida = False

        if usuario_data and senha_valida:
            _limpar_rate_limit(chave_rl_ip)
            _limpar_rate_limit(chave_rl_user)
            usuario_obj = Usuario(usuario_data)
            session.clear()
            login_user(usuario_obj, remember=False)
            session["_csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            database.atualizar_ultimo_acesso_async(usuario_data["id"])
            log.info(f"Login bem-sucedido: {username}")
            _registrar_evento_seguranca("login_success", f"user=\"{username[:60]}\"", nivel="info")
            next_page = request.args.get("next")
            if _url_redirecionamento_segura(next_page):
                return redirect(next_page)
            return redirect(url_for("index"))
        else:
            erro = "Usuário ou senha incorretos."
            log.warning(f"Tentativa de login falhou para: '{username}'")
            _registrar_evento_seguranca("login_failed", f"user=\"{username[:60]}\"")
    except Exception as e:
        log.error(f"Erro interno no processamento do login: {e}")
        erro = "Falha temporária de conexão. Tente novamente em instantes."

    return render_template("login.html", erro=erro)


@app.route("/esqueci-senha", methods=["GET", "POST"])
def esqueci_senha():
    """Solicitação de link de redefinição de senha por e-mail ou nome de usuário."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "GET":
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro=None,
            sucesso=None,
            expira_minutos=config.RESET_TOKEN_EXPIRA_MINUTOS,
        )

    ip_cliente = _obter_ip_cliente()
    identificador = (request.form.get("identificador") or "").strip()
    ident_key = identificador.lower()

    if not identificador:
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro="Informe seu e-mail ou nome de usuário.",
            sucesso=None,
            expira_minutos=config.RESET_TOKEN_EXPIRA_MINUTOS,
        ), 400

    chave_rl_ip = f"forgot_ip:{ip_cliente}"
    chave_rl_id = f"forgot_id:{ident_key}"

    if not _verificar_rate_limit(chave_rl_ip, max_tentativas=5, janela_segundos=300) or not _verificar_rate_limit(
        chave_rl_id, max_tentativas=3, janela_segundos=300
    ):
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro="Muitas solicitações recentes. Aguarde alguns minutos antes de tentar novamente.",
            sucesso=None,
            expira_minutos=config.RESET_TOKEN_EXPIRA_MINUTOS,
        ), 429

    try:
        dados_token = database.criar_token_recuperacao_senha(
            identificador=identificador,
            ip_solicitante=ip_cliente,
            minutos_validade=config.RESET_TOKEN_EXPIRA_MINUTOS,
        )
        if dados_token:
            link_reset = _montar_url_reset_senha(dados_token["token"])
            _disparar_email_recuperacao_async(dados_token, link_reset)
        else:
            # Mitiga enumeração de conta por tempo de resposta
            database.verificar_senha_dummy(identificador)
    except Exception as e:
        log.error(f"Erro ao processar solicitação de recuperação de senha: {e}")

    mensagem_padrao = (
        f"Se houver uma conta ativa associada aos dados informados com e-mail cadastrado, "
        f"você receberá um link de redefinição válido por {config.RESET_TOKEN_EXPIRA_MINUTOS} minutos."
    )
    return render_template(
        "redefinir_senha.html",
        modo="solicitar",
        erro=None,
        sucesso=mensagem_padrao,
        expira_minutos=config.RESET_TOKEN_EXPIRA_MINUTOS,
    )


@app.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def redefinir_senha_token(token: str):
    """Valida o token temporário do link de e-mail e permite definir uma nova senha."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    ip_cliente = _obter_ip_cliente()
    chave_rl_ip = f"reset_token_ip:{ip_cliente}"

    if request.method == "GET":
        if not _verificar_rate_limit(chave_rl_ip, max_tentativas=15, janela_segundos=300):
            return render_template(
                "redefinir_senha.html",
                modo="invalido",
                erro="Muitas tentativas. Aguarde alguns minutos e tente novamente.",
            ), 429

        dados_token = database.validar_token_recuperacao_senha(token)
        if not dados_token:
            return render_template(
                "redefinir_senha.html",
                modo="invalido",
                erro="Este link de redefinição é inválido, já foi utilizado ou expirou.",
            ), 400

        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            token=token,
            usuario=dados_token,
            erro=None,
        )

    # POST: submissão da nova senha
    if not _verificar_rate_limit(chave_rl_ip, max_tentativas=8, janela_segundos=300):
        return render_template(
            "redefinir_senha.html",
            modo="invalido",
            erro="Muitas tentativas. Aguarde alguns minutos e tente novamente.",
        ), 429

    nova_senha = request.form.get("nova_senha") or ""
    confirmar = request.form.get("confirmar_senha") or ""

    dados_token = database.validar_token_recuperacao_senha(token)
    if not dados_token:
        return render_template(
            "redefinir_senha.html",
            modo="invalido",
            erro="Este link de redefinição é inválido, já foi utilizado ou expirou.",
        ), 400

    if not nova_senha or len(nova_senha) < 8:
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            token=token,
            usuario=dados_token,
            erro="A nova senha deve ter pelo menos 8 caracteres.",
        ), 400

    if nova_senha != confirmar:
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            token=token,
            usuario=dados_token,
            erro="A nova senha e a confirmação não conferem.",
        ), 400

    try:
        resultado = database.consumir_token_e_redefinir_senha(token, nova_senha)
        _limpar_rate_limit(chave_rl_ip)
        log.info(f"Senha redefinida via link de e-mail para o usuário: {resultado['username']}")
        return redirect(url_for("login", reset="1"))
    except ValueError as ve:
        return render_template(
            "redefinir_senha.html",
            modo="invalido",
            erro=str(ve),
        ), 400
    except Exception as e:
        log.error(f"Erro interno ao redefinir senha com token: {e}")
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            token=token,
            usuario=dados_token,
            erro="Erro interno ao salvar a nova senha. Tente novamente.",
        ), 500


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    """Encerra a sessão do usuário (POST protegido por CSRF)."""
    usuario_saindo = current_user.username
    database.invalidar_cache_usuario(int(current_user.id))
    log.info(f"Logout: {usuario_saindo}")
    _registrar_evento_seguranca("logout", f"user=\"{usuario_saindo[:60]}\"", nivel="info")
    logout_user()
    session.clear()
    return redirect(url_for("login"))


@app.route("/api/trocar-senha", methods=["POST"])
@login_required
def api_trocar_senha():
    """Troca a senha do usuário autenticado."""
    chave_rl = f"trocar_senha:{current_user.id}"
    if not _verificar_rate_limit(chave_rl, max_tentativas=5, janela_segundos=60):
        return jsonify({"erro": "Muitas tentativas. Aguarde 1 minuto antes de tentar novamente."}), 429

    data = request.get_json() or {}
    senha_atual = data.get("senha_atual") or ""
    nova_senha = data.get("nova_senha") or ""
    confirmar = data.get("confirmar") or ""

    if not senha_atual or not nova_senha:
        return jsonify({"erro": "Preencha todos os campos."}), 400
    if nova_senha != confirmar:
        return jsonify({"erro": "A nova senha e a confirmação não conferem."}), 400
    if len(nova_senha) < 8:
        return jsonify({"erro": "A nova senha deve ter pelo menos 8 caracteres."}), 400

    usuario_data = database.buscar_usuario_por_username(current_user.username)
    if not usuario_data or not database.verificar_senha(senha_atual, usuario_data["senha_hash"]):
        _registrar_evento_seguranca("password_change_failed", f"user=\"{current_user.username[:60]}\"")
        return jsonify({"erro": "Senha atual incorreta."}), 403

    try:
        database.trocar_senha(int(current_user.id), nova_senha)
        usuario_atualizado = database.buscar_usuario_por_username_por_id(int(current_user.id))
        if usuario_atualizado:
            login_user(Usuario(usuario_atualizado), remember=False)
            session.permanent = True
        _limpar_rate_limit(chave_rl)
        log.info(f"Senha alterada: {current_user.username}")
        _registrar_evento_seguranca("password_changed", f"user=\"{current_user.username[:60]}\"", nivel="info")
        return jsonify({"sucesso": True, "mensagem": "Senha alterada com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao trocar senha: {e}")
        return jsonify({"erro": "Erro interno ao alterar senha."}), 500



def admin_required(f):
    """Garante que apenas usuários do tipo 'admin' acessem o recurso."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.tipo != "admin":
            usuario_ref = current_user.username if current_user.is_authenticated else "anon"
            _registrar_evento_seguranca("admin_access_denied", f"user=\"{usuario_ref[:60]}\"")
            return jsonify({"erro": "Acesso negado. Apenas administradores podem executar esta ação."}), 403
        return f(*args, **kwargs)
    return decorated_function


def _negar_se_sem_permissao(chave: str, descricao_acao: str):
    """Retorna uma resposta JSON 403 caso o usuário atual não possua a permissão especificada, ou None se permitido."""
    if not current_user.is_authenticated or not current_user.tem_permissao(chave):
        usuario_ref = current_user.username if current_user.is_authenticated else "anon"
        _registrar_evento_seguranca("permission_denied", f"user=\"{usuario_ref[:60]}\" perm={chave}")
        return jsonify({
            "erro": f"Acesso negado: você não possui permissão para {descricao_acao}. Solicite liberação ao administrador."
        }), 403
    return None


# ── Gestão de Usuários (Administrador) ───────────────────────────────────────

@app.route("/api/usuarios", methods=["GET"])
@login_required
@admin_required
def api_buscar_usuarios():
    """Retorna lista de todos os usuários cadastrados."""
    try:
        usuarios = database.buscar_usuarios()
        return jsonify(usuarios)
    except Exception as e:
        log.error(f"Erro ao listar usuários: {e}")
        return jsonify({"erro": "Falha ao consultar usuários."}), 500


@app.route("/api/usuarios", methods=["POST"])
@login_required
@admin_required
def api_cadastrar_usuario():
    """Cadastra um novo usuário no sistema."""
    dados = request.get_json() or {}
    username = dados.get("username", "")
    email = dados.get("email", "")
    senha = dados.get("senha", "")
    nome_completo = dados.get("nome_completo", "")
    tipo = dados.get("tipo", "usuario")
    permissoes = dados.get("permissoes")

    try:
        novo = database.cadastrar_usuario(
            username,
            senha,
            nome_completo,
            tipo,
            permissoes=permissoes,
            email=email,
        )
        log.info(f"Usuário criado por {current_user.username}: {novo['username']} ({novo['tipo']}) - {novo['email']}")
        return jsonify({"sucesso": True, "usuario": novo, "mensagem": f"Usuário '{novo['username']}' cadastrado com sucesso!"}), 201
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao cadastrar usuário: {e}")
        return jsonify({"erro": "Falha interna ao cadastrar usuário."}), 500


@app.route("/api/usuarios/<int:user_id>", methods=["PUT"])
@login_required
@admin_required
def api_atualizar_usuario(user_id: int):
    """Atualiza dados do usuário (nome, e-mail, perfil, status ativo/inativo e permissões)."""
    dados = request.get_json() or {}
    nome_completo = dados.get("nome_completo", "")
    email = dados.get("email")
    tipo = dados.get("tipo", "usuario")
    ativo = bool(dados.get("ativo", True))
    permissoes = dados.get("permissoes")

    try:
        atualizado = database.atualizar_usuario(
            user_id,
            nome_completo,
            tipo,
            ativo,
            int(current_user.id),
            permissoes=permissoes,
            email=email,
        )
        log.info(f"Usuário ID={user_id} atualizado por {current_user.username}: {atualizado['username']}")
        return jsonify({"sucesso": True, "usuario": atualizado, "mensagem": "Usuário atualizado com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao atualizar usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao atualizar usuário."}), 500


@app.route("/api/usuarios/<int:user_id>/permissoes", methods=["PUT"])
@login_required
@admin_required
def api_atualizar_permissoes_usuario(user_id: int):
    """Atualiza as permissões granulares de um usuário específico."""
    dados = request.get_json() or {}
    permissoes = dados.get("permissoes")

    try:
        atualizado = database.atualizar_permissoes_usuario(user_id, permissoes)
        log.info(f"Permissões do usuário {atualizado['username']} atualizadas por {current_user.username}")
        return jsonify({
            "sucesso": True,
            "usuario": atualizado,
            "mensagem": f"Permissões de '{atualizado['username']}' atualizadas com sucesso!"
        })
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao atualizar permissões do usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao atualizar permissões."}), 500


@app.route("/api/usuarios/<int:user_id>/senha", methods=["PUT"])
@login_required
@admin_required
def api_redefinir_senha_usuario(user_id: int):
    """Redefine a senha de um usuário pelo administrador."""
    dados = request.get_json() or {}
    nova_senha = dados.get("nova_senha", "")
    confirmar = dados.get("confirmar", "")

    if not nova_senha:
        return jsonify({"erro": "Informe a nova senha."}), 400
    if nova_senha != confirmar:
        return jsonify({"erro": "A nova senha e a confirmação não conferem."}), 400
    if len(nova_senha) < 8:
        return jsonify({"erro": "A nova senha deve ter pelo menos 8 caracteres."}), 400

    try:
        resultado = database.redefinir_senha_usuario_por_id(user_id, nova_senha)
        log.info(f"Senha do usuário {resultado['username']} redefinida por {current_user.username}")
        return jsonify({"sucesso": True, "mensagem": f"Senha de '{resultado['username']}' redefinida com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao redefinir senha do usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao redefinir senha."}), 500


@app.route("/api/usuarios/<int:user_id>/enviar-link-reset", methods=["POST"])
@login_required
@admin_required
def api_enviar_link_reset_usuario(user_id: int):
    """Gera e envia por e-mail um link de redefinição de senha para o usuário selecionado."""
    chave_rl_admin_mail = f"admin_reset_mail:{current_user.id}"
    if not _verificar_rate_limit(chave_rl_admin_mail, max_tentativas=5, janela_segundos=300):
        return jsonify({"erro": "Muitos envios de recuperação em sequência. Aguarde alguns minutos."}), 429

    try:
        usuario = database.buscar_usuario_por_username_por_id(user_id)
        if not usuario:
            return jsonify({"erro": "Usuário não encontrado ou inativo."}), 404
        if not usuario.get("email"):
            return jsonify({"erro": f"O usuário '{usuario['username']}' ainda não possui um e-mail cadastrado."}), 400

        ip_cliente = _obter_ip_cliente()
        dados_token = database.criar_token_recuperacao_senha(
            identificador=usuario["email"],
            ip_solicitante=ip_cliente,
            minutos_validade=config.RESET_TOKEN_EXPIRA_MINUTOS,
        )
        if not dados_token:
            return jsonify({"erro": "Não foi possível gerar o token de recuperação."}), 500

        link_reset = _montar_url_reset_senha(dados_token["token"])
        enviado = _enviar_email_recuperacao_senha(
            dados_token["email"],
            dados_token["nome_completo"],
            dados_token["username"],
            link_reset,
            dados_token["expira_minutos"],
        )
        if not enviado:
            return jsonify({"erro": "Falha ao enviar o e-mail via servidor SMTP. Verifique as configurações no .env."}), 500

        aviso_dev = "" if config.SMTP_HOST else " (Modo Dev: link registrado no console do servidor)"
        return jsonify({
            "sucesso": True,
            "mensagem": f"Link de redefinição enviado para {dados_token['email']}{aviso_dev}!"
        })
    except Exception as e:
        log.error(f"Erro ao enviar link de reset para usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao disparar link de recuperação."}), 500


@app.route("/api/usuarios/<int:user_id>", methods=["DELETE"])
@login_required
@admin_required
def api_excluir_usuario(user_id: int):
    """Exclui um usuário do sistema."""
    try:
        resultado = database.excluir_usuario(user_id, int(current_user.id))
        log.info(f"Usuário {resultado['username']} excluído por {current_user.username}")
        return jsonify({"sucesso": True, "mensagem": f"Usuário '{resultado['username']}' excluído com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao excluir usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao excluir usuário."}), 500


# ── Rotas de Páginas ─────────────────────────────────────────────────────────

@app.route("/")
@login_required
def index():
    """Renderiza o Dashboard principal."""
    return render_template("index.html", usuario=current_user)


@app.route("/favicon.ico")
def favicon():
    """Serve o ícone da aba a partir de asset/favicon.png."""
    return send_from_directory(PASTA_ASSET, "favicon.png", mimetype="image/png")


@app.route("/fonts/<path:nome_arquivo>")
def fonte(nome_arquivo: str):
    """Serve apenas arquivos de fonte locais permitidos (bloqueia arquivos auxiliares e traversal)."""
    if Path(nome_arquivo).suffix.lower() not in _EXTENSOES_FONTE_PERMITIDAS:
        return ("Arquivo não encontrado.", 404)
    return send_from_directory(PASTA_FONTES, nome_arquivo)


def _validar_data_iso(valor: str, nome_campo: str = "data") -> str:
    """Valida se a string segue estritamente o formato YYYY-MM-DD."""
    texto = (valor or "").strip()
    try:
        datetime.strptime(texto, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"O campo '{nome_campo}' deve estar no formato válido AAAA-MM-DD.")
    return texto


# ── Listas Auxiliares Consolidadas (Setores, Fornecedores e Categorias) ──────

@app.route("/api/listas-auxiliares", methods=["GET"])
@login_required
def api_listas_auxiliares():
    """Retorna setores, fornecedores e categorias em uma única requisição/conexão."""
    try:
        dados = database.buscar_listas_auxiliares()
        return jsonify(dados)
    except Exception as e:
        log.error(f"Erro em /api/listas-auxiliares: {e}")
        return jsonify({"erro": "Falha ao carregar listas auxiliares."}), 500


# ── Setores (Departamentos / Centros de Custo) ────────────────────────────────

@app.route("/api/setores", methods=["GET", "POST"])
@login_required
def api_setores():
    """GET: Lista todos os setores. POST: Cadastra novo setor."""
    if request.method == "POST":
        negado = _negar_se_sem_permissao("setores_gerenciar", "cadastrar ou editar setores")
        if negado:
            return negado

        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()
        realiza_compras = bool(data.get("realiza_compras", True))

        if not nome:
            return jsonify({"erro": "O nome do setor é obrigatório."}), 400

        try:
            setor = database.cadastrar_setor(nome, descricao, realiza_compras=realiza_compras)
            return jsonify({"sucesso": True, "setor": setor}), 201
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao cadastrar setor: {e}")
            return jsonify({"erro": "Não foi possível cadastrar o setor."}), 400

    try:
        setores = database.buscar_setores()
        return jsonify({"setores": setores})
    except Exception as e:
        log.error(f"Erro ao buscar setores: {e}")
        return jsonify({"erro": "Falha ao consultar setores."}), 500


@app.route("/api/setores/<int:setor_id>", methods=["PUT", "DELETE"])
@login_required
def api_setor_item(setor_id: int):
    """PUT: Atualiza setor. DELETE: Exclui setor (se desimpedido)."""
    negado = _negar_se_sem_permissao("setores_gerenciar", "gerenciar setores")
    if negado:
        return negado

    if request.method == "PUT":
        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()
        realiza_compras = bool(data.get("realiza_compras", True))

        if not nome:
            return jsonify({"erro": "O nome do setor é obrigatório."}), 400

        try:
            setor = database.atualizar_setor(setor_id, nome, descricao, realiza_compras=realiza_compras)
            return jsonify({"sucesso": True, "setor": setor})
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao atualizar setor: {e}")
            return jsonify({"erro": "Não foi possível atualizar o setor."}), 400

    # DELETE
    try:
        resultado = database.excluir_setor(setor_id)
        return jsonify({"sucesso": True, "mensagem": f"Setor '{resultado['nome']}' excluído com sucesso."})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao excluir setor: {e}")
        return jsonify({"erro": "Falha interna ao excluir setor."}), 500


# ── Fornecedores (Onde foi gasto o dinheiro) ──────────────────────────────────

@app.route("/api/fornecedores", methods=["GET", "POST"])
@login_required
def api_fornecedores():
    """GET: Lista todos os fornecedores. POST: Cadastra novo fornecedor."""
    if request.method == "POST":
        negado = _negar_se_sem_permissao("fornecedores_gerenciar", "cadastrar ou editar fornecedores")
        if negado:
            return negado

        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()

        if not nome:
            return jsonify({"erro": "O nome do fornecedor é obrigatório."}), 400

        try:
            fornecedor = database.cadastrar_fornecedor(nome, descricao)
            return jsonify({"sucesso": True, "fornecedor": fornecedor}), 201
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao cadastrar fornecedor: {e}")
            return jsonify({"erro": "Não foi possível cadastrar o fornecedor."}), 400

    try:
        fornecedores = database.buscar_fornecedores()
        return jsonify({"fornecedores": fornecedores})
    except Exception as e:
        log.error(f"Erro ao buscar fornecedores: {e}")
        return jsonify({"erro": "Falha ao consultar fornecedores."}), 500


@app.route("/api/fornecedores/<int:fornecedor_id>", methods=["PUT", "DELETE"])
@login_required
def api_fornecedor_item(fornecedor_id: int):
    """PUT: Atualiza fornecedor. DELETE: Exclui fornecedor (se desimpedido)."""
    negado = _negar_se_sem_permissao("fornecedores_gerenciar", "gerenciar fornecedores")
    if negado:
        return negado

    if request.method == "PUT":
        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()

        if not nome:
            return jsonify({"erro": "O nome do fornecedor é obrigatório."}), 400

        try:
            fornecedor = database.atualizar_fornecedor(fornecedor_id, nome, descricao)
            return jsonify({"sucesso": True, "fornecedor": fornecedor})
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao atualizar fornecedor: {e}")
            return jsonify({"erro": "Não foi possível atualizar o fornecedor."}), 400

    # DELETE
    try:
        resultado = database.excluir_fornecedor(fornecedor_id)
        return jsonify({"sucesso": True, "mensagem": f"Fornecedor '{resultado['nome']}' excluído com sucesso."})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao excluir fornecedor: {e}")
        return jsonify({"erro": "Falha interna ao excluir fornecedor."}), 500


# ── Categorias (Rubricas) ────────────────────────────────────────────────────

@app.route("/api/categorias", methods=["GET", "POST"])
@app.route("/api/rubricas", methods=["GET", "POST"])
@login_required
def api_categorias():
    """GET: Retorna lista de categorias cadastradas. POST: Cadastra nova categoria."""
    if request.method == "POST":
        negado = _negar_se_sem_permissao("categorias_gerenciar", "cadastrar ou editar categorias")
        if negado:
            return negado

        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()

        if not nome:
            return jsonify({"erro": "O nome da categoria é obrigatório."}), 400

        try:
            categoria = database.cadastrar_categoria(nome, descricao)
            return jsonify({"sucesso": True, "categoria": categoria}), 201
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao cadastrar categoria: {e}")
            return jsonify({"erro": "Não foi possível cadastrar a categoria."}), 400

    try:
        categorias = database.buscar_categorias()
        return jsonify({"categorias": categorias, "destinos": categorias, "rubricas": categorias})
    except Exception as e:
        log.error(f"Erro em /api/categorias: {e}")
        return jsonify({"erro": "Falha ao consultar categorias."}), 500


@app.route("/api/categorias/<int:categoria_id>", methods=["PUT", "DELETE"])
@login_required
def api_categoria_item(categoria_id: int):
    """PUT: Atualiza categoria. DELETE: Exclui categoria (se desimpedida)."""
    negado = _negar_se_sem_permissao("categorias_gerenciar", "gerenciar categorias")
    if negado:
        return negado

    if request.method == "PUT":
        data = request.get_json() or {}
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()

        if not nome:
            return jsonify({"erro": "O nome da categoria é obrigatório."}), 400

        try:
            categoria = database.atualizar_categoria(categoria_id, nome, descricao)
            return jsonify({"sucesso": True, "categoria": categoria})
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao atualizar categoria: {e}")
            return jsonify({"erro": "Não foi possível atualizar a categoria."}), 400

    # DELETE
    try:
        resultado = database.excluir_categoria(categoria_id)
        return jsonify({"sucesso": True, "mensagem": f"Categoria '{resultado['nome']}' excluída com sucesso."})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao excluir categoria: {e}")
        return jsonify({"erro": "Falha interna ao excluir categoria."}), 500


# ── Despesas ─────────────────────────────────────────────────────────────────

@app.route("/api/despesas", methods=["GET", "POST"])
@login_required
def api_despesas():
    """GET: Lista despesas filtradas. POST: Cadastra nova despesa empresarial."""
    if request.method == "POST":
        negado = _negar_se_sem_permissao("despesas_criar", "cadastrar novas despesas")
        if negado:
            return negado
        data = request.get_json() or {}
        descricao = (data.get("descricao") or "").strip()
        data_compra = (data.get("data_compra") or "").strip()
        setor_id = data.get("setor_id")
        setor_destino_id = data.get("setor_destino_id") or setor_id
        fornecedor_id = data.get("fornecedor_id")
        categoria_id = data.get("categoria_id") or data.get("rubrica_id")
        destino = (data.get("destino") or "").strip()

        try:
            valor = float(data.get("valor", 0))
            if not math.isfinite(valor):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify({"erro": "Valor numérico inválido."}), 400

        if not descricao:
            return jsonify({"erro": "A descrição da despesa é obrigatória."}), 400
        if len(descricao) > 255:
            return jsonify({"erro": "A descrição da despesa deve ter no máximo 255 caracteres."}), 400
        if len(destino) > 255:
            return jsonify({"erro": "O destino/finalidade deve ter no máximo 255 caracteres."}), 400
        if valor <= 0:
            return jsonify({"erro": "O valor da despesa deve ser maior que zero."}), 400
        if not data_compra:
            return jsonify({"erro": "A data da compra é obrigatória."}), 400
        try:
            data_compra = _validar_data_iso(data_compra, "data_compra")
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        if not setor_id:
            return jsonify({"erro": "Selecione o setor responsável."}), 400
        if not setor_destino_id:
            return jsonify({"erro": "Selecione o setor de destino."}), 400
        if not fornecedor_id:
            return jsonify({"erro": "Selecione o fornecedor."}), 400
        if not categoria_id:
            return jsonify({"erro": "Selecione a categoria da despesa."}), 400

        try:
            despesa = database.cadastrar_despesa(
                descricao=descricao,
                valor=valor,
                data_compra=data_compra,
                setor_id=int(setor_id),
                setor_destino_id=int(setor_destino_id),
                fornecedor_id=int(fornecedor_id),
                categoria_id=int(categoria_id),
                destino=destino
            )
            return jsonify({"sucesso": True, "despesa": despesa}), 201
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao cadastrar despesa: {e}")
            return jsonify({"erro": "Não foi possível registrar a despesa."}), 400

    # GET - Filtro dinâmico entre datas e parâmetros opcionais
    ano_atual = datetime.now().year
    data_inicio = request.args.get("data_inicio") or f"{ano_atual}-01-01"
    data_fim = request.args.get("data_fim") or f"{ano_atual}-12-31"
    try:
        data_inicio = _validar_data_iso(data_inicio, "data_inicio")
        data_fim = _validar_data_iso(data_fim, "data_fim")
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400

    setor_id = request.args.get("setor_id", type=int) or None
    setor_destino_id = request.args.get("setor_destino_id", type=int) or None
    fornecedor_id = request.args.get("fornecedor_id", type=int) or None
    categoria_id = request.args.get("categoria_id", type=int) or None

    try:
        despesas = database.buscar_despesas_periodo(
            data_inicio=data_inicio,
            data_fim=data_fim,
            setor_id=setor_id,
            setor_destino_id=setor_destino_id,
            fornecedor_id=fornecedor_id,
            categoria_id=categoria_id
        )
        total_gasto = sum(d["valor"] for d in despesas)
        return jsonify({
            "data_inicio": data_inicio,
            "data_fim": data_fim,
            "setor_id": setor_id,
            "setor_destino_id": setor_destino_id,
            "fornecedor_id": fornecedor_id,
            "categoria_id": categoria_id,
            "despesas": despesas,
            "total_gasto": total_gasto,
            "total_gasto_fmt": database._fmt_moeda(total_gasto),
            "quantidade": len(despesas)
        })
    except Exception as e:
        log.error(f"Erro ao buscar despesas: {e}")
        return jsonify({"erro": "Falha ao consultar despesas."}), 500


@app.route("/api/despesas/<int:despesa_id>", methods=["PUT", "DELETE"])
@login_required
def api_despesa_item(despesa_id: int):
    """PUT: Atualiza lançamento de despesa. DELETE: Exclui despesa pelo ID."""
    if request.method == "PUT":
        negado = _negar_se_sem_permissao("despesas_editar", "editar despesas")
        if negado:
            return negado

        data = request.get_json() or {}
        descricao = (data.get("descricao") or "").strip()
        data_compra = (data.get("data_compra") or "").strip()
        setor_id = data.get("setor_id")
        setor_destino_id = data.get("setor_destino_id") or setor_id
        fornecedor_id = data.get("fornecedor_id")
        categoria_id = data.get("categoria_id") or data.get("rubrica_id")
        destino = (data.get("destino") or "").strip()

        try:
            valor = float(data.get("valor", 0))
            if not math.isfinite(valor):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify({"erro": "Valor numérico inválido."}), 400

        if not descricao:
            return jsonify({"erro": "A descrição da despesa é obrigatória."}), 400
        if len(descricao) > 255:
            return jsonify({"erro": "A descrição da despesa deve ter no máximo 255 caracteres."}), 400
        if len(destino) > 255:
            return jsonify({"erro": "O destino/finalidade deve ter no máximo 255 caracteres."}), 400
        if valor <= 0:
            return jsonify({"erro": "O valor da despesa deve ser maior que zero."}), 400
        if not data_compra:
            return jsonify({"erro": "A data da compra é obrigatória."}), 400
        try:
            data_compra = _validar_data_iso(data_compra, "data_compra")
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        if not setor_id:
            return jsonify({"erro": "Selecione o setor responsável."}), 400
        if not setor_destino_id:
            return jsonify({"erro": "Selecione o setor de destino."}), 400
        if not fornecedor_id:
            return jsonify({"erro": "Selecione o fornecedor."}), 400
        if not categoria_id:
            return jsonify({"erro": "Selecione a categoria da despesa."}), 400

        try:
            despesa = database.atualizar_despesa(
                despesa_id=despesa_id,
                descricao=descricao,
                valor=valor,
                data_compra=data_compra,
                setor_id=int(setor_id),
                setor_destino_id=int(setor_destino_id),
                fornecedor_id=int(fornecedor_id),
                categoria_id=int(categoria_id),
                destino=destino,
            )
            return jsonify({"sucesso": True, "despesa": despesa})
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao atualizar despesa {despesa_id}: {e}")
            return jsonify({"erro": "Falha interna ao atualizar despesa."}), 500

    # DELETE
    negado = _negar_se_sem_permissao("despesas_excluir", "excluir despesas")
    if negado:
        return negado

    try:
        resultado = database.excluir_despesa(despesa_id)
        return jsonify({
            "sucesso": True,
            "mensagem": f"Despesa '{resultado['descricao']}' ({database._fmt_moeda(resultado['valor'])}) excluída com sucesso."
        })
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 404
    except Exception as e:
        log.error(f"Erro ao excluir despesa {despesa_id}: {e}")
        return jsonify({"erro": "Falha interna ao excluir despesa."}), 500


@app.route("/api/despesas/limpar-todas", methods=["DELETE"])
@login_required
@admin_required
def api_despesas_limpar_todas():
    """Remove todas as despesas cadastradas no sistema (exclusivo para administradores)."""
    try:
        total = database.limpar_todas_despesas()
        log.warning(f"Todas as despesas ({total}) foram excluídas por {current_user.username}")
        return jsonify({
            "sucesso": True,
            "total_removido": total,
            "mensagem": f"Todas as {total} despesas foram excluídas com sucesso."
        })
    except Exception as e:
        log.error(f"Erro ao limpar todas as despesas: {e}")
        return jsonify({"erro": "Falha interna ao limpar despesas."}), 500


# ── Orçamentos por Setor ──────────────────────────────────────────────────────

@app.route("/api/orcamentos-setor", methods=["GET", "POST"])
@login_required
def api_orcamentos_setor():
    """
    GET  /api/orcamentos-setor?setor_id=X&ano=YYYY
         Retorna os 12 meses do ano com orçamento e gasto real por setor.
    POST /api/orcamentos-setor
         Body: { setor_id, ano, mes, valor }
         Upsert do orçamento de um mês específico de um setor.
    """
    if request.method == "POST":
        negado = _negar_se_sem_permissao("orcamentos_editar", "definir ou editar orçamentos por setor")
        if negado:
            return negado
        data = request.get_json() or {}
        setor_id = data.get("setor_id")
        ano = data.get("ano")
        mes = data.get("mes")
        aplicar_todos = data.get("aplicar_todos", False)
        valor_raw = data.get("valor")

        if not setor_id:
            return jsonify({"erro": "setor_id é obrigatório."}), 400
        if not ano:
            return jsonify({"erro": "ano é obrigatório."}), 400
        if not aplicar_todos and not mes:
            return jsonify({"erro": "mes é obrigatório quando não aplicar para todos."}), 400

        try:
            valor = float(valor_raw or 0)
            if not math.isfinite(valor):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify({"erro": "Valor numérico inválido."}), 400

        try:
            if aplicar_todos or str(mes).lower() == "todos":
                resultado = database.salvar_orcamento_setor_todos(
                    setor_id=int(setor_id),
                    ano=int(ano),
                    valor=valor
                )
                return jsonify({"sucesso": True, "todos": True, "orcamentos": resultado}), 200
            else:
                resultado = database.salvar_orcamento_setor(
                    setor_id=int(setor_id),
                    ano=int(ano),
                    mes=int(mes),
                    valor=valor
                )
                return jsonify({"sucesso": True, "orcamento": resultado}), 200
        except ValueError as ve:
            return jsonify({"erro": str(ve)}), 400
        except Exception as e:
            log.error(f"Erro ao salvar orcamento do setor: {e}")
            return jsonify({"erro": "Falha interna ao salvar orçamento do setor."}), 500

    # GET
    setor_id = request.args.get("setor_id", type=int)
    ano = request.args.get("ano", type=int) or datetime.now().year

    if not setor_id:
        return jsonify({"erro": "setor_id é obrigatório."}), 400

    try:
        meses = database.buscar_orcamentos_setor(setor_id=setor_id, ano=ano)
        total_orcado = sum(m["valor_orcado"] for m in meses)
        total_gasto = sum(m["gasto_real"] for m in meses)
        return jsonify({
            "setor_id": setor_id,
            "ano": ano,
            "meses": meses,
            "total_orcado": total_orcado,
            "total_orcado_fmt": database._fmt_moeda(total_orcado),
            "total_gasto": total_gasto,
            "total_gasto_fmt": database._fmt_moeda(total_gasto),
        })
    except Exception as e:
        log.error(f"Erro ao buscar orcamentos do setor: {e}")
        return jsonify({"erro": "Falha ao consultar orçamentos do setor."}), 500


@app.route("/api/orcamentos-setor/resumo", methods=["GET"])
@login_required
def api_orcamentos_setor_resumo():
    """
    GET /api/orcamentos-setor/resumo?ano=YYYY
    Retorna resumo anual de orçamento × gasto real para todos os setores.
    """
    ano = request.args.get("ano", type=int) or datetime.now().year
    try:
        resumo = database.buscar_resumo_orcamentos_setores(ano=ano)
        return jsonify({"ano": ano, "setores": resumo})
    except Exception as e:
        log.error(f"Erro ao buscar resumo de orcamentos por setor: {e}")
        return jsonify({"erro": "Falha ao consultar resumo de orçamentos por setor."}), 500


@app.route("/api/orcamentos-setor/resumo/exportar-pdf", methods=["GET"])
@login_required
def api_exportar_resumo_setor_pdf():
    """Gera o PDF do resumo anual de orçamento por setor em memória (BytesIO) e faz o download."""
    negado = _negar_se_sem_permissao("relatorios_exportar", "exportar o resumo por setor em PDF")
    if negado:
        return negado
    if not _verificar_rate_limit(f"export:{current_user.id}", max_tentativas=15, janela_segundos=60):
        return jsonify({"erro": "Muitas exportações em sequência. Aguarde 1 minuto e tente novamente."}), 429

    ano = request.args.get("ano", type=int) or datetime.now().year
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    buffer_pdf = io.BytesIO()

    try:
        setores = database.buscar_resumo_orcamentos_setores(ano=ano)
        total_orcado = sum(float(s.get("total_orcado", 0)) for s in setores)
        total_gasto = sum(float(s.get("total_gasto", 0)) for s in setores)
        saldo_geral = total_orcado - total_gasto
        pct_geral = round((total_gasto / total_orcado * 100), 2) if total_orcado > 0 else 0
        status_geral = (
            "Sem orçamento"
            if (total_orcado == 0 and total_gasto == 0)
            else database.calcular_status_orcamento(pct_geral, total_orcado, total_gasto)
        )

        report.gerar_pdf_resumo_setores(
            setores=setores,
            ano=ano,
            total_orcado_fmt=database._fmt_moeda(total_orcado),
            total_gasto_fmt=database._fmt_moeda(total_gasto),
            saldo_geral_fmt=database._fmt_moeda(saldo_geral),
            percentual_geral_fmt=database._fmt_percentual(pct_geral),
            status_geral=status_geral,
            arquivo_destino=buffer_pdf,
        )

        buffer_pdf.seek(0)
        nome_arquivo = f"Resumo_Orcamento_Setores_{ano}_{timestamp}.pdf"
        return send_file(
            buffer_pdf,
            as_attachment=True,
            download_name=nome_arquivo,
            mimetype="application/pdf",
        )
    except Exception as e:
        log.error(f"Erro ao exportar PDF de resumo por setor: {e}")
        return jsonify({"erro": "Falha interna ao gerar o PDF de resumo por setor."}), 500


@app.route("/api/orcamentos-setor/resumo/exportar-csv", methods=["GET"])
@login_required
def api_exportar_resumo_setor_csv():
    """Gera o arquivo CSV do resumo anual de orçamento por setor em memória (UTF-8 com BOM, separador ';')."""
    negado = _negar_se_sem_permissao("relatorios_exportar", "exportar o resumo por setor em CSV")
    if negado:
        return negado
    if not _verificar_rate_limit(f"export:{current_user.id}", max_tentativas=15, janela_segundos=60):
        return jsonify({"erro": "Muitas exportações em sequência. Aguarde 1 minuto e tente novamente."}), 429

    ano = request.args.get("ano", type=int) or datetime.now().year
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    try:
        setores = database.buscar_resumo_orcamentos_setores(ano=ano)
        buffer_texto = io.StringIO()
        writer = csv.writer(buffer_texto, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")

        writer.writerow([
            "Setor",
            "Ano",
            "Orçado Numérico (R$)",
            "Orçado Formatado",
            "Gasto Numérico (R$)",
            "Gasto Formatado",
            "Saldo Numérico (R$)",
            "Saldo Formatado",
            "% Utilizado",
            "Status",
        ])

        for s in setores:
            orcado = float(s.get("total_orcado", 0))
            gasto = float(s.get("total_gasto", 0))
            saldo = float(s.get("saldo", orcado - gasto))
            sem_orcamento = (orcado == 0 and gasto == 0)
            status_texto = "Sem orçamento" if sem_orcamento else str(s.get("status", "Dentro do orçamento"))

            writer.writerow([
                _sanitizar_celula_csv(s.get("setor_nome", "")),
                ano,
                f"{orcado:.2f}".replace(".", ","),
                s.get("total_orcado_fmt", "R$ 0,00"),
                f"{gasto:.2f}".replace(".", ","),
                s.get("total_gasto_fmt", "R$ 0,00"),
                f"{saldo:.2f}".replace(".", ","),
                s.get("saldo_fmt", "R$ 0,00"),
                s.get("percentual_fmt", "0,00%"),
                status_texto,
            ])

        conteudo_bytes = buffer_texto.getvalue().encode("utf-8-sig")
        buffer_csv = io.BytesIO(conteudo_bytes)
        nome_arquivo = f"Resumo_Orcamento_Setores_{ano}_{timestamp}.csv"

        return send_file(
            buffer_csv,
            as_attachment=True,
            download_name=nome_arquivo,
            mimetype="text/csv; charset=utf-8",
        )
    except Exception as e:
        log.error(f"Erro ao exportar CSV de resumo por setor: {e}")
        return jsonify({"erro": "Falha interna ao gerar o CSV de resumo por setor."}), 500


# ── Dados Consolidados (Visão Resumida) ──────────────────────────────────────

@app.route("/api/dados")
@login_required
def api_dados():
    """Retorna dados consolidados mês a mês no intervalo de datas."""
    ano_atual = datetime.now().year
    data_inicio = request.args.get("data_inicio") or f"{ano_atual}-01-01"
    data_fim = request.args.get("data_fim") or f"{ano_atual}-12-31"

    setor_id = request.args.get("setor_id", type=int) or None
    setor_destino_id = request.args.get("setor_destino_id", type=int) or None
    fornecedor_id = request.args.get("fornecedor_id", type=int) or None
    categoria_id = request.args.get("categoria_id", type=int) or None

    try:
        meses = database.buscar_dados_periodo(
            data_inicio=data_inicio,
            data_fim=data_fim,
            setor_id=setor_id,
            setor_destino_id=setor_destino_id,
            fornecedor_id=fornecedor_id,
            categoria_id=categoria_id
        )
        total_orcado = sum(m["orcado"] for m in meses)
        total_gasto = sum(m["gasto"] for m in meses)
        saldo = total_orcado - total_gasto
        pct_geral = round((total_gasto / total_orcado * 100), 2) if total_orcado > 0 else 0

        return jsonify({
            "data_inicio": data_inicio,
            "data_fim": data_fim,
            "meses": meses,
            "total_orcado": total_orcado,
            "total_gasto": total_gasto,
            "saldo": saldo,
            "pct_geral": pct_geral,
        })
    except Exception as e:
        log.error(f"Erro em /api/dados: {e}")
        return jsonify({"erro": "Falha ao carregar dados consolidados."}), 500


# ── Rota de Exportação de PDF ────────────────────────────────────────────────

@app.route("/api/exportar-pdf")
@login_required
def api_exportar_pdf():
    """Gera o arquivo PDF em memória (BytesIO) e faz o download conforme o intervalo dinâmico de datas."""
    negado = _negar_se_sem_permissao("relatorios_exportar", "exportar relatórios em PDF")
    if negado:
        return negado
    if not _verificar_rate_limit(f"export:{current_user.id}", max_tentativas=15, janela_segundos=60):
        return jsonify({"erro": "Muitas exportações em sequência. Aguarde 1 minuto e tente novamente."}), 429

    ano_atual = datetime.now().year
    data_inicio = request.args.get("data_inicio") or f"{ano_atual}-01-01"
    data_fim = request.args.get("data_fim") or f"{ano_atual}-12-31"
    visao = request.args.get("visao", "resumida").strip().lower()

    setor_id = request.args.get("setor_id", type=int) or None
    setor_destino_id = request.args.get("setor_destino_id", type=int) or None
    fornecedor_id = request.args.get("fornecedor_id", type=int) or None
    categoria_id = request.args.get("categoria_id", type=int) or None

    try:
        dt_ini_fmt = datetime.strptime(data_inicio, "%Y-%m-%d").strftime("%d/%m/%Y")
        dt_fim_fmt = datetime.strptime(data_fim, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        dt_ini_fmt = data_inicio
        dt_fim_fmt = data_fim

    periodo_texto = f"{dt_ini_fmt} a {dt_fim_fmt}"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    buffer_pdf = io.BytesIO()

    try:
        if visao == "detalhada":
            despesas = database.buscar_despesas_periodo(
                data_inicio=data_inicio,
                data_fim=data_fim,
                setor_id=setor_id,
                setor_destino_id=setor_destino_id,
                fornecedor_id=fornecedor_id,
                categoria_id=categoria_id
            )
            total_gasto_num = sum(d["valor"] for d in despesas)
            total_gasto_fmt = database._fmt_moeda(total_gasto_num)

            nome_arquivo = f"Despesas_Empresariais_{timestamp}.pdf"

            report.gerar_pdf_detalhado(
                despesas=despesas,
                periodo_texto=periodo_texto,
                total_gasto=total_gasto_fmt,
                arquivo_destino=buffer_pdf
            )
        else:
            meses = database.buscar_dados_periodo(
                data_inicio=data_inicio,
                data_fim=data_fim,
                setor_id=setor_id,
                setor_destino_id=setor_destino_id,
                fornecedor_id=fornecedor_id,
                categoria_id=categoria_id
            )
            dados_tabela = [
                [m["mes"], m["orcado_fmt"], m["gasto_fmt"], m["percentual_fmt"], m["status"]]
                for m in meses
            ]

            nome_arquivo = f"Orcamento_Resumo_{timestamp}.pdf"

            report.gerar_pdf_resumo(
                dados=dados_tabela,
                periodo_texto=periodo_texto,
                arquivo_destino=buffer_pdf
            )

        buffer_pdf.seek(0)
        return send_file(
            buffer_pdf,
            as_attachment=True,
            download_name=nome_arquivo,
            mimetype="application/pdf"
        )
    except Exception as e:
        log.error(f"Erro ao exportar PDF: {e}")
        return jsonify({"erro": "Falha interna ao gerar o relatório em PDF."}), 500


def _sanitizar_celula_csv(valor) -> str:
    """Previne CSV Formula Injection (DDE) ao abrir em Excel/LibreOffice."""
    texto = str(valor if valor is not None else "")
    if texto and texto[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + texto
    return texto


@app.route("/api/exportar-csv")
@login_required
def api_exportar_csv():
    """Gera o arquivo CSV das despesas filtradas em memória (UTF-8 com BOM, separador ';') e faz o download."""
    negado = _negar_se_sem_permissao("relatorios_exportar", "exportar relatórios em CSV")
    if negado:
        return negado
    if not _verificar_rate_limit(f"export:{current_user.id}", max_tentativas=15, janela_segundos=60):
        return jsonify({"erro": "Muitas exportações em sequência. Aguarde 1 minuto e tente novamente."}), 429

    ano_atual = datetime.now().year
    data_inicio = request.args.get("data_inicio") or f"{ano_atual}-01-01"
    data_fim = request.args.get("data_fim") or f"{ano_atual}-12-31"

    setor_id = request.args.get("setor_id", type=int) or None
    setor_destino_id = request.args.get("setor_destino_id", type=int) or None
    fornecedor_id = request.args.get("fornecedor_id", type=int) or None
    categoria_id = request.args.get("categoria_id", type=int) or None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    try:
        despesas = database.buscar_despesas_periodo(
            data_inicio=data_inicio,
            data_fim=data_fim,
            setor_id=setor_id,
            setor_destino_id=setor_destino_id,
            fornecedor_id=fornecedor_id,
            categoria_id=categoria_id,
        )

        buffer_texto = io.StringIO()
        writer = csv.writer(buffer_texto, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")

        writer.writerow([
            "ID",
            "Data da Compra",
            "Descrição",
            "Setor Responsável",
            "Setor de Destino",
            "Fornecedor",
            "Categoria",
            "Destino / Finalidade",
            "Valor Numérico (R$)",
            "Valor Formatado",
        ])

        for d in despesas:
            valor_num_br = f"{float(d.get('valor', 0)):.2f}".replace(".", ",")
            writer.writerow([
                d.get("id", ""),
                _sanitizar_celula_csv(d.get("data", "")),
                _sanitizar_celula_csv(d.get("descricao", "")),
                _sanitizar_celula_csv(d.get("setor", "")),
                _sanitizar_celula_csv(d.get("setor_destino", d.get("setor", ""))),
                _sanitizar_celula_csv(d.get("fornecedor", "")),
                _sanitizar_celula_csv(d.get("categoria", "")),
                _sanitizar_celula_csv(d.get("destino", "")),
                valor_num_br,
                _sanitizar_celula_csv(d.get("valor_fmt", "")),
            ])

        conteudo_bytes = buffer_texto.getvalue().encode("utf-8-sig")
        buffer_csv = io.BytesIO(conteudo_bytes)
        nome_arquivo = f"Despesas_Empresariais_{timestamp}.csv"

        return send_file(
            buffer_csv,
            as_attachment=True,
            download_name=nome_arquivo,
            mimetype="text/csv; charset=utf-8",
        )
    except Exception as e:
        log.error(f"Erro ao exportar CSV: {e}")
        return jsonify({"erro": "Falha interna ao gerar o arquivo CSV."}), 500


# ── API: Identidade da Empresa (Nome e Ícone) ────────────────────────────────
@app.route("/api/configuracao-empresa", methods=["GET"])
@login_required
def api_obter_config_empresa():
    """Retorna a configuração atual de nome e ícone da empresa."""
    return jsonify(database.obter_configuracao_empresa())


@app.route("/api/configuracao-empresa", methods=["PUT"])
@login_required
@admin_required
def api_salvar_config_empresa():
    """Atualiza o nome e o ícone da empresa exibidos no cabeçalho (exclusivo admin)."""
    try:
        dados = request.get_json(silent=True) or {}
        cfg = database.salvar_configuracao_empresa(
            nome_empresa=dados.get("nome_empresa", ""),
            icone_tipo=dados.get("icone_tipo", "preset"),
            icone_preset=dados.get("icone_preset", "cifrao"),
            icone_imagem=dados.get("icone_imagem"),
        )
        return jsonify({
            "sucesso": True,
            "mensagem": "Identidade da empresa atualizada com sucesso!",
            "configuracao": cfg,
        })
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400
    except Exception as e:
        log.error(f"Erro ao salvar configuração da empresa: {e}")
        return jsonify({"erro": "Não foi possível salvar a identidade da empresa."}), 500


@app.route("/api/configuracao-empresa", methods=["DELETE"])
@login_required
@admin_required
def api_resetar_config_empresa():
    """Restaura nome e ícone da empresa para o padrão do sistema (exclusivo admin)."""
    try:
        cfg = database.resetar_configuracao_empresa()
        return jsonify({
            "sucesso": True,
            "mensagem": "Identidade restaurada para o padrão do sistema.",
            "configuracao": cfg,
        })
    except Exception as e:
        log.error(f"Erro ao restaurar configuração da empresa: {e}")
        return jsonify({"erro": "Não foi possível restaurar o padrão da empresa."}), 500


# ── Tratamento Global de Erros (Sem exposição de stack traces) ───────────────

def _resposta_erro_segura(status: int, mensagem: str):
    if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
        return jsonify({"erro": mensagem}), status
    return (mensagem, status, {"Content-Type": "text/plain; charset=utf-8"})


@app.errorhandler(400)
def _erro_400(_e):
    return _resposta_erro_segura(400, "Requisição inválida.")


@app.errorhandler(403)
def _erro_403(_e):
    return _resposta_erro_segura(403, "Acesso negado.")


@app.errorhandler(404)
def _erro_404(_e):
    return _resposta_erro_segura(404, "Recurso não encontrado.")


@app.errorhandler(405)
def _erro_405(_e):
    return _resposta_erro_segura(405, "Método HTTP não permitido.")


@app.errorhandler(413)
def _erro_413(_e):
    _registrar_evento_seguranca("payload_too_large", f"limit={config.MAX_CONTENT_LENGTH}")
    return _resposta_erro_segura(413, "O tamanho dos dados enviados excede o limite permitido pelo servidor.")


@app.errorhandler(500)
def _erro_500(e):
    log.exception(f"Erro interno não tratado em {request.method} {request.path}: {e}")
    return _resposta_erro_segura(500, "Erro interno do servidor. Tente novamente em instantes.")


if __name__ == "__main__":
    app.run(debug=config.FLASK_DEBUG, port=config.FLASK_PORT)
