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
TRUSTED_PROXY_COUNT = max(0, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
USER_CACHE_TTL = max(0.0, float(os.getenv("USER_CACHE_TTL", "0")))
MAX_CONTENT_LENGTH = max(262_144, int(os.getenv("MAX_CONTENT_LENGTH", str(2 * 1024 * 1024))))  # 2 MB padrão

_raw_allowed_origins = os.getenv("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS: set[str] = {
    o.strip().rstrip("/") for o in _raw_allowed_origins.split(",") if o.strip()
}

# ── Rate Limiting Distribuído (Redis Opcional — fallback automático em memória)
REDIS_URL = os.getenv("REDIS_URL", "").strip()
RATE_LIMIT_KEY_PREFIX = os.getenv("RATE_LIMIT_KEY_PREFIX", "bc:rl:").strip() or "bc:rl:"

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