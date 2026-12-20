-- ============================================================
-- MIGRAÇÃO DE SEGURANÇA: ROW LEVEL SECURITY (RLS) E SESSÕES
-- BudgetControl — Sistema de Controle Orçamentário
-- ============================================================
-- Execute este script no SQL Editor do Supabase (ou psql).
-- Script 100% idempotente: pode ser executado mais de uma vez.
--
-- Objetivo:
--   1. Ativar RLS em todas as tabelas do schema public para
--      bloquear acesso via API pública (PostgREST / anon key).
--      A role de runtime budgetcontrol_app recebe políticas explícitas via
--      DB scripts/migration_runtime_least_privilege.sql. Roles públicas do
--      PostgREST permanecem sem política de acesso.
--   2. Adicionar coluna session_version em usuarios para
--      invalidação imediata de sessões ao trocar/redefinir senha
--      ou alterar permissões/status.
-- ============================================================

BEGIN;

-- 1. Coluna session_version para revogação de sessões ativas
ALTER TABLE IF EXISTS public.usuarios
    ADD COLUMN IF NOT EXISTS session_version integer NOT NULL DEFAULT 1;

-- 2. Ativação de Row Level Security em todas as tabelas do domínio
-- (Sem políticas para roles anon/authenticated = negação total via API pública)
ALTER TABLE IF EXISTS public.usuarios                   ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.tokens_recuperacao_senha   ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.despesas                   ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.despesas_auditoria         ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.setores                    ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.fornecedores               ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.rubricas                   ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.orcamentos_setores         ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.orcamentos_anuais          ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.orcamentos_mensais         ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.configuracoes_empresa      ENABLE ROW LEVEL SECURITY;

-- 3. Verificação final: todas as 11 tabelas listadas devem retornar rowsecurity = true
SELECT
    schemaname,
    tablename,
    rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
      'usuarios',
      'tokens_recuperacao_senha',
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
