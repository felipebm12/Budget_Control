-- ============================================================
-- MIGRAÇÃO: OTP SUPABASE, CONFIRMAÇÃO DE CONTA, TELEFONE E RATE LIMITS
-- BudgetControl — Sistema de Controle Orçamentário
-- ============================================================
-- Execute este script no SQL Editor do Supabase (ou psql).
-- Script 100% idempotente e retrocompatível: pode ser executado mais de uma vez.
-- ============================================================

BEGIN;

-- ============================================================
-- 1. NOVAS COLUNAS NA TABELA public.usuarios
-- Usuários já existentes permanecem com email_confirmado = true.
-- Novos usuários criados pelo painel nascem com email_confirmado = false.
-- ============================================================

ALTER TABLE public.usuarios
    ADD COLUMN IF NOT EXISTS telefone text;

ALTER TABLE public.usuarios
    ADD COLUMN IF NOT EXISTS email_confirmado boolean NOT NULL DEFAULT true;

ALTER TABLE public.usuarios
    ADD COLUMN IF NOT EXISTS supabase_auth_id text;

CREATE INDEX IF NOT EXISTS idx_usuarios_supabase_auth_id
    ON public.usuarios (supabase_auth_id)
    WHERE supabase_auth_id IS NOT NULL AND supabase_auth_id <> '';

-- ============================================================
-- 2. TABELA public.verificacoes_conta_otp
-- Controla desafios de verificação OTP (reset_senha, confirmar_cadastro,
-- troca_email) sem armazenar o código OTP de 6 dígitos em texto puro.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.verificacoes_conta_otp (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    challenge_hash    text NOT NULL UNIQUE,
    usuario_id        integer NOT NULL REFERENCES public.usuarios(id) ON DELETE CASCADE,
    tipo              text NOT NULL CHECK (tipo IN ('reset_senha', 'confirmar_cadastro', 'troca_email')),
    email_destino     text NOT NULL,
    otp_dev_hash      text,
    tentativas        integer NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
    max_tentativas    integer NOT NULL DEFAULT 5 CHECK (max_tentativas >= 1),
    expira_em         timestamptz NOT NULL,
    verificado_em     timestamptz,
    reset_token_hash  text UNIQUE,
    reset_expira_em   timestamptz,
    usado_em          timestamptz,
    ip_solicitante    text,
    criado_em         timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_verificacoes_otp_usuario_tipo
    ON public.verificacoes_conta_otp (usuario_id, tipo)
    WHERE usado_em IS NULL;

CREATE INDEX IF NOT EXISTS idx_verificacoes_otp_expira_em
    ON public.verificacoes_conta_otp (expira_em);

-- ============================================================
-- 3. TABELA public.rate_limits
-- Armazena contadores e bloqueios progressivos persistentes entre
-- múltiplos workers Gunicorn quando REDIS_URL não está configurado.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.rate_limits (
    chave          text PRIMARY KEY,
    contagem       integer NOT NULL DEFAULT 1 CHECK (contagem >= 0),
    expira_em      timestamptz NOT NULL,
    bloqueado_ate  timestamptz,
    atualizado_em  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_rate_limits_expira_em
    ON public.rate_limits (expira_em);

-- ============================================================
-- 4. ROW LEVEL SECURITY (SEGURANÇA SUPABASE)
-- Negação total via PostgREST (roles anon/authenticated sem policies).
-- ============================================================

ALTER TABLE public.verificacoes_conta_otp ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rate_limits            ENABLE ROW LEVEL SECURITY;

-- ============================================================
-- 5. VERIFICAÇÃO FINAL (TODAS AS 13 TABELAS COM RLS = TRUE)
-- ============================================================

SELECT
    schemaname,
    tablename,
    rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
      'usuarios',
      'tokens_recuperacao_senha',
      'verificacoes_conta_otp',
      'rate_limits',
      'despesas',
      'despesas_auditoria',
      'setores',
      'fornecedores',
      'rubricas',
      'orcamentos_setores',
      'orcamentos_anuais',
      'orcamentos_mensais',
      'configuracoes_empresa'
  )
ORDER BY tablename;

COMMIT;
