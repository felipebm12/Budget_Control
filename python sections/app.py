import csv
import hmac
import html
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from flask import Flask, abort, render_template, jsonify, request, send_file, send_from_directory, redirect, url_for, flash, session, make_response
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.middleware.proxy_fix import ProxyFix
import config
import database
import report
import password_validation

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

# ── Rate Limiting em 3 Camadas (Redis -> PostgreSQL -> Memória) e Lockout ────
_rate_limit_lock = threading.Lock()
_rate_limit_buckets: dict[str, list[float]] = {}
_lockout_mem_buckets: dict[str, dict[str, float]] = {}
_RATE_LIMIT_MAX_KEYS = 5000

_LOGIN_LOCKOUT_JANELA = 3600
_LOGIN_LOCKOUT_DEGRAUS: list[tuple[int, int]] = [
    (6, 120),    # 6 falhas -> 2 minutos
    (10, 900),   # 10 falhas -> 15 minutos
    (15, 3600),  # 15+ falhas -> 60 minutos
]

_redis_lock = threading.Lock()
_redis_client = None
_redis_pid: int | None = None
_redis_init_failed = False

_REDIS_RL_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    ttl = tonumber(ARGV[1])
end
return {current, ttl}
"""


def _obter_redis_client():
    """Retorna cliente Redis fork-safe quando REDIS_URL estiver configurado, ou None para usar fallback."""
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
            log.warning(f"Redis indisponível para rate limiting (usando fallback): {e}")
            return None


def _obter_ip_cliente() -> str:
    """Retorna o IP do cliente já resolvido com segurança pelo ProxyFix (impede spoof de X-Forwarded-For)."""
    return request.remote_addr or "unknown"


def _registrar_evento_seguranca(evento: str, detalhes: str, nivel: str = "warning") -> None:
    """Registra eventos críticos de segurança (logins suspeitos, CSRF, CORS, 403, OTP, reCAPTCHA) em Logs/security.log."""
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


def _formatar_tempo_espera(segundos: int) -> str:
    """Formata segundos em texto amigável pt-BR para feedback ao usuário em bloqueios 429."""
    seg = max(1, int(segundos))
    if seg < 60:
        return f"{seg} segundo{'s' if seg != 1 else ''}"
    minutos, resto = divmod(seg, 60)
    if minutos >= 60:
        horas, mins = divmod(minutos, 60)
        if mins:
            return f"{horas} hora{'s' if horas != 1 else ''} e {mins} minuto{'s' if mins != 1 else ''}"
        return f"{horas} hora{'s' if horas != 1 else ''}"
    if resto:
        return f"{minutos} minuto{'s' if minutos != 1 else ''} e {resto} segundo{'s' if resto != 1 else ''}"
    return f"{minutos} minuto{'s' if minutos != 1 else ''}"


def _aplicar_headers_rate_limit(resp_obj, resultado_rl: dict):
    """Injeta cabeçalhos HTTP padrão de rate limit (Retry-After e X-RateLimit-*) na resposta."""
    resp = make_response(resp_obj)
    limite = int(resultado_rl.get("limite", 0))
    restante = max(0, int(resultado_rl.get("restante", 0)))
    retry_after = int(resultado_rl.get("retry_after", 0))
    reset_epoch = int(resultado_rl.get("reset_epoch", int(time.time()) + max(1, retry_after)))
    if limite > 0:
        resp.headers["X-RateLimit-Limit"] = str(limite)
        resp.headers["X-RateLimit-Remaining"] = str(restante)
        resp.headers["X-RateLimit-Reset"] = str(reset_epoch)
    if retry_after > 0:
        resp.headers["Retry-After"] = str(retry_after)
    return resp


def _avaliar_rate_limit(
    chave: str,
    max_tentativas: int,
    janela_segundos: int,
    persistente: bool = False,
) -> dict:
    """
    Avalia e consome 1 unidade do bucket de rate limit.
    Hierarquia:
      1. Redis (se REDIS_URL configurado)
      2. PostgreSQL public.rate_limits (se persistente=True e RATE_LIMIT_PG_FALLBACK=1)
      3. Memória local thread-safe (fallback final)
    Retorna dict {permitido, contagem, limite, restante, retry_after, reset_epoch}.
    """
    limite = max(1, int(max_tentativas))
    janela = max(1, int(janela_segundos))
    agora_epoch = int(time.time())

    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            chave_redis = f"{config.RATE_LIMIT_KEY_PREFIX}{chave}"
            res_lua = cliente_redis.eval(_REDIS_RL_LUA, 1, chave_redis, janela)
            if isinstance(res_lua, (list, tuple)) and len(res_lua) >= 2:
                contagem = int(res_lua[0])
                ttl = max(1, int(res_lua[1]))
            else:
                contagem = int(res_lua)
                ttl = janela
            permitido = contagem <= limite
            return {
                "permitido": permitido,
                "contagem": contagem,
                "limite": limite,
                "restante": max(0, limite - contagem),
                "retry_after": 0 if permitido else ttl,
                "reset_epoch": agora_epoch + ttl,
            }
        except Exception as e:
            log.warning(f"Falha temporária no Redis de rate limiting (usando fallback): {e}")

    if persistente and config.RATE_LIMIT_PG_FALLBACK:
        try:
            return database.consumir_rate_limit_pg(chave, limite, janela)
        except Exception as e:
            log.debug(f"Fallback em memória para rate limit '{chave}' (PostgreSQL indisponível): {e}")

    agora = time.monotonic()
    with _rate_limit_lock:
        if len(_rate_limit_buckets) > 1000:
            chaves_expiradas = [
                k for k, ts in _rate_limit_buckets.items()
                if not ts or (agora - ts[-1]) >= janela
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
        timestamps = [t for t in timestamps if (agora - t) < janela]
        if len(timestamps) >= limite:
            _rate_limit_buckets[chave] = timestamps
            mais_antigo = timestamps[0] if timestamps else agora
            retry_after = max(1, math.ceil(janela - (agora - mais_antigo)))
            return {
                "permitido": False,
                "contagem": len(timestamps),
                "limite": limite,
                "restante": 0,
                "retry_after": retry_after,
                "reset_epoch": agora_epoch + retry_after,
            }
        timestamps.append(agora)
        _rate_limit_buckets[chave] = timestamps
        mais_antigo = timestamps[0]
        ttl_rest = max(1, math.ceil(janela - (agora - mais_antigo)))
        return {
            "permitido": True,
            "contagem": len(timestamps),
            "limite": limite,
            "restante": max(0, limite - len(timestamps)),
            "retry_after": 0,
            "reset_epoch": agora_epoch + ttl_rest,
        }


def _verificar_rate_limit(
    chave: str,
    max_tentativas: int,
    janela_segundos: int,
    persistente: bool = False,
) -> bool:
    """Wrapper booleano retrocompatível sobre _avaliar_rate_limit."""
    return bool(_avaliar_rate_limit(chave, max_tentativas, janela_segundos, persistente=persistente)["permitido"])


def _limpar_rate_limit(chave: str, persistente: bool = False) -> None:
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            cliente_redis.delete(f"{config.RATE_LIMIT_KEY_PREFIX}{chave}")
        except Exception:
            pass
    if persistente and config.RATE_LIMIT_PG_FALLBACK:
        try:
            database.limpar_rate_limit_pg(chave)
        except Exception:
            pass
    with _rate_limit_lock:
        _rate_limit_buckets.pop(chave, None)
        _lockout_mem_buckets.pop(chave, None)


def _verificar_lockout(chave: str) -> int:
    """Retorna quantos segundos restam de bloqueio progressivo ativo (0 se livre)."""
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            ttl = cliente_redis.ttl(f"{config.RATE_LIMIT_KEY_PREFIX}lock:{chave}")
            if isinstance(ttl, int) and ttl > 0:
                return ttl
            return 0
        except Exception:
            pass
    if config.RATE_LIMIT_PG_FALLBACK:
        try:
            return database.verificar_lockout_pg(f"lock:{chave}")
        except Exception:
            pass
    agora = time.monotonic()
    with _rate_limit_lock:
        estado = _lockout_mem_buckets.get(chave)
        if not estado:
            return 0
        bloqueado_ate = float(estado.get("bloqueado_ate", 0.0))
        if bloqueado_ate > agora:
            return max(1, math.ceil(bloqueado_ate - agora))
        return 0


def _registrar_falha_lockout(chave: str) -> dict:
    """Registra uma falha de autenticação e aplica bloqueio progressivo (6 -> 2m, 10 -> 15m, 15+ -> 60m)."""
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            chave_cnt = f"{config.RATE_LIMIT_KEY_PREFIX}fail:{chave}"
            res = cliente_redis.eval(_REDIS_RL_LUA, 1, chave_cnt, _LOGIN_LOCKOUT_JANELA)
            falhas = int(res[0]) if isinstance(res, (list, tuple)) else int(res)
            bloqueio = 0
            for min_f, dur in _LOGIN_LOCKOUT_DEGRAUS:
                if falhas >= min_f:
                    bloqueio = max(bloqueio, dur)
            if bloqueio > 0:
                cliente_redis.setex(f"{config.RATE_LIMIT_KEY_PREFIX}lock:{chave}", bloqueio, "1")
            return {"falhas": falhas, "bloqueio_segundos": bloqueio}
        except Exception:
            pass
    if config.RATE_LIMIT_PG_FALLBACK:
        try:
            return database.registrar_falha_lockout_pg(
                f"lock:{chave}",
                _LOGIN_LOCKOUT_JANELA,
                _LOGIN_LOCKOUT_DEGRAUS,
            )
        except Exception:
            pass

    agora = time.monotonic()
    with _rate_limit_lock:
        estado = _lockout_mem_buckets.get(chave)
        if not estado or (agora - float(estado.get("inicio", 0.0))) >= _LOGIN_LOCKOUT_JANELA:
            estado = {"inicio": agora, "falhas": 0.0, "bloqueado_ate": 0.0}
        falhas = int(estado["falhas"]) + 1
        estado["falhas"] = float(falhas)
        bloqueio = 0
        for min_f, dur in _LOGIN_LOCKOUT_DEGRAUS:
            if falhas >= min_f:
                bloqueio = max(bloqueio, dur)
        if bloqueio > 0:
            estado["bloqueado_ate"] = max(float(estado.get("bloqueado_ate", 0.0)), agora + bloqueio)
        _lockout_mem_buckets[chave] = estado
        return {"falhas": falhas, "bloqueio_segundos": bloqueio}


def _limpar_lockout(chave: str) -> None:
    """Limpa contadores de falha e bloqueio progressivo após autenticação bem-sucedida."""
    cliente_redis = _obter_redis_client()
    if cliente_redis is not None:
        try:
            cliente_redis.delete(
                f"{config.RATE_LIMIT_KEY_PREFIX}fail:{chave}",
                f"{config.RATE_LIMIT_KEY_PREFIX}lock:{chave}",
            )
        except Exception:
            pass
    if config.RATE_LIMIT_PG_FALLBACK:
        try:
            database.limpar_rate_limit_pg(f"lock:{chave}")
        except Exception:
            pass
    with _rate_limit_lock:
        _lockout_mem_buckets.pop(chave, None)


def _limpar_lockout_conta(username: str, email: str = "", identificador: str = "") -> None:
    """Limpa lockout progressivo e rate limit de login para username, e-mail e identificador informados."""
    chaves: set[str] = set()
    for bruto in (username, email, identificador):
        norm = (bruto or "").strip().lower()
        if norm:
            chaves.add(norm)
    for chave in chaves:
        _limpar_lockout(f"login_user:{chave}")
        _limpar_rate_limit(f"login_user:{chave}", persistente=True)


def _gerar_csrf_token() -> str:
    """Gera (ou retorna) o token CSRF criptográfico associado à sessão atual."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def _recaptcha_habilitado() -> bool:
    """Retorna True se Google reCAPTCHA v2 estiver ativo e com Site/Secret Keys configuradas."""
    return bool(config.RECAPTCHA_ENABLED and config.RECAPTCHA_SITE_KEY and config.RECAPTCHA_SECRET_KEY)


@app.context_processor
def _injetar_csrf_templates():
    """Disponibiliza csrf_token(), empresa_config e dados públicos do reCAPTCHA nos templates Jinja2."""
    rec_on = _recaptcha_habilitado()
    return {
        "csrf_token": _gerar_csrf_token,
        "empresa_config": database.obter_configuracao_empresa(),
        "recaptcha_habilitado": rec_on,
        "recaptcha_site_key": config.RECAPTCHA_SITE_KEY if rec_on else "",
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
        rl_api = _avaliar_rate_limit(chave_api, max_tentativas=config.RL_API_GLOBAL_MAX, janela_segundos=60, persistente=False)
        if not rl_api["permitido"]:
            _registrar_evento_seguranca("api_rate_limit", f"bucket={chave_api}")
            resp_429 = jsonify({
                "erro": f"Limite de requisições excedido. Aguarde {_formatar_tempo_espera(rl_api['retry_after'])} e tente novamente."
            })
            resp_429.status_code = 429
            return _aplicar_headers_rate_limit(resp_429, rl_api)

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
    """Adiciona cabeçalhos HTTP de segurança (CSP escopada para reCAPTCHA, HSTS, COOP/CORP, CORS) e Cache-Control."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")

    if _recaptcha_habilitado() and request.path in ("/login", "/esqueci-senha"):
        csp_valor = (
            "default-src 'self'; "
            "script-src 'self' https://www.google.com/recaptcha/ https://www.gstatic.com/recaptcha/; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https://www.gstatic.com/recaptcha/; "
            "font-src 'self' data:; "
            "connect-src 'self' https://www.google.com/recaptcha/; "
            "frame-src https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "object-src 'none'"
        )
    else:
        csp_valor = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "object-src 'none'"
        )
    response.headers.setdefault("Content-Security-Policy", csp_valor)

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
        or request.path in (
            "/",
            "/login",
            "/logout",
            "/esqueci-senha",
            "/esqueci-senha/verificar",
            "/esqueci-senha/reenviar",
            "/esqueci-senha/nova-senha",
            "/confirmar-cadastro",
            "/confirmar-cadastro/reenviar",
        )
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
        self.telefone = data.get("telefone", "")
        self.email_confirmado = bool(data.get("email_confirmado", True))
        self.supabase_auth_id = data.get("supabase_auth_id", "")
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


# ── Notificações de Segurança por E-mail (Padrão Visual #FF7500) ─────────────

def _enviar_email_smtp_html(
    destinatario_email: str,
    assunto: str,
    corpo_texto: str,
    corpo_html: str,
) -> bool:
    """Envia um e-mail multipart texto/HTML via SMTP configurado no .env."""
    if not destinatario_email or not config.SMTP_HOST:
        return False
    if config.SMTP_PORT == 465 and not config.SMTP_USE_SSL:
        log.warning(
            "SMTP_PORT=465 configurado sem SMTP_USE_SSL=1; conexões na porta 465 normalmente exigem SMTP_USE_SSL=1 e SMTP_USE_TLS=0."
        )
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
        return True
    except Exception as e:
        log.error(f"Falha ao enviar notificação SMTP para '{destinatario_email}': {e}")
        return False


def _enviar_notificacao_senha_alterada_async(email: str, nome_usuario: str) -> None:
    """Dispara aviso de segurança informando que a senha da conta foi alterada."""
    if not email or not config.SMTP_HOST:
        return
    email_esc = html.escape(email)
    assunto = "Sua senha foi alterada — Controle de Despesas"
    corpo_texto = (
        f"Olá, {nome_usuario or email}!\n\n"
        f"Este é um aviso de segurança para confirmar que a senha da conta {email} foi alterada com sucesso.\n\n"
        f"Se você não reconhece esta alteração, redefina sua senha imediatamente e contate a equipe de TI.\n"
    )
    corpo_html = f"""\
<!doctype html>
<html lang="pt-BR">
  <body style="margin:0;padding:24px;background:#f5f2ee;font-family:Arial,Helvetica,sans-serif;color:#1f1b18;">
    <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e6dfd7;border-radius:12px;overflow:hidden;">
      <div style="padding:18px 24px;background:#FF7500;color:#ffffff;">
        <div style="font-size:12px;opacity:0.9;letter-spacing:0.4px;text-transform:uppercase;">FAS Assist • Controle de Despesas</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">Sua senha foi alterada</div>
      </div>
      <div style="padding:24px;font-size:14px;line-height:1.6;">
        <p style="margin-top:0;">Olá,</p>
        <p>Este é um aviso de segurança para confirmar que a senha da conta <strong>{email_esc}</strong> foi alterada com sucesso.</p>
        <div style="margin:20px 0;padding:16px 20px;background:#faf8f5;border:1px dashed #d97757;border-radius:10px;">
          <div style="font-size:13px;font-weight:700;color:#1f1b18;margin-bottom:4px;">Foi você quem realizou esta alteração?</div>
          <div style="font-size:13px;color:#5c534c;">Se sim, nenhuma ação é necessária e você já pode acessar o sistema normalmente com sua nova senha.</div>
        </div>
        <p style="font-size:13px;color:#5c534c;">
          <strong>Não reconhece esta alteração?</strong> Redefina sua senha imediatamente na tela de login e entre em contato com nossa equipe por qualquer um dos e-mails <strong>felipemalta@fasassist.com.br / rayansilva@fasassist.com.br / yago@fasassist.com.br</strong>.
        </p>
        <p style="font-size:13px;color:#5c534c;">Por segurança, nunca solicitamos sua senha ou códigos de acesso por e-mail, telefone ou mensagens.</p>
      </div>
      <div style="padding:12px 24px;background:#faf8f5;border-top:1px solid #ece5dd;font-size:12px;color:#7a7069;">
        Controle Corporativo de Despesas • FAS Assist
      </div>
    </div>
  </body>
</html>
"""
    _obter_mail_executor().submit(_enviar_email_smtp_html, email, assunto, corpo_texto, corpo_html)


def _enviar_notificacao_telefone_alterado_async(
    email: str,
    nome_usuario: str,
    telefone_anterior: str,
    telefone_novo: str,
) -> None:
    """Dispara aviso de segurança informando que o número de telefone da conta foi alterado."""
    if not email or not config.SMTP_HOST:
        return
    ant_lbl = html.escape(telefone_anterior or "(não cadastrado)")
    nov_lbl = html.escape(telefone_novo or "(removido)")
    assunto = "Seu número de telefone foi alterado — Controle de Despesas"
    corpo_texto = (
        f"Olá, {nome_usuario or email}!\n\n"
        f"Informamos que o número de telefone vinculado à sua conta foi alterado de "
        f"{telefone_anterior or '(não cadastrado)'} para {telefone_novo or '(removido)'}.\n\n"
        f"Se você não reconhece esta alteração, redefina sua senha imediatamente e contate a equipe de TI.\n"
    )
    corpo_html = f"""\
<!doctype html>
<html lang="pt-BR">
  <body style="margin:0;padding:24px;background:#f5f2ee;font-family:Arial,Helvetica,sans-serif;color:#1f1b18;">
    <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e6dfd7;border-radius:12px;overflow:hidden;">
      <div style="padding:18px 24px;background:#FF7500;color:#ffffff;">
        <div style="font-size:12px;opacity:0.9;letter-spacing:0.4px;text-transform:uppercase;">FAS Assist • Controle de Despesas</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">Seu número de telefone foi alterado</div>
      </div>
      <div style="padding:24px;font-size:14px;line-height:1.6;">
        <p style="margin-top:0;">Olá,</p>
        <p>Este é um aviso de segurança para informar que o número de telefone vinculado à sua conta foi alterado de <strong>{ant_lbl}</strong> para <strong>{nov_lbl}</strong>.</p>
        <div style="margin:20px 0;padding:16px 20px;background:#faf8f5;border:1px dashed #d97757;border-radius:10px;">
          <div style="font-size:13px;font-weight:700;color:#1f1b18;margin-bottom:4px;">Foi você quem realizou esta alteração?</div>
          <div style="font-size:13px;color:#5c534c;">Se sim, nenhuma ação é necessária — seu novo número já está atualizado com segurança.</div>
        </div>
        <p style="font-size:13px;color:#5c534c;">
          <strong>Não reconhece esta alteração?</strong> Redefina sua senha imediatamente e entre em contato com nossa equipe por qualquer um dos e-mails <strong>felipemalta@fasassist.com.br / rayansilva@fasassist.com.br / yago@fasassist.com.br</strong>.
        </p>
        <p style="font-size:13px;color:#5c534c;">Por segurança, nunca solicitamos sua senha ou códigos de acesso por e-mail, telefone ou mensagens.</p>
      </div>
      <div style="padding:12px 24px;background:#faf8f5;border-top:1px solid #ece5dd;font-size:12px;color:#7a7069;">
        Controle Corporativo de Despesas • FAS Assist
      </div>
    </div>
  </body>
</html>
"""
    _obter_mail_executor().submit(_enviar_email_smtp_html, email, assunto, corpo_texto, corpo_html)


def _enviar_email_otp_smtp(
    destinatario_email: str,
    codigo_otp: str,
    tipo: str,
    expira_minutos: int,
) -> bool:
    """Envia código OTP de 6 dígitos via SMTP configurado no .env (padrão visual #FF7500)."""
    textos_por_tipo = {
        "reset_senha": (
            "Código de Verificação — Recuperação de Senha",
            "Recuperação de Senha",
            "Recebemos uma solicitação para redefinir a senha da sua conta.",
        ),
        "confirmar_cadastro": (
            "Código de Verificação — Confirmação de E-mail",
            "Confirmar E-mail de Acesso",
            "Use o código abaixo para confirmar seu e-mail e concluir seu primeiro acesso.",
        ),
        "troca_email": (
            "Código de Verificação — Alteração de E-mail",
            "Confirmar Novo E-mail",
            "Use o código abaixo para confirmar a alteração do endereço de e-mail da sua conta.",
        ),
    }
    assunto, titulo, descricao = textos_por_tipo.get(tipo, textos_por_tipo["reset_senha"])
    codigo_esc = html.escape(codigo_otp)
    titulo_esc = html.escape(titulo)
    descricao_esc = html.escape(descricao)
    expira_int = max(1, int(expira_minutos or 10))

    corpo_texto = (
        f"Olá!\n\n"
        f"{descricao}\n\n"
        f"Seu código de verificação de 6 dígitos é:\n\n"
        f"    {codigo_otp}\n\n"
        f"Este código é de uso único e expira em {expira_int} minutos.\n"
        f"Por segurança, nunca compartilhe este código com terceiros.\n\n"
        f"Se você não solicitou este código, ignore este e-mail com segurança.\n"
    )
    corpo_html = f"""\
<!doctype html>
<html lang="pt-BR">
  <body style="margin:0;padding:24px;background:#f5f2ee;font-family:Arial,Helvetica,sans-serif;color:#1f1b18;">
    <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e6dfd7;border-radius:12px;overflow:hidden;">
      <div style="padding:18px 24px;background:#FF7500;color:#ffffff;">
        <div style="font-size:12px;opacity:0.9;letter-spacing:0.4px;text-transform:uppercase;">FAS Assist • Controle de Despesas</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">{titulo_esc}</div>
      </div>
      <div style="padding:24px;font-size:14px;line-height:1.6;">
        <p style="margin-top:0;">Olá,</p>
        <p>{descricao_esc}</p>
        <div style="margin:24px 0;padding:20px;background:#faf8f5;border:1px dashed #d97757;border-radius:10px;text-align:center;">
          <div style="font-size:12px;text-transform:uppercase;letter-spacing:0.8px;color:#7a7069;margin-bottom:8px;">Código de verificação</div>
          <div style="font-family:'Courier New',Courier,monospace;font-size:32px;font-weight:700;letter-spacing:6px;color:#1f1b18;">{codigo_esc}</div>
        </div>
        <p style="font-size:13px;color:#5c534c;">
          Este código é de <strong>uso único</strong> e expira em <strong>{expira_int} minutos</strong>.
        </p>
        <p style="font-size:13px;color:#5c534c;">
          Se você não solicitou este código, ignore este e-mail com segurança. Por proteção, nunca compartilhe sua senha ou códigos de acesso.
        </p>
      </div>
      <div style="padding:12px 24px;background:#faf8f5;border-top:1px solid #ece5dd;font-size:12px;color:#7a7069;">
        Controle Corporativo de Despesas • FAS Assist
      </div>
    </div>
  </body>
</html>
"""
    enviado = _enviar_email_smtp_html(destinatario_email, assunto, corpo_texto, corpo_html)
    if enviado:
        log.info(f"Código OTP ({tipo}) enviado via SMTP para '{_mascarar_email(destinatario_email)}'.")
    return enviado


# ── Google reCAPTCHA v2 Checkbox (Validação Server-Side Fail-Closed) ─────────

def _validar_recaptcha_v2(token: str, ip_cliente: str) -> tuple[bool, str]:
    """
    Valida o token g-recaptcha-response contra a API oficial do Google reCAPTCHA v2.
    Fail-closed em caso de erro de rede/timeout/hostname divergente.
    """
    if not _recaptcha_habilitado():
        return True, ""

    token = (token or "").strip()
    if not token:
        _registrar_evento_seguranca("recaptcha_missing", "reason=empty_token")
        return False, "Confirme que você não é um robô marcando o reCAPTCHA."

    payload = urllib.parse.urlencode({
        "secret": config.RECAPTCHA_SECRET_KEY,
        "response": token,
        "remoteip": ip_cliente,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://www.google.com/recaptcha/api/siteverify",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=config.RECAPTCHA_VERIFY_TIMEOUT, context=ctx) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log.error(f"Falha ao validar Google reCAPTCHA: {e}")
        _registrar_evento_seguranca("recaptcha_error", f"error=\"{str(e)[:120]}\"")
        return False, "Não foi possível validar a verificação de segurança (reCAPTCHA). Tente novamente."

    if not isinstance(dados, dict) or dados.get("success") is not True:
        codigos = ",".join(dados.get("error-codes", [])) if isinstance(dados, dict) else "invalid_json"
        _registrar_evento_seguranca("recaptcha_failed", f"codes=\"{codigos[:120]}\"")
        return False, "Verificação de segurança (reCAPTCHA) inválida ou expirada. Marque novamente."

    if config.RECAPTCHA_VERIFY_HOSTNAME:
        hostname_retornado = (dados.get("hostname") or "").strip().lower()
        hosts_aceitos = {(request.host or "").split(":")[0].strip().lower()}
        if config.APP_BASE_URL:
            host_base = (urlsplit(config.APP_BASE_URL).hostname or "").strip().lower()
            if host_base:
                hosts_aceitos.add(host_base)
        if hostname_retornado and hosts_aceitos and hostname_retornado not in hosts_aceitos:
            _registrar_evento_seguranca(
                "recaptcha_hostname_mismatch",
                f"returned=\"{hostname_retornado[:80]}\" expected=\"{','.join(sorted(hosts_aceitos))[:80]}\"",
            )
            return False, "Verificação de segurança (reCAPTCHA) incompatível com este domínio."

    return True, ""


# ── Cliente Supabase Auth REST API + Envio SMTP Híbrido (OTP de 6 dígitos) ──

_OTP_CODE_RE = re.compile(r"^\d{6}$")


def _smtp_configurado() -> bool:
    """Retorna True se SMTP_HOST estiver configurado para envio de e-mails."""
    return bool(config.SMTP_HOST)


def _supabase_auth_configurado() -> bool:
    """Retorna True se SUPABASE_URL e ao menos uma API key do Supabase estiverem configuradas."""
    return bool(config.SUPABASE_URL and (config.SUPABASE_ANON_KEY or config.SUPABASE_SERVICE_ROLE_KEY))


def _otp_provider_efetivo() -> str:
    """Retorna a estratégia OTP ativa normalizada ('auto', 'supabase' ou 'smtp')."""
    provedor = (getattr(config, "OTP_PROVIDER", "auto") or "auto").strip().lower()
    return provedor if provedor in ("auto", "supabase", "smtp") else "auto"


def _otp_envio_disponivel() -> bool:
    """Indica se há ao menos um canal operacional para envio de códigos OTP no ambiente atual."""
    provedor = _otp_provider_efetivo()
    if provedor == "supabase":
        return _supabase_auth_configurado() or config.FLASK_DEBUG
    if provedor == "smtp":
        return _smtp_configurado() or config.FLASK_DEBUG
    return _supabase_auth_configurado() or _smtp_configurado() or config.FLASK_DEBUG


def _eh_jwt_legado(chave: str) -> bool:
    """Retorna True apenas para chaves JWT legadas (3 segmentos separados por '.'), excluindo sb_secret_/sb_publishable_."""
    chave_limpa = (chave or "").strip()
    if not chave_limpa or chave_limpa.startswith(("sb_secret_", "sb_publishable_")):
        return False
    return chave_limpa.count(".") == 2


def _extrair_erro_supabase(dados) -> str:
    """Extrai código e mensagem de erro retornados pelo GoTrue / Supabase Auth para diagnóstico seguro em logs."""
    if not isinstance(dados, dict):
        return str(dados)[:200]
    code = str(dados.get("error_code") or dados.get("code") or "").strip()
    msg = str(
        dados.get("msg")
        or dados.get("message")
        or dados.get("error_description")
        or dados.get("error")
        or ""
    ).strip()
    if code and msg:
        return f"{code}: {msg}"[:220]
    return (code or msg or "sem detalhes")[:220]


def _supabase_http_request(
    metodo: str,
    caminho: str,
    payload: dict | None = None,
    usar_service_role: bool = False,
) -> tuple[int, dict]:
    """Executa requisição JSON para a API REST do Supabase Auth usando urllib stdlib."""
    url = f"{config.SUPABASE_URL}{caminho}"
    if usar_service_role:
        api_key = config.SUPABASE_SERVICE_ROLE_KEY
    else:
        api_key = config.SUPABASE_ANON_KEY or config.SUPABASE_SERVICE_ROLE_KEY

    headers = {
        "Content-Type": "application/json",
        "apikey": api_key,
    }
    # Chaves opacas sb_secret_... / sb_publishable_... não são JWTs e não devem ir em Authorization: Bearer.
    if usar_service_role and api_key and _eh_jwt_legado(api_key):
        headers["Authorization"] = f"Bearer {api_key}"

    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=metodo)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=config.SUPABASE_AUTH_TIMEOUT, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as he:
        raw = he.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except Exception:
            parsed = {"msg": raw[:200]}
        return int(he.code), parsed
    except Exception as e:
        log.error(f"Erro de conexão com Supabase Auth ({metodo} {caminho}): {e}")
        return 0, {"error": str(e)}


def _supabase_garantir_usuario_auth_detalhado(email: str, telefone: str = "") -> tuple[bool, str | None]:
    """
    Garante de forma idempotente que o e-mail exista confirmado em auth.users do Supabase.
    Retorna (garantido, auth_id). Trata 422 de usuário já existente como garantido=True.
    """
    if not config.SUPABASE_URL or not config.SUPABASE_SERVICE_ROLE_KEY:
        return False, None
    payload = {"email": email, "email_confirm": True}
    if telefone:
        payload["phone"] = telefone
        payload["phone_confirm"] = True
    status, dados = _supabase_http_request("POST", "/auth/v1/admin/users", payload, usar_service_role=True)
    if 200 <= status < 300 and isinstance(dados, dict):
        return True, (dados.get("id") or "").strip() or None
    erro_txt = _extrair_erro_supabase(dados)
    erro_low = erro_txt.lower()
    if status == 422 and any(
        termo in erro_low
        for termo in ("email_exists", "already been registered", "already registered", "already exists")
    ):
        return True, None
    log.warning(f"Supabase Auth falhou ao garantir usuário em auth.users (status={status}): {erro_txt}")
    return False, None


def _supabase_garantir_usuario_auth(email: str, telefone: str = "") -> str | None:
    """Wrapper retrocompatível que retorna apenas o UUID criado em auth.users (ou None)."""
    return _supabase_garantir_usuario_auth_detalhado(email, telefone)[1]


def _supabase_enviar_otp_email(email: str) -> bool:
    """Dispara código OTP de 6 dígitos por e-mail usando Supabase Auth (/auth/v1/otp)."""
    if not _supabase_auth_configurado():
        return False
    usuario_garantido, _ = _supabase_garantir_usuario_auth_detalhado(email)
    create_user = not usuario_garantido
    payload = {
        "email": email,
        "create_user": create_user,
    }
    status, dados = _supabase_http_request("POST", "/auth/v1/otp", payload, usar_service_role=False)
    if 200 <= status < 300:
        return True

    erro_txt = _extrair_erro_supabase(dados)
    erro_low = erro_txt.lower()
    if not create_user and status in (400, 422) and any(
        termo in erro_low for termo in ("otp_disabled", "signups not allowed", "user not found")
    ):
        log.warning(
            f"Supabase Auth /otp rejeitou create_user=False ({erro_txt}); tentando novamente com create_user=True."
        )
        status, dados = _supabase_http_request(
            "POST",
            "/auth/v1/otp",
            {"email": email, "create_user": True},
            usar_service_role=False,
        )
        if 200 <= status < 300:
            return True
        erro_txt = _extrair_erro_supabase(dados)
        erro_low = erro_txt.lower()

    dica = ""
    if "email_address_not_authorized" in erro_low:
        dica = " [Dica: configure Custom SMTP no painel do Supabase Auth para enviar fora da equipe.]"
    elif "over_email_send_rate_limit" in erro_low or status == 429:
        dica = " [Dica: limite de e-mails do Supabase atingido; configure Custom SMTP e ajuste Rate Limits.]"
    log.error(f"Supabase Auth falhou ao enviar OTP (status={status}): {erro_txt}{dica}")
    return False


def _supabase_verificar_otp_email(email: str, codigo: str) -> tuple[bool, str]:
    """Verifica um código OTP de 6 dígitos junto ao Supabase Auth (/auth/v1/verify)."""
    if not _supabase_auth_configurado():
        return False, ""
    for tipo_verify in ("email", "signup"):
        status, dados = _supabase_http_request(
            "POST",
            "/auth/v1/verify",
            {"email": email, "token": codigo, "type": tipo_verify},
            usar_service_role=False,
        )
        if 200 <= status < 300 and isinstance(dados, dict):
            user_obj = dados.get("user") if isinstance(dados.get("user"), dict) else {}
            auth_id = (user_obj.get("id") or "").strip()
            return True, auth_id
        log.warning(
            f"Supabase Auth falhou ao verificar OTP (type={tipo_verify}, status={status}): {_extrair_erro_supabase(dados)}"
        )
        if status == 0 or status == 429 or status >= 500:
            break
    return False, ""


def _supabase_atualizar_usuario_auth(
    auth_id: str,
    email: str | None = None,
    telefone: str | None = None,
    password: str | None = None,
) -> bool:
    """Mantém e-mail/telefone/senha sincronizados em auth.users do Supabase quando alterados na conta."""
    if not auth_id or not config.SUPABASE_URL or not config.SUPABASE_SERVICE_ROLE_KEY:
        return False
    payload = {}
    if email:
        payload["email"] = email
        payload["email_confirm"] = True
    if telefone is not None:
        payload["phone"] = telefone
        if telefone:
            payload["phone_confirm"] = True
    if password is not None:
        payload["password"] = password
    if not payload:
        return False
    status, dados = _supabase_http_request(
        "PUT",
        f"/auth/v1/admin/users/{urllib.parse.quote(auth_id, safe='')}",
        payload,
        usar_service_role=True,
    )
    if 200 <= status < 300:
        return True
    log.warning(
        f"Supabase Auth falhou ao atualizar usuário auth.users (status={status}): {_extrair_erro_supabase(dados)}"
    )
    return False


def _supabase_sincronizar_senha_auth(
    user_id: int,
    auth_id: str,
    email: str,
    nova_senha: str,
) -> bool:
    """
    Sincroniza (best-effort) a nova senha em auth.users do Supabase quando disponível.
    Nunca interrompe a persistência local em public.usuarios e nunca registra a senha em log.
    """
    if not config.SUPABASE_URL or not config.SUPABASE_SERVICE_ROLE_KEY:
        return False
    try:
        if auth_id:
            return _supabase_atualizar_usuario_auth(auth_id, password=nova_senha)
        if not email:
            return False
        status, dados = _supabase_http_request(
            "POST",
            "/auth/v1/admin/users",
            {"email": email, "password": nova_senha, "email_confirm": True},
            usar_service_role=True,
        )
        if 200 <= status < 300 and isinstance(dados, dict):
            novo_auth_id = (dados.get("id") or "").strip()
            if novo_auth_id:
                database.salvar_supabase_auth_id(int(user_id), novo_auth_id)
            return True
        log.warning(
            f"Supabase Auth não sincronizou senha para user_id={user_id} (status={status}): {_extrair_erro_supabase(dados)}"
        )
    except Exception as e:
        log.warning(f"Erro ao sincronizar senha com Supabase Auth (user_id={user_id}): {type(e).__name__}")
    return False


def _mascarar_email(email: str) -> str:
    """Mascara um endereço de e-mail para exibição segura na tela de verificação OTP (ex.: fe***@fasassist.com.br)."""
    email = (email or "").strip()
    if "@" not in email:
        return "seu e-mail cadastrado"
    usuario, _, dominio = email.partition("@")
    if len(usuario) <= 2:
        prefixo = usuario[:1] + "***"
    else:
        prefixo = usuario[:2] + "***"
    return f"{prefixo}@{dominio}"


def _disparar_otp_para_desafio(
    usuario_id: int,
    tipo: str,
    email_destino: str,
    ip_cliente: str,
) -> dict | None:
    """
    Orquestra o disparo do OTP (estratégia OTP_PROVIDER: auto | supabase | smtp;
    fallback console apenas em FLASK_DEBUG=1 sem nenhum provedor configurado)
    e registra o desafio na tabela verificacoes_conta_otp.
    """
    provedor = _otp_provider_efetivo()

    if provedor in ("auto", "supabase") and _supabase_auth_configurado():
        if _supabase_enviar_otp_email(email_destino):
            desafio = database.criar_desafio_otp(
                usuario_id=usuario_id,
                tipo=tipo,
                email_destino=email_destino,
                ip_solicitante=ip_cliente,
                minutos_validade=config.OTP_EXPIRA_MINUTOS,
                max_tentativas=config.OTP_MAX_TENTATIVAS,
                otp_dev_codigo=None,
            )
            desafio["canal"] = "supabase"
            return desafio
        if provedor == "supabase":
            return None
        if _smtp_configurado():
            log.warning(
                f"Envio OTP ({tipo}) via Supabase Auth falhou; acionando fallback automático via SMTP."
            )

    if provedor in ("auto", "smtp") and _smtp_configurado():
        codigo_smtp = f"{secrets.randbelow(1_000_000):06d}"
        if _enviar_email_otp_smtp(email_destino, codigo_smtp, tipo, config.OTP_EXPIRA_MINUTOS):
            desafio = database.criar_desafio_otp(
                usuario_id=usuario_id,
                tipo=tipo,
                email_destino=email_destino,
                ip_solicitante=ip_cliente,
                minutos_validade=config.OTP_EXPIRA_MINUTOS,
                max_tentativas=config.OTP_MAX_TENTATIVAS,
                otp_dev_codigo=codigo_smtp,
            )
            desafio["canal"] = "smtp"
            return desafio
        log.error(
            f"Falha ao enviar código OTP ({tipo}) via SMTP para '{_mascarar_email(email_destino)}'."
        )
        return None

    if config.FLASK_DEBUG and not _supabase_auth_configurado() and not _smtp_configurado():
        codigo_dev = f"{secrets.randbelow(1_000_000):06d}"
        desafio = database.criar_desafio_otp(
            usuario_id=usuario_id,
            tipo=tipo,
            email_destino=email_destino,
            ip_solicitante=ip_cliente,
            minutos_validade=config.OTP_EXPIRA_MINUTOS,
            max_tentativas=config.OTP_MAX_TENTATIVAS,
            otp_dev_codigo=codigo_dev,
        )
        desafio["canal"] = "dev_console"
        log.warning(
            "========================================================================\n"
            f"[MODO DEV / SUPABASE E SMTP NÃO CONFIGURADOS] Código OTP ({tipo}) para '{email_destino}': {codigo_dev}\n"
            "  Configure SUPABASE_URL + chaves Supabase e/ou SMTP_HOST no .env.\n"
            "========================================================================"
        )
        return desafio

    log.error(
        f"Nenhum provedor operacional para envio de OTP ({tipo}): "
        f"OTP_PROVIDER={provedor}, supabase_configurado={_supabase_auth_configurado()}, smtp_configurado={_smtp_configurado()}."
    )
    return None


def _validar_otp_desafio(
    challenge_id: str,
    tipo: str,
    codigo: str,
) -> tuple[bool, dict | None, str, str]:
    """
    Valida o código OTP de 6 dígitos contra o desafio ativo (HMAC-SHA256 local para SMTP/dev ou Supabase Auth).
    Retorna (valido, desafio_dict, auth_user_id, mensagem_erro).
    """
    codigo_limpo = re.sub(r"\s+", "", (codigo or ""))
    if not _OTP_CODE_RE.match(codigo_limpo):
        return False, None, "", "Informe o código numérico completo de 6 dígitos."

    desafio = database.obter_desafio_otp_ativo(challenge_id, tipo)
    if not desafio:
        return False, None, "", "Código inválido ou expirado. Solicite um novo código."

    if desafio["tentativas"] >= desafio["max_tentativas"]:
        return False, desafio, "", "Limite de tentativas excedido para este código. Solicite um novo código."

    valido = False
    auth_id = ""
    if desafio.get("otp_dev_hash"):
        valido = database.verificar_hash_otp_dev(challenge_id, codigo_limpo, desafio["otp_dev_hash"])
    else:
        valido, auth_id = _supabase_verificar_otp_email(desafio["email_destino"], codigo_limpo)

    if not valido:
        res_falha = database.registrar_falha_otp(challenge_id)
        if res_falha.get("bloqueado"):
            _registrar_evento_seguranca("otp_locked", f"tipo={tipo} user=\"{desafio['username'][:60]}\"")
            return False, desafio, "", "Limite de tentativas excedido. Este código foi invalidado; solicite um novo código."
        rest = res_falha.get("restantes", 0)
        _registrar_evento_seguranca("otp_verify_failed", f"tipo={tipo} user=\"{desafio['username'][:60]}\" rest={rest}")
        return False, desafio, "", f"Código inválido ou expirado. Tentativas restantes: {rest}."

    return True, desafio, auth_id, ""


def _limpar_sessao_otp_reset() -> None:
    for k in ("_otp_reset_challenge_id", "_otp_reset_ident", "_otp_reset_email_mask", "_otp_reset_resend_at", "_otp_reset_token"):
        session.pop(k, None)


def _limpar_sessao_confirmacao_cadastro() -> None:
    for k in (
        "_pending_confirm_challenge_id",
        "_pending_confirm_user_id",
        "_pending_confirm_email_mask",
        "_pending_confirm_resend_at",
        "_pending_confirm_next",
    ):
        session.pop(k, None)


# ── Rotas de Autenticação ────────────────────────────────────────────────────

@app.route("/login", methods=["GET", "POST"])
def login():
    """Exibe e processa o formulário de login (com reCAPTCHA v2, rate limit persistente, lockout e confirmação de primeiro acesso)."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    erro = None
    sucesso = None
    username_prev = ""
    if request.method == "GET":
        # Pré-aquece o pool no worker atual do Gunicorn enquanto o usuário digita a senha
        database.preaquecer_pool_async()
        if request.args.get("reset") == "1":
            sucesso = "Sua senha foi redefinida com sucesso! Faça login com a nova senha."
        elif request.args.get("confirmado") == "1":
            sucesso = "Seu e-mail foi confirmado com sucesso! Faça login para continuar."
        return render_template("login.html", erro=erro, sucesso=sucesso, username_prev=username_prev)

    try:
        ip_cliente = _obter_ip_cliente()
        username = (request.form.get("username") or "").strip()
        username_prev = username
        username_key = username.lower()
        senha = request.form.get("senha") or ""

        # 1. Verifica bloqueio progressivo (lockout) por IP e por usuário
        lock_ip = _verificar_lockout(f"login_ip:{ip_cliente}")
        lock_user = _verificar_lockout(f"login_user:{username_key}") if username_key else 0
        lock_max = max(lock_ip, lock_user)
        if lock_max > 0:
            erro = f"Conta temporariamente bloqueada por excesso de tentativas. Aguarde {_formatar_tempo_espera(lock_max)}."
            _registrar_evento_seguranca("login_lockout_blocked", f"user=\"{username[:60]}\" retry_after={lock_max}")
            _alertar_login_suspeito_async(ip_cliente, username, "Bloqueio progressivo por excesso de falhas no login")
            resp = make_response(render_template("login.html", erro=erro, username_prev=username_prev), 429)
            return _aplicar_headers_rate_limit(
                resp,
                {"limite": config.RL_LOGIN_USER_MAX, "restante": 0, "retry_after": lock_max},
            )

        # 2. Rate limit por janela fixa/deslizante (Redis -> PostgreSQL -> Memória)
        chave_rl_ip = f"login_ip:{ip_cliente}"
        chave_rl_user = f"login_user:{username_key}" if username_key else chave_rl_ip

        rl_ip = _avaliar_rate_limit(chave_rl_ip, max_tentativas=config.RL_LOGIN_IP_MAX, janela_segundos=60, persistente=True)
        rl_user = (
            _avaliar_rate_limit(chave_rl_user, max_tentativas=config.RL_LOGIN_USER_MAX, janela_segundos=60, persistente=True)
            if username_key
            else {"permitido": True}
        )
        if not rl_ip["permitido"] or not rl_user["permitido"]:
            rl_bloqueador = rl_user if not rl_user["permitido"] else rl_ip
            espera_txt = _formatar_tempo_espera(rl_bloqueador.get("retry_after", 60))
            erro = f"Muitas tentativas de login. Aguarde {espera_txt} e tente novamente."
            log.warning(f"Rate limit atingido no login para IP={ip_cliente}, user='{username}'")
            _registrar_evento_seguranca("login_rate_limited", f"user=\"{username[:60]}\"")
            _alertar_login_suspeito_async(ip_cliente, username, "Bloqueio por excesso de tentativas de login (rate limit)")
            resp = make_response(render_template("login.html", erro=erro, username_prev=username_prev), 429)
            return _aplicar_headers_rate_limit(resp, rl_bloqueador)

        # 3. Google reCAPTCHA v2 Checkbox (quando habilitado)
        recaptcha_token = request.form.get("g-recaptcha-response") or ""
        rec_ok, rec_erro = _validar_recaptcha_v2(recaptcha_token, ip_cliente)
        if not rec_ok:
            return render_template("login.html", erro=rec_erro, username_prev=username_prev), 400

        # 4. Autenticação com mitigação de Timing Attack
        usuario_data = database.buscar_usuario_por_username(username)
        if usuario_data:
            senha_valida = database.verificar_senha(senha, usuario_data["senha_hash"])
        else:
            database.verificar_senha_dummy(senha)
            senha_valida = False

        if usuario_data and senha_valida:
            _limpar_lockout_conta(
                usuario_data.get("username", ""),
                usuario_data.get("email", ""),
                username,
            )
            next_page = request.args.get("next") or request.form.get("next")

            # Primeiro acesso de usuário novo: exige confirmação do e-mail via OTP de 6 dígitos
            if not usuario_data.get("email_confirmado", True) and usuario_data.get("email"):
                desafio = _disparar_otp_para_desafio(
                    usuario_id=int(usuario_data["id"]),
                    tipo="confirmar_cadastro",
                    email_destino=usuario_data["email"],
                    ip_cliente=ip_cliente,
                )
                if not desafio:
                    erro = "Não foi possível enviar o código de confirmação para seu e-mail. Contate o administrador."
                    return render_template("login.html", erro=erro, username_prev=username_prev), 503

                _limpar_sessao_confirmacao_cadastro()
                session["_pending_confirm_challenge_id"] = desafio["challenge_id"]
                session["_pending_confirm_user_id"] = int(usuario_data["id"])
                session["_pending_confirm_email_mask"] = _mascarar_email(usuario_data["email"])
                session["_pending_confirm_resend_at"] = int(time.time()) + config.OTP_RESEND_COOLDOWN_SEGUNDOS
                if _url_redirecionamento_segura(next_page):
                    session["_pending_confirm_next"] = next_page
                _registrar_evento_seguranca(
                    "login_pending_email_confirmation",
                    f"user=\"{username[:60]}\"",
                    nivel="info",
                )
                return redirect(url_for("confirmar_cadastro"))

            usuario_obj = Usuario(usuario_data)
            session.clear()
            login_user(usuario_obj, remember=False)
            session["_csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            database.atualizar_ultimo_acesso_async(usuario_data["id"])
            log.info(f"Login bem-sucedido: {username}")
            _registrar_evento_seguranca("login_success", f"user=\"{username[:60]}\"", nivel="info")
            if _url_redirecionamento_segura(next_page):
                return redirect(next_page)
            return redirect(url_for("index"))
        else:
            if username_key:
                res_lock_u = _registrar_falha_lockout(f"login_user:{username_key}")
                if res_lock_u.get("bloqueio_segundos", 0) >= 900:
                    _alertar_login_suspeito_async(ip_cliente, username, "Múltiplas falhas consecutivas de senha (lockout progressivo)")
            _registrar_falha_lockout(f"login_ip:{ip_cliente}")
            erro = "Usuário ou senha incorretos."
            log.warning(f"Tentativa de login falhou para: '{username}'")
            _registrar_evento_seguranca("login_failed", f"user=\"{username[:60]}\"")
    except Exception as e:
        log.error(f"Erro interno no processamento do login: {e}")
        erro = "Falha temporária de conexão. Tente novamente em instantes."

    return render_template("login.html", erro=erro, username_prev=username_prev)


@app.route("/confirmar-cadastro", methods=["GET", "POST"])
def confirmar_cadastro():
    """Confirma o e-mail de um novo usuário via código OTP de 6 dígitos no primeiro acesso."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    challenge_id = session.get("_pending_confirm_challenge_id") or ""
    email_mask = session.get("_pending_confirm_email_mask") or "seu e-mail cadastrado"
    if not challenge_id:
        return redirect(url_for("login"))

    cooldown_restante = max(0, int(session.get("_pending_confirm_resend_at", 0)) - int(time.time()))

    if request.method == "GET":
        sucesso_reenvio = (
            "Enviamos um novo código de 6 dígitos para o seu e-mail."
            if request.args.get("reenviado") == "1"
            else None
        )
        return render_template(
            "redefinir_senha.html",
            modo="confirmar_cadastro",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro=None,
            sucesso=sucesso_reenvio,
        )

    ip_cliente = _obter_ip_cliente()
    rl_ip = _avaliar_rate_limit(f"confirm_verify_ip:{ip_cliente}", max_tentativas=10, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"]:
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="confirmar_cadastro",
                email_mascarado=email_mask,
                cooldown_restante=cooldown_restante,
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Muitas tentativas de verificação. Aguarde {_formatar_tempo_espera(rl_ip['retry_after'])}.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_ip)

    codigo = request.form.get("codigo_otp") or ""
    valido, desafio, auth_id, msg_erro = _validar_otp_desafio(challenge_id, "confirmar_cadastro", codigo)
    if not valido or not desafio:
        return render_template(
            "redefinir_senha.html",
            modo="confirmar_cadastro",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro=msg_erro,
            sucesso=None,
        ), 400

    try:
        database.marcar_desafio_otp_verificado(challenge_id, emitir_reset_token=False)
        usuario_confirmado = database.confirmar_email_usuario(int(desafio["usuario_id"]))
        if auth_id:
            database.salvar_supabase_auth_id(int(desafio["usuario_id"]), auth_id)
        next_page = session.get("_pending_confirm_next")
        session.clear()
        login_user(Usuario(usuario_confirmado), remember=False)
        session["_csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        database.atualizar_ultimo_acesso_async(usuario_confirmado["id"])
        _registrar_evento_seguranca(
            "signup_email_confirmed",
            f"user=\"{usuario_confirmado['username'][:60]}\"",
            nivel="info",
        )
        if _url_redirecionamento_segura(next_page):
            return redirect(next_page)
        return redirect(url_for("index"))
    except Exception as e:
        log.error(f"Erro ao confirmar cadastro via OTP: {e}")
        return render_template(
            "redefinir_senha.html",
            modo="confirmar_cadastro",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro="Não foi possível concluir a confirmação. Tente novamente.",
            sucesso=None,
        ), 500


@app.route("/confirmar-cadastro/reenviar", methods=["POST"])
def confirmar_cadastro_reenviar():
    """Reenvia o código OTP de confirmação de primeiro acesso respeitando cooldown e rate limit."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    user_id = session.get("_pending_confirm_user_id")
    if not user_id:
        return redirect(url_for("login"))

    ip_cliente = _obter_ip_cliente()
    email_mask = session.get("_pending_confirm_email_mask") or "seu e-mail cadastrado"
    agora = int(time.time())
    resend_at = int(session.get("_pending_confirm_resend_at", 0))
    if resend_at > agora:
        restante = resend_at - agora
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="confirmar_cadastro",
                email_mascarado=email_mask,
                cooldown_restante=restante,
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Aguarde {_formatar_tempo_espera(restante)} para solicitar um novo código.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, {"limite": 1, "restante": 0, "retry_after": restante})

    rl_ip = _avaliar_rate_limit(f"confirm_resend_ip:{ip_cliente}", max_tentativas=config.RL_OTP_IP_MAX, janela_segundos=900, persistente=True)
    rl_u = _avaliar_rate_limit(f"confirm_resend_u:{user_id}", max_tentativas=config.RL_OTP_USER_MAX, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"] or not rl_u["permitido"]:
        rl_bloq = rl_u if not rl_u["permitido"] else rl_ip
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="confirmar_cadastro",
                email_mascarado=email_mask,
                cooldown_restante=rl_bloq.get("retry_after", 60),
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Muitos reenvios recentes. Aguarde {_formatar_tempo_espera(rl_bloq['retry_after'])}.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_bloq)

    usuario = database.buscar_usuario_por_username_por_id(int(user_id))
    if not usuario or not usuario.get("email"):
        _limpar_sessao_confirmacao_cadastro()
        return redirect(url_for("login"))

    desafio = _disparar_otp_para_desafio(
        usuario_id=int(usuario["id"]),
        tipo="confirmar_cadastro",
        email_destino=usuario["email"],
        ip_cliente=ip_cliente,
    )
    if not desafio:
        return render_template(
            "redefinir_senha.html",
            modo="confirmar_cadastro",
            email_mascarado=email_mask,
            cooldown_restante=0,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro="Falha ao reenviar o código OTP. Tente novamente em instantes.",
            sucesso=None,
        ), 503

    session["_pending_confirm_challenge_id"] = desafio["challenge_id"]
    session["_pending_confirm_resend_at"] = int(time.time()) + config.OTP_RESEND_COOLDOWN_SEGUNDOS
    return redirect(url_for("confirmar_cadastro", reenviado="1"))


@app.route("/esqueci-senha", methods=["GET", "POST"])
def esqueci_senha():
    """Etapa 1 da recuperação de senha: solicita código OTP de 6 dígitos (com reCAPTCHA v2 e anti-enumeração)."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "GET":
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro=None,
            sucesso=None,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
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
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
        ), 400

    rl_ip = _avaliar_rate_limit(f"forgot_ip:{ip_cliente}", max_tentativas=config.RL_OTP_IP_MAX, janela_segundos=900, persistente=True)
    rl_id = _avaliar_rate_limit(f"forgot_id:{ident_key}", max_tentativas=config.RL_OTP_USER_MAX, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"] or not rl_id["permitido"]:
        rl_bloq = rl_id if not rl_id["permitido"] else rl_ip
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="solicitar",
                erro=f"Muitas solicitações recentes. Aguarde {_formatar_tempo_espera(rl_bloq['retry_after'])} antes de tentar novamente.",
                sucesso=None,
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_bloq)

    recaptcha_token = request.form.get("g-recaptcha-response") or ""
    rec_ok, rec_erro = _validar_recaptcha_v2(recaptcha_token, ip_cliente)
    if not rec_ok:
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro=rec_erro,
            sucesso=None,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
        ), 400

    if not _otp_envio_disponivel():
        provedor = _otp_provider_efetivo()
        log.error(
            f"Recuperação de senha indisponível: nenhum provedor OTP operacional "
            f"(OTP_PROVIDER={provedor}, supabase={_supabase_auth_configurado()}, smtp={_smtp_configurado()})."
        )
        _registrar_evento_seguranca("otp_provider_unconfigured", f"provider={provedor}", nivel="error")
        return render_template(
            "redefinir_senha.html",
            modo="solicitar",
            erro="Serviço de envio de código de verificação temporariamente indisponível. Contate o administrador.",
            sucesso=None,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
        ), 503

    _limpar_sessao_otp_reset()
    challenge_id_sessao = f"simulado:{secrets.token_urlsafe(16)}"
    email_mascarado = _mascarar_email(identificador) if "@" in identificador else "seu e-mail cadastrado"

    try:
        usuario = database.buscar_usuario_ativo_por_identificador(identificador)
        if usuario and usuario.get("email"):
            desafio = _disparar_otp_para_desafio(
                usuario_id=int(usuario["id"]),
                tipo="reset_senha",
                email_destino=usuario["email"],
                ip_cliente=ip_cliente,
            )
            if desafio:
                challenge_id_sessao = desafio["challenge_id"]
                email_mascarado = _mascarar_email(usuario["email"])
                _registrar_evento_seguranca(
                    "otp_reset_sent",
                    f"user=\"{usuario['username'][:60]}\" canal={desafio.get('canal', 'desconhecido')}",
                    nivel="info",
                )
            else:
                log.error(f"Falha ao entregar código OTP de recuperação para o usuário '{usuario['username']}'.")
                _registrar_evento_seguranca(
                    "otp_reset_delivery_failed",
                    f"user=\"{usuario['username'][:60]}\"",
                    nivel="error",
                )
        elif usuario:
            log.warning(
                f"Solicitação de recuperação de senha para '{usuario['username']}' ignorada: usuário sem e-mail cadastrado."
            )
            _registrar_evento_seguranca(
                "otp_reset_missing_email",
                f"user=\"{usuario['username'][:60]}\"",
                nivel="warning",
            )
            database.verificar_senha_dummy(identificador)
        else:
            # Mitiga enumeração de conta por tempo de resposta
            database.verificar_senha_dummy(identificador)
    except Exception as e:
        log.error(f"Erro ao processar solicitação de código OTP: {e}")

    session["_otp_reset_challenge_id"] = challenge_id_sessao
    session["_otp_reset_ident"] = identificador
    session["_otp_reset_email_mask"] = email_mascarado
    session["_otp_reset_resend_at"] = int(time.time()) + config.OTP_RESEND_COOLDOWN_SEGUNDOS
    return redirect(url_for("esqueci_senha_verificar"))


@app.route("/esqueci-senha/verificar", methods=["GET", "POST"])
def esqueci_senha_verificar():
    """Etapa 2 da recuperação de senha: valida o código OTP de 6 dígitos enviado pelo Supabase."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    challenge_id = session.get("_otp_reset_challenge_id") or ""
    email_mask = session.get("_otp_reset_email_mask") or "seu e-mail cadastrado"
    if not challenge_id:
        return redirect(url_for("esqueci_senha"))

    cooldown_restante = max(0, int(session.get("_otp_reset_resend_at", 0)) - int(time.time()))

    if request.method == "GET":
        sucesso_msg = (
            "Se houver uma conta ativa associada aos dados informados, enviamos um novo código de 6 dígitos."
            if request.args.get("reenviado") == "1"
            else f"Se houver uma conta ativa associada aos dados informados, enviamos um código de 6 dígitos válido por {config.OTP_EXPIRA_MINUTOS} minutos."
        )
        return render_template(
            "redefinir_senha.html",
            modo="verificar",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro=None,
            sucesso=sucesso_msg,
        )

    ip_cliente = _obter_ip_cliente()
    rl_ip = _avaliar_rate_limit(f"otp_verify_ip:{ip_cliente}", max_tentativas=10, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"]:
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="verificar",
                email_mascarado=email_mask,
                cooldown_restante=cooldown_restante,
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Muitas tentativas de verificação. Aguarde {_formatar_tempo_espera(rl_ip['retry_after'])}.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_ip)

    codigo = request.form.get("codigo_otp") or ""
    if challenge_id.startswith("simulado:"):
        database.verificar_senha_dummy(codigo)
        return render_template(
            "redefinir_senha.html",
            modo="verificar",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro="Código inválido ou expirado. Solicite um novo código.",
            sucesso=None,
        ), 400

    valido, desafio, auth_id, msg_erro = _validar_otp_desafio(challenge_id, "reset_senha", codigo)
    if not valido or not desafio:
        return render_template(
            "redefinir_senha.html",
            modo="verificar",
            email_mascarado=email_mask,
            cooldown_restante=cooldown_restante,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro=msg_erro,
            sucesso=None,
        ), 400

    try:
        reset_token = database.marcar_desafio_otp_verificado(
            challenge_id,
            emitir_reset_token=True,
            minutos_reset=config.OTP_RESET_SESSION_EXPIRA_MINUTOS,
        )
        if auth_id:
            database.salvar_supabase_auth_id(int(desafio["usuario_id"]), auth_id)
        session["_otp_reset_token"] = reset_token
        _limpar_rate_limit(f"otp_verify_ip:{ip_cliente}", persistente=True)
        _registrar_evento_seguranca("otp_reset_verified", f"user=\"{desafio['username'][:60]}\"", nivel="info")
        return redirect(url_for("esqueci_senha_nova_senha"))
    except Exception as e:
        log.error(f"Erro ao confirmar OTP de recuperação: {e}")
        return render_template(
            "redefinir_senha.html",
            modo="invalido",
            erro="Não foi possível validar o código. Solicite um novo código.",
        ), 400


@app.route("/esqueci-senha/reenviar", methods=["POST"])
def esqueci_senha_reenviar():
    """Reenvia um novo código OTP de recuperação respeitando cooldown de 60s e cota em 15 minutos."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    identificador = (session.get("_otp_reset_ident") or "").strip()
    email_mask = session.get("_otp_reset_email_mask") or "seu e-mail cadastrado"
    if not identificador:
        return redirect(url_for("esqueci_senha"))

    agora = int(time.time())
    resend_at = int(session.get("_otp_reset_resend_at", 0))
    if resend_at > agora:
        restante = resend_at - agora
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="verificar",
                email_mascarado=email_mask,
                cooldown_restante=restante,
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Aguarde {_formatar_tempo_espera(restante)} para solicitar um novo código.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, {"limite": 1, "restante": 0, "retry_after": restante})

    ip_cliente = _obter_ip_cliente()
    ident_key = identificador.lower()
    rl_ip = _avaliar_rate_limit(f"forgot_ip:{ip_cliente}", max_tentativas=config.RL_OTP_IP_MAX, janela_segundos=900, persistente=True)
    rl_id = _avaliar_rate_limit(f"forgot_id:{ident_key}", max_tentativas=config.RL_OTP_USER_MAX, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"] or not rl_id["permitido"]:
        rl_bloq = rl_id if not rl_id["permitido"] else rl_ip
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="verificar",
                email_mascarado=email_mask,
                cooldown_restante=rl_bloq.get("retry_after", 60),
                expira_minutos=config.OTP_EXPIRA_MINUTOS,
                erro=f"Muitos reenvios recentes. Aguarde {_formatar_tempo_espera(rl_bloq['retry_after'])}.",
                sucesso=None,
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_bloq)

    if not _otp_envio_disponivel():
        provedor = _otp_provider_efetivo()
        log.error(
            f"Reenvio de OTP indisponível: nenhum provedor OTP operacional "
            f"(OTP_PROVIDER={provedor}, supabase={_supabase_auth_configurado()}, smtp={_smtp_configurado()})."
        )
        _registrar_evento_seguranca("otp_provider_unconfigured", f"provider={provedor}", nivel="error")
        return render_template(
            "redefinir_senha.html",
            modo="verificar",
            email_mascarado=email_mask,
            cooldown_restante=0,
            expira_minutos=config.OTP_EXPIRA_MINUTOS,
            erro="Serviço de envio de código de verificação temporariamente indisponível. Contate o administrador.",
            sucesso=None,
        ), 503

    try:
        usuario = database.buscar_usuario_ativo_por_identificador(identificador)
        if usuario and usuario.get("email"):
            desafio = _disparar_otp_para_desafio(
                usuario_id=int(usuario["id"]),
                tipo="reset_senha",
                email_destino=usuario["email"],
                ip_cliente=ip_cliente,
            )
            if desafio:
                session["_otp_reset_challenge_id"] = desafio["challenge_id"]
                session["_otp_reset_email_mask"] = _mascarar_email(usuario["email"])
                _registrar_evento_seguranca(
                    "otp_reset_resent",
                    f"user=\"{usuario['username'][:60]}\" canal={desafio.get('canal', 'desconhecido')}",
                    nivel="info",
                )
            else:
                log.error(f"Falha ao reenviar código OTP de recuperação para o usuário '{usuario['username']}'.")
                _registrar_evento_seguranca(
                    "otp_reset_resend_delivery_failed",
                    f"user=\"{usuario['username'][:60]}\"",
                    nivel="error",
                )
        elif usuario:
            log.warning(
                f"Reenvio de recuperação de senha para '{usuario['username']}' ignorado: usuário sem e-mail cadastrado."
            )
            _registrar_evento_seguranca(
                "otp_reset_missing_email",
                f"user=\"{usuario['username'][:60]}\"",
                nivel="warning",
            )
            database.verificar_senha_dummy(identificador)
        else:
            database.verificar_senha_dummy(identificador)
    except Exception as e:
        log.error(f"Erro ao reenviar OTP de recuperação: {e}")

    session["_otp_reset_resend_at"] = int(time.time()) + config.OTP_RESEND_COOLDOWN_SEGUNDOS
    return redirect(url_for("esqueci_senha_verificar", reenviado="1"))


@app.route("/esqueci-senha/nova-senha", methods=["GET", "POST"])
def esqueci_senha_nova_senha():
    """Etapa 3 da recuperação de senha: define nova senha após confirmação do OTP."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    reset_token = session.get("_otp_reset_token") or ""
    if not reset_token:
        return redirect(url_for("esqueci_senha"))

    ip_cliente = _obter_ip_cliente()
    if request.method == "GET":
        dados_reset = database.validar_reset_token_otp(reset_token)
        if not dados_reset:
            _limpar_sessao_otp_reset()
            return render_template(
                "redefinir_senha.html",
                modo="invalido",
                erro="Sua sessão de redefinição expirou. Solicite um novo código de 6 dígitos.",
            ), 400
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            usuario=dados_reset,
            erro=None,
            sucesso=None,
        )

    rl_ip = _avaliar_rate_limit(f"reset_save_ip:{ip_cliente}", max_tentativas=8, janela_segundos=900, persistente=True)
    if not rl_ip["permitido"]:
        resp = make_response(
            render_template(
                "redefinir_senha.html",
                modo="invalido",
                erro=f"Muitas tentativas. Aguarde {_formatar_tempo_espera(rl_ip['retry_after'])} e tente novamente.",
            ),
            429,
        )
        return _aplicar_headers_rate_limit(resp, rl_ip)

    dados_reset = database.validar_reset_token_otp(reset_token)
    if not dados_reset:
        _limpar_sessao_otp_reset()
        return render_template(
            "redefinir_senha.html",
            modo="invalido",
            erro="Sua sessão de redefinição expirou ou já foi utilizada. Solicite um novo código.",
        ), 400

    nova_senha = request.form.get("nova_senha") or ""
    confirmar = request.form.get("confirmar_senha") or ""
    if not nova_senha:
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            usuario=dados_reset,
            erro="Preencha o campo de nova senha.",
        ), 400
    if nova_senha != confirmar:
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            usuario=dados_reset,
            erro="A nova senha e a confirmação não conferem.",
        ), 400

    # Validar complexidade da nova senha
    validacao = password_validation.validar_senha_complexidade(nova_senha)
    if not validacao["valida"]:
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            usuario=dados_reset,
            erro=validacao["erros"][0] if validacao["erros"] else "Senha fraca ou inválida.",
        ), 400

    try:
        resultado = database.consumir_reset_token_otp_e_redefinir_senha(reset_token, nova_senha)
        _limpar_sessao_otp_reset()
        _limpar_lockout_conta(resultado["username"], resultado.get("email", ""))
        _supabase_sincronizar_senha_auth(
            int(resultado["usuario_id"]),
            resultado.get("supabase_auth_id", ""),
            resultado.get("email", ""),
            nova_senha,
        )
        _registrar_evento_seguranca("password_reset_otp_success", f"user=\"{resultado['username'][:60]}\"", nivel="info")
        _enviar_notificacao_senha_alterada_async(resultado.get("email", ""), resultado.get("nome_completo", ""))
        log.info(f"Senha redefinida via OTP para o usuário: {resultado['username']}")
        return redirect(url_for("login", reset="1"))
    except ValueError as ve:
        _limpar_sessao_otp_reset()
        return render_template("redefinir_senha.html", modo="invalido", erro=str(ve)), 400
    except Exception as e:
        log.error(f"Erro interno ao salvar nova senha via OTP: {e}")
        return render_template(
            "redefinir_senha.html",
            modo="redefinir",
            usuario=dados_reset,
            erro="Erro interno ao salvar a nova senha. Tente novamente.",
        ), 500


@app.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def redefinir_senha_token(token: str):
    """Rota legada de Magic Link: redireciona para o novo fluxo de recuperação via OTP."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    return redirect(url_for("esqueci_senha"))


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    """Encerra a sessão do usuário (POST protegido por CSRF)."""
    usuario_saindo = current_user.username
    usuario_id = int(current_user.id)
    log.info(f"Logout: {usuario_saindo}")
    _registrar_evento_seguranca("logout", f"user=\"{usuario_saindo[:60]}\"", nivel="info")
    logout_user()
    session.clear()
    try:
        database.revogar_sessoes_usuario(usuario_id)
    except Exception as e:
        log.error(f"Falha ao revogar todas as sessões no logout (user_id={usuario_id}): {e}")
        return jsonify({"erro": "Sessão local encerrada, mas não foi possível revogar as outras sessões. Tente novamente."}), 503
    return redirect(url_for("login"))


def _obter_objeto_json() -> dict:
    """Exige um objeto JSON na raiz do payload das APIs mutáveis."""
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        abort(400)
    return dados


def _validar_campos_json(dados: dict, esquema: dict[str, type | tuple[type, ...] | str]) -> None:
    """Rejeita campos desconhecidos e tipos JSON que não correspondem ao contrato da rota."""
    if set(dados) - set(esquema):
        abort(400)
    for campo, esperado in esquema.items():
        if campo not in dados:
            continue
        valor = dados[campo]
        if esperado == "numero":
            try:
                valido = type(valor) in (int, float) and math.isfinite(float(valor))
            except (OverflowError, ValueError):
                valido = False
        elif esperado == "identificador":
            valido = (type(valor) is int and valor >= 0) or (
                isinstance(valor, str) and (not valor or valor.strip().isdigit())
            )
        elif esperado is bool:
            valido = type(valor) is bool
        elif esperado is int:
            valido = type(valor) is int
        elif isinstance(esperado, tuple) and bool in esperado:
            valido = any(type(valor) is tipo for tipo in esperado)
        else:
            valido = isinstance(valor, esperado)
        if not valido:
            abort(400)


@app.route("/api/validar-senha", methods=["POST"])
def api_validar_senha():
    """
    Endpoint público de validação de senha via JSON, protegido por CSRF.

    Retorna JSON:
      {
        "valida": bool,
        "forca": 0-100,
        "erros": ["Descrição do erro 1", ...],
        "sugestoes": ["Sugestão 1", ...]
      }
    """
    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"senha": str})
    senha = (dados.get("senha") or "").strip()

    # Rate limit: máximo 30 validações por IP a cada 60 segundos
    ip_cliente = _obter_ip_cliente()
    chave_rl = f"validar_senha_ip:{ip_cliente}"
    rl = _avaliar_rate_limit(chave_rl, max_tentativas=30, janela_segundos=60, persistente=False)
    if not rl["permitido"]:
        return jsonify({"erro": "Muitas validações. Aguarde antes de tentar novamente."}), 429

    if not senha:
        return jsonify({
            "valida": False,
            "forca": 0,
            "erros": ["Preencha o campo de senha."],
            "sugestoes": [],
        }), 200

    validacao = password_validation.validar_senha_complexidade(senha)
    return jsonify(validacao), 200


@app.route("/api/trocar-senha", methods=["POST"])
@login_required
def api_trocar_senha():
    """Troca a senha do usuário autenticado (com rate limit persistente e notificação por e-mail)."""
    chave_rl = f"trocar_senha:{current_user.id}"
    rl = _avaliar_rate_limit(chave_rl, max_tentativas=5, janela_segundos=60, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas tentativas. Aguarde {_formatar_tempo_espera(rl['retry_after'])} antes de tentar novamente."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    data = _obter_objeto_json()
    _validar_campos_json(data, {"senha_atual": str, "nova_senha": str, "confirmar": str})
    senha_atual = data.get("senha_atual") or ""
    nova_senha = data.get("nova_senha") or ""
    confirmar = data.get("confirmar") or ""

    if not senha_atual or not nova_senha:
        return jsonify({"erro": "Preencha todos os campos."}), 400
    if nova_senha != confirmar:
        return jsonify({"erro": "A nova senha e a confirmação não conferem."}), 400

    usuario_data = database.buscar_usuario_por_username(current_user.username)
    if not usuario_data or not database.verificar_senha(senha_atual, usuario_data["senha_hash"]):
        _registrar_evento_seguranca("password_change_failed", f"user=\"{current_user.username[:60]}\"")
        return jsonify({"erro": "Senha atual incorreta."}), 403

    # Validar complexidade da nova senha antes de processar
    validacao = password_validation.validar_senha_complexidade(nova_senha)
    if not validacao["valida"]:
        return jsonify({
            "erro": validacao["erros"][0] if validacao["erros"] else "Senha fraca ou inválida.",
            "sugestoes": validacao["sugestoes"],
            "forca": validacao["forca"],
        }), 400

    try:
        database.trocar_senha(int(current_user.id), nova_senha)
        usuario_atualizado = database.buscar_usuario_por_username_por_id(int(current_user.id))
        if usuario_atualizado:
            login_user(Usuario(usuario_atualizado), remember=False)
            session.permanent = True
        _limpar_rate_limit(chave_rl, persistente=True)
        _limpar_lockout_conta(current_user.username, usuario_data.get("email", ""))
        _supabase_sincronizar_senha_auth(
            int(current_user.id),
            usuario_data.get("supabase_auth_id", ""),
            usuario_data.get("email", ""),
            nova_senha,
        )
        log.info(f"Senha alterada: {current_user.username}")
        _registrar_evento_seguranca("password_changed", f"user=\"{current_user.username[:60]}\"", nivel="info")
        _enviar_notificacao_senha_alterada_async(usuario_data.get("email", ""), usuario_data.get("nome_completo", ""))
        return jsonify({"sucesso": True, "mensagem": "Senha alterada com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao trocar senha: {e}")
        return jsonify({"erro": "Erro interno ao alterar senha."}), 500


# ── Minha Conta (Alteração de E-mail via OTP e Telefone pelo Próprio Usuário)

@app.route("/api/minha-conta", methods=["GET"])
@login_required
def api_obter_minha_conta():
    """Retorna os dados da própria conta do usuário autenticado para o modal Minha Conta."""
    usuario = database.buscar_usuario_por_username_por_id(int(current_user.id))
    if not usuario:
        return jsonify({"erro": "Usuário não encontrado."}), 404
    return jsonify({
        "id": usuario["id"],
        "username": usuario["username"],
        "nome_completo": usuario["nome_completo"],
        "email": usuario.get("email", ""),
        "telefone": usuario.get("telefone", ""),
        "email_confirmado": bool(usuario.get("email_confirmado", True)),
        "cooldown_reenvio": max(0, int(session.get("_email_change_resend_at", 0)) - int(time.time())),
        "email_pendente": session.get("_email_change_target") or "",
    })


@app.route("/api/minha-conta/email/solicitar", methods=["POST"])
@login_required
def api_minha_conta_solicitar_troca_email():
    """Solicita troca de e-mail exigindo senha atual e enviando OTP de 6 dígitos ao novo e-mail via Supabase."""
    chave_rl = f"conta_email_req:{current_user.id}"
    rl = _avaliar_rate_limit(chave_rl, max_tentativas=3, janela_segundos=900, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas solicitações de alteração de e-mail. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    agora = int(time.time())
    resend_at = int(session.get("_email_change_resend_at", 0))
    if resend_at > agora:
        restante = resend_at - agora
        resp = jsonify({"erro": f"Aguarde {_formatar_tempo_espera(restante)} para solicitar um novo código."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, {"limite": 1, "restante": 0, "retry_after": restante})

    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"novo_email": str, "senha_atual": str})
    novo_email_raw = (dados.get("novo_email") or "").strip()
    senha_atual = dados.get("senha_atual") or ""

    if not novo_email_raw or not senha_atual:
        return jsonify({"erro": "Informe o novo e-mail e sua senha atual."}), 400

    usuario_data = database.buscar_usuario_por_username(current_user.username)
    if not usuario_data or not database.verificar_senha(senha_atual, usuario_data["senha_hash"]):
        _registrar_evento_seguranca("email_change_wrong_password", f"user=\"{current_user.username[:60]}\"")
        return jsonify({"erro": "Senha atual incorreta."}), 403

    try:
        email_norm = database.verificar_email_disponivel_para_usuario(int(current_user.id), novo_email_raw)
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400

    if email_norm == (usuario_data.get("email") or "").strip().lower():
        return jsonify({"erro": "O novo e-mail informado é igual ao seu e-mail atual."}), 400

    desafio = _disparar_otp_para_desafio(
        usuario_id=int(current_user.id),
        tipo="troca_email",
        email_destino=email_norm,
        ip_cliente=_obter_ip_cliente(),
    )
    if not desafio:
        return jsonify({"erro": "Não foi possível enviar o código de verificação para o novo e-mail. Tente novamente."}), 503

    session["_email_change_challenge_id"] = desafio["challenge_id"]
    session["_email_change_target"] = email_norm
    session["_email_change_resend_at"] = int(time.time()) + config.OTP_RESEND_COOLDOWN_SEGUNDOS
    _registrar_evento_seguranca("email_change_otp_sent", f"user=\"{current_user.username[:60]}\"", nivel="info")
    return jsonify({
        "sucesso": True,
        "mensagem": f"Código de 6 dígitos enviado para {email_norm}. Digite o código para concluir a alteração.",
        "email_destino": email_norm,
        "cooldown_segundos": config.OTP_RESEND_COOLDOWN_SEGUNDOS,
    })


@app.route("/api/minha-conta/email/confirmar", methods=["POST"])
@login_required
def api_minha_conta_confirmar_troca_email():
    """Valida o código OTP de 6 dígitos enviado ao novo e-mail e conclui a atualização na conta."""
    chave_rl = f"conta_email_ver:{current_user.id}"
    rl = _avaliar_rate_limit(chave_rl, max_tentativas=10, janela_segundos=900, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas tentativas de verificação. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    challenge_id = session.get("_email_change_challenge_id") or ""
    if not challenge_id:
        return jsonify({"erro": "Nenhuma solicitação de alteração de e-mail pendente. Solicite um novo código."}), 400

    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"codigo_otp": str})
    codigo = dados.get("codigo_otp") or ""

    valido, desafio, auth_id, msg_erro = _validar_otp_desafio(challenge_id, "troca_email", codigo)
    if not valido or not desafio or int(desafio["usuario_id"]) != int(current_user.id):
        return jsonify({"erro": msg_erro or "Código inválido ou expirado."}), 400

    try:
        database.marcar_desafio_otp_verificado(challenge_id, emitir_reset_token=False)
        res = database.atualizar_email_usuario_confirmado(int(current_user.id), desafio["email_destino"])
        auth_id_final = auth_id or res.get("supabase_auth_id") or ""
        if auth_id_final:
            database.salvar_supabase_auth_id(int(current_user.id), auth_id_final)
            _supabase_atualizar_usuario_auth(auth_id_final, email=res["email_novo"])
        for k in ("_email_change_challenge_id", "_email_change_target", "_email_change_resend_at"):
            session.pop(k, None)
        _limpar_rate_limit(chave_rl, persistente=True)
        _registrar_evento_seguranca("email_changed", f"user=\"{current_user.username[:60]}\"", nivel="info")
        return jsonify({
            "sucesso": True,
            "email": res["email_novo"],
            "mensagem": f"E-mail atualizado com sucesso para {res['email_novo']}!",
        })
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao confirmar alteração de e-mail do usuário ID={current_user.id}: {e}")
        return jsonify({"erro": "Falha interna ao atualizar o e-mail."}), 500


@app.route("/api/minha-conta/telefone", methods=["PUT"])
@login_required
def api_minha_conta_atualizar_telefone():
    """Atualiza o número de telefone do próprio usuário exigindo senha atual e envia notificação de segurança."""
    chave_rl = f"conta_tel:{current_user.id}"
    rl = _avaliar_rate_limit(chave_rl, max_tentativas=5, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas alterações recentes. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"telefone": str, "senha_atual": str})
    telefone_raw = dados.get("telefone", "")
    senha_atual = dados.get("senha_atual") or ""
    if not senha_atual:
        return jsonify({"erro": "Informe sua senha atual para confirmar a alteração do telefone."}), 400

    usuario_data = database.buscar_usuario_por_username(current_user.username)
    if not usuario_data or not database.verificar_senha(senha_atual, usuario_data["senha_hash"]):
        _registrar_evento_seguranca("phone_change_wrong_password", f"user=\"{current_user.username[:60]}\"")
        return jsonify({"erro": "Senha atual incorreta."}), 403

    try:
        res = database.atualizar_telefone_usuario(int(current_user.id), telefone_raw)
        if res.get("supabase_auth_id"):
            _supabase_atualizar_usuario_auth(res["supabase_auth_id"], telefone=res["telefone_novo"])
        _enviar_notificacao_telefone_alterado_async(
            res.get("email", ""),
            res.get("nome_completo", ""),
            res.get("telefone_anterior", ""),
            res.get("telefone_novo", ""),
        )
        _registrar_evento_seguranca("phone_changed", f"user=\"{current_user.username[:60]}\"", nivel="info")
        msg_ok = (
            f"Telefone atualizado para {res['telefone_novo']}!"
            if res["telefone_novo"]
            else "Número de telefone removido da sua conta."
        )
        return jsonify({
            "sucesso": True,
            "telefone": res["telefone_novo"],
            "mensagem": msg_ok,
        })
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao atualizar telefone do usuário ID={current_user.id}: {e}")
        return jsonify({"erro": "Falha interna ao atualizar o telefone."}), 500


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
    """Cadastra um novo usuário no sistema (com rate limit persistente; exige confirmação OTP no primeiro acesso)."""
    rl = _avaliar_rate_limit(f"admin_users_mut:{current_user.id}", max_tentativas=15, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas operações de gestão de usuários. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    dados = _obter_objeto_json()
    _validar_campos_json(dados, {
        "username": str,
        "email": str,
        "senha": str,
        "nome_completo": str,
        "tipo": str,
        "permissoes": (dict, type(None)),
    })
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
            email_confirmado=False,
        )
        log.info(f"Usuário criado por {current_user.username}: {novo['username']} ({novo['tipo']}) - {novo['email']}")
        return jsonify({
            "sucesso": True,
            "usuario": novo,
            "mensagem": f"Usuário '{novo['username']}' cadastrado com sucesso! No primeiro login será solicitada a confirmação do e-mail via código OTP.",
        }), 201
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
    dados = _obter_objeto_json()
    _validar_campos_json(dados, {
        "nome_completo": str,
        "email": (str, type(None)),
        "tipo": str,
        "ativo": bool,
        "permissoes": (dict, type(None)),
    })
    nome_completo = dados.get("nome_completo", "")
    email = dados.get("email")
    tipo = dados.get("tipo", "usuario")
    ativo = dados.get("ativo", True)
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
    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"permissoes": dict})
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
    """Redefine a senha de um usuário pelo administrador (com rate limit persistente e notificação por e-mail)."""
    rl = _avaliar_rate_limit(f"admin_users_mut:{current_user.id}", max_tentativas=15, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas alterações de senha em sequência. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    dados = _obter_objeto_json()
    _validar_campos_json(dados, {"nova_senha": str, "confirmar": str})
    nova_senha = dados.get("nova_senha", "")
    confirmar = dados.get("confirmar", "")

    if not nova_senha:
        return jsonify({"erro": "Informe a nova senha."}), 400
    if nova_senha != confirmar:
        return jsonify({"erro": "A nova senha e a confirmação não conferem."}), 400
    validacao = password_validation.validar_senha_complexidade(nova_senha)
    if not validacao["valida"]:
        return jsonify({
            "erro": validacao["erros"][0] if validacao["erros"] else "Senha fraca ou inválida.",
            "sugestoes": validacao["sugestoes"],
            "forca": validacao["forca"],
        }), 400

    try:
        resultado = database.redefinir_senha_usuario_por_id(user_id, nova_senha)
        _limpar_lockout_conta(resultado["username"], resultado.get("email", ""))
        if int(user_id) == int(current_user.id):
            usuario_atualizado = database.buscar_usuario_por_username_por_id(int(current_user.id))
            if usuario_atualizado:
                login_user(Usuario(usuario_atualizado), remember=False)
                session.permanent = True
        _supabase_sincronizar_senha_auth(
            int(resultado["id"]),
            resultado.get("supabase_auth_id", ""),
            resultado.get("email", ""),
            nova_senha,
        )
        log.info(f"Senha do usuário {resultado['username']} redefinida por {current_user.username}")
        _enviar_notificacao_senha_alterada_async(resultado.get("email", ""), resultado.get("nome_completo", ""))
        return jsonify({"sucesso": True, "mensagem": f"Senha de '{resultado['username']}' redefinida com sucesso!"})
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
    except Exception as e:
        log.error(f"Erro ao redefinir senha do usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao redefinir senha."}), 500


@app.route("/api/usuarios/<int:user_id>/enviar-otp-reset", methods=["POST"])
@app.route("/api/usuarios/<int:user_id>/enviar-link-reset", methods=["POST"])
@login_required
@admin_required
def api_enviar_link_reset_usuario(user_id: int):
    """Dispara um código OTP de 6 dígitos via Supabase Auth para o e-mail do usuário selecionado."""
    chave_rl_admin_mail = f"admin_reset_mail:{current_user.id}"
    rl = _avaliar_rate_limit(chave_rl_admin_mail, max_tentativas=5, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitos envios de recuperação em sequência. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

    try:
        usuario = database.buscar_usuario_por_username_por_id(user_id)
        if not usuario:
            return jsonify({"erro": "Usuário não encontrado ou inativo."}), 404
        if not usuario.get("email"):
            return jsonify({"erro": f"O usuário '{usuario['username']}' ainda não possui um e-mail cadastrado."}), 400

        desafio = _disparar_otp_para_desafio(
            usuario_id=int(usuario["id"]),
            tipo="reset_senha",
            email_destino=usuario["email"],
            ip_cliente=_obter_ip_cliente(),
        )
        if not desafio:
            return jsonify({"erro": "Falha ao enviar código OTP por e-mail. Verifique a configuração do Supabase Auth ou SMTP no .env."}), 500

        aviso_dev = " (Modo Dev: código registrado no console do servidor)" if desafio.get("canal") == "dev_console" else ""
        return jsonify({
            "sucesso": True,
            "mensagem": f"Código OTP de 6 dígitos enviado para {usuario['email']}{aviso_dev}! Oriente o usuário a usar 'Esqueceu a senha?' na tela de login.",
        })
    except Exception as e:
        log.error(f"Erro ao enviar OTP de reset para usuário ID={user_id}: {e}")
        return jsonify({"erro": "Falha interna ao disparar código OTP de recuperação."}), 500


@app.route("/api/usuarios/<int:user_id>", methods=["DELETE"])
@login_required
@admin_required
def api_excluir_usuario(user_id: int):
    """Exclui um usuário do sistema (com rate limit persistente)."""
    rl = _avaliar_rate_limit(f"admin_users_mut:{current_user.id}", max_tentativas=15, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas operações administrativas em sequência. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)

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


_MAX_INTERVALO_RELATORIO_DIAS = 3653


def _validar_intervalo_datas(data_inicio: str, data_fim: str) -> tuple[str, str]:
    """Valida ordem e limita a 10 anos o intervalo usado por consultas e exportações."""
    inicio = _validar_data_iso(data_inicio, "data_inicio")
    fim = _validar_data_iso(data_fim, "data_fim")
    inicio_data = date.fromisoformat(inicio)
    fim_data = date.fromisoformat(fim)

    if fim_data < inicio_data:
        raise ValueError("A data final não pode ser anterior à data inicial.")
    if (fim_data - inicio_data).days > _MAX_INTERVALO_RELATORIO_DIAS:
        raise ValueError("O período máximo para consulta e exportação é de 10 anos.")
    return inicio, fim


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

        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str, "realiza_compras": bool})
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()
        realiza_compras = data.get("realiza_compras", True)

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
        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str, "realiza_compras": bool})
        nome = (data.get("nome") or "").strip()
        descricao = (data.get("descricao") or "").strip()
        realiza_compras = data.get("realiza_compras", True)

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

        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str})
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
        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str})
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

        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str})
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
        data = _obter_objeto_json()
        _validar_campos_json(data, {"nome": str, "descricao": str})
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
        data = _obter_objeto_json()
        _validar_campos_json(data, {
            "descricao": str,
            "data_compra": str,
            "setor_id": "identificador",
            "setor_destino_id": "identificador",
            "fornecedor_id": "identificador",
            "categoria_id": "identificador",
            "rubrica_id": "identificador",
            "destino": str,
            "valor": "numero",
        })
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
        data_inicio, data_fim = _validar_intervalo_datas(data_inicio, data_fim)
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
        if len(despesas) > database.MAX_DESPESAS_POR_CONSULTA:
            return jsonify({"erro": "O resultado excede 10.000 despesas. Reduza o período ou aplique mais filtros."}), 422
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


@app.route("/api/despesas/periodo", methods=["GET"])
@login_required
def api_despesas_periodo():
    """Retorna a data da primeira e da última despesa cadastrada para o filtro 'Todo o Período'."""
    try:
        periodo = database.buscar_periodo_despesas()
        return jsonify(periodo)
    except Exception as e:
        log.error(f"Erro em /api/despesas/periodo: {e}")
        return jsonify({"erro": "Falha ao consultar o período das despesas."}), 500


@app.route("/api/despesas/<int:despesa_id>", methods=["PUT", "DELETE"])
@login_required
def api_despesa_item(despesa_id: int):
    """PUT: Atualiza lançamento de despesa. DELETE: Exclui despesa pelo ID."""
    if request.method == "PUT":
        negado = _negar_se_sem_permissao("despesas_editar", "editar despesas")
        if negado:
            return negado

        data = _obter_objeto_json()
        _validar_campos_json(data, {
            "descricao": str,
            "data_compra": str,
            "setor_id": "identificador",
            "setor_destino_id": "identificador",
            "fornecedor_id": "identificador",
            "categoria_id": "identificador",
            "rubrica_id": "identificador",
            "destino": str,
            "valor": "numero",
        })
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
    """Remove todas as despesas cadastradas no sistema (exclusivo para administradores, com rate limit persistente)."""
    rl = _avaliar_rate_limit(f"admin_clear_desp:{current_user.id}", max_tentativas=3, janela_segundos=900, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas operações destrutivas em sequência. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)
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
        data = _obter_objeto_json()
        _validar_campos_json(data, {
            "setor_id": int,
            "ano": int,
            "mes": (int, str),
            "aplicar_todos": bool,
            "valor": "numero",
        })
        setor_id = data.get("setor_id")
        ano = data.get("ano")
        mes = data.get("mes")
        aplicar_todos = data.get("aplicar_todos", False)
        valor_raw = data.get("valor")

        if aplicar_todos and mes not in (None, "todos"):
            return jsonify({"erro": "Quando aplicar_todos for true, mes deve ser omitido ou igual a 'todos'."}), 400
        if not aplicar_todos and type(mes) is not int:
            return jsonify({"erro": "mes deve ser um número inteiro entre 1 e 12."}), 400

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

        empresa_config = database.obter_configuracao_empresa()
        report.gerar_pdf_resumo_setores(
            setores=setores,
            ano=ano,
            total_orcado_fmt=database._fmt_moeda(total_orcado),
            total_gasto_fmt=database._fmt_moeda(total_gasto),
            saldo_geral_fmt=database._fmt_moeda(saldo_geral),
            percentual_geral_fmt=database._fmt_percentual(pct_geral),
            status_geral=status_geral,
            arquivo_destino=buffer_pdf,
            empresa_config=empresa_config,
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
    try:
        data_inicio, data_fim = _validar_intervalo_datas(data_inicio, data_fim)
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400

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
    try:
        data_inicio, data_fim = _validar_intervalo_datas(data_inicio, data_fim)
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400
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
            if len(despesas) > database.MAX_DESPESAS_POR_CONSULTA:
                return jsonify({"erro": "O relatório excede 10.000 despesas. Reduza o período ou aplique mais filtros."}), 422
            total_gasto_num = sum(d["valor"] for d in despesas)
            total_gasto_fmt = database._fmt_moeda(total_gasto_num)

            empresa_config = database.obter_configuracao_empresa()
            try:
                filtros_ativos = database.buscar_nomes_filtros(
                    setor_id=setor_id,
                    setor_destino_id=setor_destino_id,
                    fornecedor_id=fornecedor_id,
                    categoria_id=categoria_id,
                )
            except Exception as e:
                log.warning(f"Não foi possível resolver nomes dos filtros para o PDF detalhado: {e}")
                filtros_ativos = []

            nome_arquivo = f"Despesas_Empresariais_{timestamp}.pdf"

            report.gerar_pdf_detalhado(
                despesas=despesas,
                periodo_texto=periodo_texto,
                total_gasto=total_gasto_fmt,
                arquivo_destino=buffer_pdf,
                empresa_config=empresa_config,
                filtros_ativos=filtros_ativos,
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
            empresa_config = database.obter_configuracao_empresa()
            try:
                filtros_ativos = database.buscar_nomes_filtros(
                    setor_id=setor_id,
                    setor_destino_id=setor_destino_id,
                    fornecedor_id=fornecedor_id,
                    categoria_id=categoria_id,
                )
            except Exception as e:
                log.warning(f"Não foi possível resolver nomes dos filtros para o PDF resumido: {e}")
                filtros_ativos = []

            total_orcado = sum(float(m.get("orcado", 0)) for m in meses)
            total_gasto = sum(float(m.get("gasto", 0)) for m in meses)
            saldo = total_orcado - total_gasto
            pct_geral = round((total_gasto / total_orcado * 100), 2) if total_orcado > 0 else 0.0
            status_geral = (
                "Sem orçamento"
                if (total_orcado == 0 and total_gasto == 0)
                else database.calcular_status_orcamento(pct_geral, total_orcado, total_gasto)
            )
            resumo_kpis = {
                "total_orcado": total_orcado,
                "total_orcado_fmt": database._fmt_moeda(total_orcado),
                "total_gasto": total_gasto,
                "total_gasto_fmt": database._fmt_moeda(total_gasto),
                "saldo": saldo,
                "saldo_fmt": database._fmt_moeda(saldo),
                "percentual": pct_geral,
                "percentual_fmt": database._fmt_percentual(pct_geral),
                "status": status_geral,
            }

            dados_tabela = [
                [
                    m["mes"],
                    m["orcado_fmt"],
                    m["gasto_fmt"],
                    m.get("saldo_fmt") or database._fmt_moeda(float(m.get("orcado", 0)) - float(m.get("gasto", 0))),
                    m["percentual_fmt"],
                    m["status"],
                ]
                for m in meses
            ]

            nome_arquivo = f"Orcamento_Resumo_{timestamp}.pdf"

            report.gerar_pdf_resumo(
                dados=dados_tabela,
                periodo_texto=periodo_texto,
                arquivo_destino=buffer_pdf,
                empresa_config=empresa_config,
                filtros_ativos=filtros_ativos,
                resumo_kpis=resumo_kpis,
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
    try:
        data_inicio, data_fim = _validar_intervalo_datas(data_inicio, data_fim)
    except ValueError as ve:
        return jsonify({"erro": str(ve)}), 400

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
        if len(despesas) > database.MAX_DESPESAS_POR_CONSULTA:
            return jsonify({"erro": "A exportação excede 10.000 despesas. Reduza o período ou aplique mais filtros."}), 422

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
    """Atualiza o nome e o ícone da empresa exibidos no cabeçalho (exclusivo admin, com rate limit persistente)."""
    rl = _avaliar_rate_limit(f"admin_cfg_empresa:{current_user.id}", max_tentativas=10, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas alterações na identidade da empresa. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)
    dados = _obter_objeto_json()
    _validar_campos_json(dados, {
        "nome_empresa": str,
        "icone_tipo": str,
        "icone_preset": str,
        "icone_imagem": (str, type(None)),
    })
    try:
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
    """Restaura nome e ícone da empresa para o padrão do sistema (exclusivo admin, com rate limit persistente)."""
    rl = _avaliar_rate_limit(f"admin_cfg_empresa:{current_user.id}", max_tentativas=10, janela_segundos=300, persistente=True)
    if not rl["permitido"]:
        resp = jsonify({"erro": f"Muitas alterações na identidade da empresa. Aguarde {_formatar_tempo_espera(rl['retry_after'])}."})
        resp.status_code = 429
        return _aplicar_headers_rate_limit(resp, rl)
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


def _logar_configuracao_otp_inicial() -> None:
    """Registra no startup um resumo seguro (sem segredos) dos canais OTP detectados."""
    provedor = _otp_provider_efetivo()
    sb_ok = _supabase_auth_configurado()
    smtp_ok = _smtp_configurado()
    svc_key = config.SUPABASE_SERVICE_ROLE_KEY
    if not svc_key:
        tipo_svc = "ausente"
    elif svc_key.startswith("sb_secret_"):
        tipo_svc = "sb_secret"
    elif _eh_jwt_legado(svc_key):
        tipo_svc = "jwt_legado"
    else:
        tipo_svc = "configurada"

    resumo_smtp = (
        f"configurado ({config.SMTP_HOST}:{config.SMTP_PORT}, tls={int(config.SMTP_USE_TLS)}, ssl={int(config.SMTP_USE_SSL)})"
        if smtp_ok
        else "ausente"
    )
    log.info(
        f"Configuração OTP inicial: OTP_PROVIDER={provedor} | "
        f"supabase_auth={'configurado' if sb_ok else 'ausente'} (service_key={tipo_svc}) | "
        f"smtp={resumo_smtp}"
    )
    if smtp_ok and config.SMTP_PORT == 465 and not config.SMTP_USE_SSL:
        log.warning(
            "SMTP_PORT=465 detectado sem SMTP_USE_SSL=1; verifique SMTP_USE_SSL=1 e SMTP_USE_TLS=0."
        )
    if not _otp_envio_disponivel():
        log.warning(
            "Nenhum provedor OTP operacional configurado (Supabase Auth e SMTP ausentes em produção)."
        )


_logar_configuracao_otp_inicial()


if __name__ == "__main__":
    app.run(debug=config.FLASK_DEBUG, port=config.FLASK_PORT)
