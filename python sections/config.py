import os
import secrets
import sys
from pathlib import Path
from dotenv import load_dotenv

# Carrega as variáveis do arquivo .env (CWD ou diretório de config.py)
load_dotenv()
load_dotenv(Path(__file__).resolve().parent / ".env")

# ── Validação de variáveis obrigatórias ──────────────────────────────────────

def _obrigatorio(chave: str) -> str:
    """Retorna o valor da variável de ambiente ou encerra com mensagem clara."""
    valor = os.getenv(chave)
    if not valor:
        print(f"[ERRO FATAL] Variável de ambiente obrigatória não encontrada: '{chave}'")
        print("  → Verifique se o arquivo .env existe e está preenchido corretamente.")
        sys.exit(1)
    return valor

# ── Credenciais do Banco de Dados (PostgreSQL / Supabase) ────────────────────

DB_HOST     = _obrigatorio("DB_HOST")       # Ex: db.xxxxx.supabase.co
DB_PORT     = os.getenv("DB_PORT", "5432")   # Padrão PostgreSQL
DB_NAME     = _obrigatorio("DB_NAME")       # Ex: postgres
DB_USER     = _obrigatorio("DB_USER")       # Ex: postgres.xxxxx
DB_PASSWORD = _obrigatorio("DB_PASSWORD")

# ── Configurações de Segurança e Servidor Flask ──────────────────────────────

FLASK_DEBUG = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")
FLASK_PORT  = int(os.getenv("FLASK_PORT", "5000"))

_secret_key_env = (os.getenv("SECRET_KEY") or "").strip()
if not _secret_key_env:
    if FLASK_DEBUG:
        _secret_key_env = secrets.token_hex(32)
    else:
        print("[ERRO FATAL] Variável de ambiente obrigatória não encontrada: 'SECRET_KEY'")
        print("  → Gere uma chave segura com: python -c \"import secrets; print(secrets.token_hex(32))\"")
        sys.exit(1)
elif not FLASK_DEBUG and len(_secret_key_env) < 32:
    print("[ERRO FATAL] 'SECRET_KEY' deve ter pelo menos 32 caracteres em produção.")
    sys.exit(1)

SECRET_KEY = _secret_key_env

_cookie_secure_default = "0" if FLASK_DEBUG else "1"
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", _cookie_secure_default).strip().lower() in ("1", "true", "yes")
FORCE_HTTPS = os.getenv("FORCE_HTTPS", "0" if FLASK_DEBUG else "1").strip().lower() in ("1", "true", "yes")
TRUSTED_PROXY_COUNT = max(0, int(os.getenv("TRUSTED_PROXY_COUNT", "0")))
USER_CACHE_TTL = max(0.0, float(os.getenv("USER_CACHE_TTL", "0")))
MAX_CONTENT_LENGTH = max(262_144, int(os.getenv("MAX_CONTENT_LENGTH", str(2 * 1024 * 1024))))  # 2 MB padrão

_raw_allowed_origins = os.getenv("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS: set[str] = {
    o.strip().rstrip("/") for o in _raw_allowed_origins.split(",") if o.strip()
}

# ── Rate Limiting Distribuído (Redis -> PostgreSQL -> Memória) ───────────────
REDIS_URL = os.getenv("REDIS_URL", "").strip()
RATE_LIMIT_KEY_PREFIX = os.getenv("RATE_LIMIT_KEY_PREFIX", "bc:rl:").strip() or "bc:rl:"
RATE_LIMIT_PG_FALLBACK = os.getenv("RATE_LIMIT_PG_FALLBACK", "1").strip().lower() in ("1", "true", "yes")
RL_LOGIN_IP_MAX = max(3, int(os.getenv("RL_LOGIN_IP_MAX", "10")))
RL_LOGIN_USER_MAX = max(3, int(os.getenv("RL_LOGIN_USER_MAX", "6")))
RL_OTP_IP_MAX = max(2, int(os.getenv("RL_OTP_IP_MAX", "5")))
RL_OTP_USER_MAX = max(2, int(os.getenv("RL_OTP_USER_MAX", "3")))
RL_API_GLOBAL_MAX = max(30, int(os.getenv("RL_API_GLOBAL_MAX", "120")))

# ── Configurações de Supabase Auth (OTP de 6 dígitos e Sincronização) ────────
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_ANON_KEY = (
    os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_PUBLISHABLE_KEY") or ""
).strip()
SUPABASE_SERVICE_ROLE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SECRET_KEY") or ""
).strip()
SUPABASE_AUTH_TIMEOUT = max(2.0, float(os.getenv("SUPABASE_AUTH_TIMEOUT", "10")))
OTP_EXPIRA_MINUTOS = max(3, min(60, int(os.getenv("OTP_EXPIRA_MINUTOS", "10"))))
OTP_RESEND_COOLDOWN_SEGUNDOS = max(15, min(300, int(os.getenv("OTP_RESEND_COOLDOWN_SEGUNDOS", "60"))))
OTP_MAX_TENTATIVAS = max(3, min(10, int(os.getenv("OTP_MAX_TENTATIVAS", "5"))))
OTP_RESET_SESSION_EXPIRA_MINUTOS = max(5, min(30, int(os.getenv("OTP_RESET_SESSION_EXPIRA_MINUTOS", "10"))))
_otp_provider_raw = (os.getenv("OTP_PROVIDER") or "auto").strip().lower()
OTP_PROVIDER = _otp_provider_raw if _otp_provider_raw in ("auto", "supabase", "smtp") else "auto"

# ── Configurações do Google reCAPTCHA v2 Checkbox ────────────────────────────
RECAPTCHA_SITE_KEY = os.getenv("RECAPTCHA_SITE_KEY", "").strip()
RECAPTCHA_SECRET_KEY = os.getenv("RECAPTCHA_SECRET_KEY", "").strip()
RECAPTCHA_VERIFY_TIMEOUT = max(2.0, float(os.getenv("RECAPTCHA_VERIFY_TIMEOUT", "5")))
RECAPTCHA_VERIFY_HOSTNAME = os.getenv(
    "RECAPTCHA_VERIFY_HOSTNAME",
    "0" if FLASK_DEBUG else "1",
).strip().lower() in ("1", "true", "yes")

_recaptcha_enabled_raw = (os.getenv("RECAPTCHA_ENABLED") or "").strip().lower()
if _recaptcha_enabled_raw in ("1", "true", "yes"):
    if not FLASK_DEBUG and (not RECAPTCHA_SITE_KEY or not RECAPTCHA_SECRET_KEY):
        print("[ERRO FATAL] RECAPTCHA_ENABLED=1 exige RECAPTCHA_SITE_KEY e RECAPTCHA_SECRET_KEY em produção.")
        sys.exit(1)
    RECAPTCHA_ENABLED = bool(RECAPTCHA_SITE_KEY and RECAPTCHA_SECRET_KEY)
elif _recaptcha_enabled_raw in ("0", "false", "no"):
    RECAPTCHA_ENABLED = False
else:
    RECAPTCHA_ENABLED = bool(RECAPTCHA_SITE_KEY and RECAPTCHA_SECRET_KEY)

# ── Configurações de E-mail (SMTP), Alertas e Recuperação de Senha ───────────
SMTP_HOST     = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT     = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER     = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM     = os.getenv("SMTP_FROM", "").strip() or SMTP_USER or "no-reply@budgetcontrol.local"
SMTP_USE_TLS  = os.getenv("SMTP_USE_TLS", "1").strip().lower() in ("1", "true", "yes")
SMTP_USE_SSL  = os.getenv("SMTP_USE_SSL", "0").strip().lower() in ("1", "true", "yes")
APP_BASE_URL  = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
RESET_TOKEN_EXPIRA_MINUTOS = int(os.getenv("RESET_TOKEN_EXPIRA_MINUTOS", "30"))
SECURITY_ALERT_EMAIL = os.getenv("SECURITY_ALERT_EMAIL", "").strip()


# ── Configurações de Filtro do Relatório ─────────────────────────────────────
# Estes valores podem ser sobrescritos via argumentos de linha de comando (CLI).

ANO_FILTRO = 2026

ARQUIVO_PDF = "Orcamento.pdf"  # Sobrescrito em main.py com data dinâmica

# ── Configurações Visuais da Tabela ──────────────────────────────────────────

CABECALHO = [
    "Mês", "Orçado (R$)", "Gasto (R$)", "% Utilizado", "Status"
]

COL_WIDTHS = [60, 100, 100, 90, 180]
