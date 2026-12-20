-- MIGRAÇÃO: ESQUEMA EXPLÍCITO E PAPEL DE RUNTIME COM MENOR PRIVILÉGIO
-- BudgetControl — Sistema de Controle Orçamentário
--
-- Execute como proprietário/administrador do banco depois das migrações base.
-- Este script não cria credenciais de login nem concede membership ao usuário
-- configurado em DB_USER. Isso requer verificar primeiro o role de conexão real.
-- Depois de provisionar uma role LOGIN dedicada no provedor, o administrador
-- deve conceder membership com `GRANT budgetcontrol_app TO <role_login_verificada>`.
-- Nunca use a role postgres/superuser ou uma role com BYPASSRLS como DB_USER.
-- Nenhuma tabela, coluna ou linha é removida.

BEGIN;

-- Não altere políticas públicas no escuro. Pare para revisão manual se houver
-- qualquer política existente concedendo alcance a anon, authenticated ou PUBLIC.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND roles && ARRAY['anon', 'authenticated', 'public']::name[]
    ) THEN
        RAISE EXCEPTION 'Há políticas RLS aplicáveis a anon/authenticated/PUBLIC. Revise-as antes de provisionar a role de runtime.';
    END IF;
END;
$$;

-- Colunas usadas pelo runtime. As operações são idempotentes.
ALTER TABLE public.usuarios
    ADD COLUMN IF NOT EXISTS permissoes jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS email varchar(255),
    ADD COLUMN IF NOT EXISTS session_version integer NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS telefone text,
    ADD COLUMN IF NOT EXISTS email_confirmado boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS supabase_auth_id text;

CREATE UNIQUE INDEX IF NOT EXISTS idx_usuarios_email_unique
    ON public.usuarios (LOWER(email))
    WHERE email IS NOT NULL AND email <> '';

CREATE INDEX IF NOT EXISTS idx_usuarios_supabase_auth_id
    ON public.usuarios (supabase_auth_id)
    WHERE supabase_auth_id IS NOT NULL AND supabase_auth_id <> '';

ALTER TABLE public.despesas
    ADD COLUMN IF NOT EXISTS setor_destino_id integer REFERENCES public.setores(id);

ALTER TABLE public.setores
    ADD COLUMN IF NOT EXISTS realiza_compras boolean NOT NULL DEFAULT true;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.despesas
        WHERE destino IS NOT NULL AND char_length(destino) > 500
    ) THEN
        RAISE EXCEPTION 'A migração foi interrompida. Revise despesas.destino com mais de 500 caracteres antes de restringir a coluna.';
    END IF;
    ALTER TABLE public.despesas
        ALTER COLUMN destino TYPE varchar(500)
        USING destino::varchar(500);
END;
$$;

CREATE TABLE IF NOT EXISTS public.tokens_recuperacao_senha (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id integer NOT NULL REFERENCES public.usuarios(id) ON DELETE CASCADE,
    token_hash varchar(64) NOT NULL UNIQUE,
    expira_em timestamptz NOT NULL,
    usado_em timestamptz,
    ip_solicitante varchar(64),
    criado_em timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tokens_recuperacao_hash
    ON public.tokens_recuperacao_senha (token_hash);
CREATE INDEX IF NOT EXISTS idx_tokens_recuperacao_usuario
    ON public.tokens_recuperacao_senha (usuario_id);

CREATE TABLE IF NOT EXISTS public.verificacoes_conta_otp (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    challenge_hash text NOT NULL UNIQUE,
    usuario_id integer NOT NULL REFERENCES public.usuarios(id) ON DELETE CASCADE,
    tipo text NOT NULL CHECK (tipo IN ('reset_senha', 'confirmar_cadastro', 'troca_email')),
    email_destino text NOT NULL,
    otp_dev_hash text,
    tentativas integer NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
    max_tentativas integer NOT NULL DEFAULT 5 CHECK (max_tentativas >= 1),
    expira_em timestamptz NOT NULL,
    verificado_em timestamptz,
    reset_token_hash text UNIQUE,
    reset_expira_em timestamptz,
    usado_em timestamptz,
    ip_solicitante text,
    criado_em timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_verificacoes_otp_usuario_tipo
    ON public.verificacoes_conta_otp (usuario_id, tipo)
    WHERE usado_em IS NULL;
CREATE INDEX IF NOT EXISTS idx_verificacoes_otp_expira_em
    ON public.verificacoes_conta_otp (expira_em);

CREATE TABLE IF NOT EXISTS public.rate_limits (
    chave text PRIMARY KEY,
    contagem integer NOT NULL DEFAULT 1 CHECK (contagem >= 0),
    expira_em timestamptz NOT NULL,
    bloqueado_ate timestamptz,
    atualizado_em timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_rate_limits_expira_em
    ON public.rate_limits (expira_em);

CREATE TABLE IF NOT EXISTS public.configuracoes_empresa (
    id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    nome_empresa varchar(100) NOT NULL DEFAULT 'Controle Corporativo de Despesas',
    icone_tipo varchar(20) NOT NULL DEFAULT 'preset',
    icone_preset varchar(32) NOT NULL DEFAULT 'cifrao',
    icone_imagem text,
    atualizado_em timestamptz NOT NULL DEFAULT now()
);

-- Nenhuma política é concedida às roles públicas do PostgREST.
-- A role de runtime acessa somente as tabelas de domínio declaradas aqui.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'budgetcontrol_app') THEN
        EXECUTE 'CREATE ROLE budgetcontrol_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS';
    END IF;
END;
$$;

DO $$
DECLARE
    nome_tabela text;
    nome_sequencia text;
    tabelas text[] := ARRAY[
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
    ];
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'budgetcontrol_app'
          AND (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolinherit)
    ) THEN
        RAISE EXCEPTION 'A role budgetcontrol_app já existe com atributos privilegiados. Revise-a antes de continuar.';
    END IF;

    EXECUTE 'GRANT USAGE ON SCHEMA public TO budgetcontrol_app';
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO budgetcontrol_app', current_database());

    FOREACH nome_tabela IN ARRAY tabelas LOOP
        IF to_regclass(format('public.%I', nome_tabela)) IS NULL THEN
            IF nome_tabela = 'despesas_auditoria' THEN
                CONTINUE;
            END IF;
            RAISE EXCEPTION 'Tabela obrigatória public.% ausente. Execute as migrações base primeiro.', nome_tabela;
        END IF;
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', nome_tabela);

        IF nome_tabela = 'despesas_auditoria' THEN
            EXECUTE format('GRANT INSERT ON TABLE public.%I TO budgetcontrol_app', nome_tabela);
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = nome_tabela
                  AND policyname = 'budgetcontrol_app_insert'
            ) THEN
                EXECUTE format(
                    'CREATE POLICY budgetcontrol_app_insert ON public.%I FOR INSERT TO budgetcontrol_app WITH CHECK (true)',
                    nome_tabela
                );
            END IF;
        ELSIF nome_tabela = 'configuracoes_empresa' THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE ON TABLE public.%I TO budgetcontrol_app', nome_tabela);
        ELSE
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO budgetcontrol_app', nome_tabela);
        END IF;

        IF nome_tabela <> 'despesas_auditoria' AND NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = nome_tabela
              AND policyname = 'budgetcontrol_app_access'
        ) THEN
            EXECUTE format(
                'CREATE POLICY budgetcontrol_app_access ON public.%I FOR ALL TO budgetcontrol_app USING (true) WITH CHECK (true)',
                nome_tabela
            );
        END IF;

        FOR nome_sequencia IN
            SELECT sequence_class.relname
            FROM pg_class AS sequence_class
            JOIN pg_depend AS dependency
              ON dependency.objid = sequence_class.oid
            JOIN pg_class AS table_class
              ON table_class.oid = dependency.refobjid
            JOIN pg_namespace AS schema_namespace
              ON schema_namespace.oid = sequence_class.relnamespace
            WHERE sequence_class.relkind = 'S'
              AND dependency.classid = 'pg_class'::regclass
              AND dependency.refclassid = 'pg_class'::regclass
              AND dependency.deptype IN ('a', 'i')
              AND table_class.relname = nome_tabela
              AND schema_namespace.nspname = 'public'
        LOOP
            EXECUTE format(
                'GRANT USAGE, SELECT, UPDATE ON SEQUENCE public.%I TO budgetcontrol_app',
                nome_sequencia
            );
        END LOOP;
    END LOOP;
END;
$$;

-- Revise políticas preexistentes aplicáveis a roles públicas. A migration não
-- as remove automaticamente porque sua origem e finalidade precisam ser avaliadas.
SELECT tablename, policyname, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND (roles && ARRAY['anon', 'authenticated', 'public']::name[])
ORDER BY tablename, policyname;

SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, rolinherit
FROM pg_roles
WHERE rolname = 'budgetcontrol_app';

SELECT table_name, grantee, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND grantee = 'budgetcontrol_app'
ORDER BY table_name, privilege_type;

-- Confirma a presença dos objetos e atributos esperados sem mostrar dados.
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (table_name, column_name) IN (
      ('despesas', 'setor_destino_id'),
      ('despesas', 'destino'),
      ('setores', 'realiza_compras'),
      ('usuarios', 'permissoes'),
      ('usuarios', 'email'),
      ('usuarios', 'session_version'),
      ('usuarios', 'telefone'),
      ('usuarios', 'email_confirmado'),
      ('usuarios', 'supabase_auth_id'),
      ('configuracoes_empresa', 'id'),
      ('configuracoes_empresa', 'icone_imagem')
  )
ORDER BY table_name, column_name;

COMMIT;
