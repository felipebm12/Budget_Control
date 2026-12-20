# Esquema do Banco de Dados e Regras de Acesso — BudgetControl SaaS

> **SGBD:** PostgreSQL (Supabase)  
> **Versão de referência:** v1.54  
> **Scripts oficiais:** [`DB scripts/migrationwithupdates.sql`](../DB%20scripts/migrationwithupdates.sql) | [`DB scripts/add_usuarios.sql`](../DB%20scripts/add_usuarios.sql) | [`DB scripts/security_hardening_rls.sql`](../DB%20scripts/security_hardening_rls.sql) | [`DB scripts/migration_otp_conta_ratelimit.sql`](../DB%20scripts/migration_otp_conta_ratelimit.sql) | [`DB scripts/migration_runtime_least_privilege.sql`](../DB%20scripts/migration_runtime_least_privilege.sql)
> **Camada de acesso:** [`python sections/database.py`](../python%20sections/database.py)

---

## 1. Diagrama Entidade-Relacionamento (ERD)

```mermaid
erDiagram
    orcamentos_anuais ||--o{ orcamentos_mensais : "1:N"
    orcamentos_mensais ||--o{ despesas : "1:N (opcional)"
    setores ||--o{ despesas : "setor_id (responsavel)"
    setores ||--o{ despesas : "setor_destino_id (destino)"
    setores ||--o{ orcamentos_setores : "1:N"
    fornecedores ||--o{ despesas : "1:N (opcional)"
    rubricas ||--o{ despesas : "1:N (obrigatorio)"
    despesas ||--o{ despesas_auditoria : "1:N (trigger)"
    usuarios ||--o{ tokens_recuperacao_senha : "1:N (CASCADE)"

    orcamentos_anuais {
        serial id PK
        integer ano
        numeric valor_orcado
        numeric percentual_alerta
        text descricao
    }

    orcamentos_mensais {
        serial id PK
        integer orcamento_anual_id FK
        integer mes
        numeric valor
    }

    setores {
        serial id PK
        varchar nome
        text descricao
        boolean realiza_compras
    }

    fornecedores {
        serial id PK
        varchar nome
        text descricao
    }

    rubricas {
        serial id PK
        varchar nome
        text descricao
    }

    orcamentos_setores {
        serial id PK
        integer setor_id FK
        integer ano
        integer mes
        numeric valor
    }

    despesas {
        serial id PK
        varchar descricao
        numeric valor
        date data_compra
        varchar destino
        integer rubrica_id FK
        integer setor_id FK
        integer setor_destino_id FK
        integer fornecedor_id FK
        integer orcamento_mensal_id FK
    }

    despesas_auditoria {
        identity id PK
        integer despesa_id FK
        varchar acao
        jsonb dados_anteriores
        jsonb dados_novos
        text usuario
        timestamptz data_alteracao
    }

    usuarios {
        identity id PK
        varchar username UK
        varchar email UK
        varchar senha_hash
        varchar nome_completo
        varchar tipo
        boolean ativo
        jsonb permissoes
        integer session_version
        timestamptz criado_em
        timestamptz ultimo_acesso
    }

    tokens_recuperacao_senha {
        identity id PK
        integer usuario_id FK
        varchar token_hash UK
        timestamptz expira_em
        timestamptz usado_em
        varchar ip_solicitante
        timestamptz criado_em
    }

    configuracoes_empresa {
        integer id PK
        varchar nome_empresa
        varchar icone_tipo
        varchar icone_preset
        text icone_imagem
        timestamptz atualizado_em
    }
```

---

## 2. Dicionário de Tabelas (11 Tabelas em `public`)

### 2.1 `despesas`
Armazena todos os lançamentos financeiros operacionais.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`SERIAL`) | Não | Chave primária (`PK`) |
| `descricao` | `varchar` / `text` | Não | Descrição da despesa |
| `valor` | `numeric` | Não | `CHECK (valor >= 0)` (`chk_despesas_valor_positivo`); API exige `> 0` até `999.999.999,99` |
| `data_compra` | `date` | Não | Data do lançamento |
| `destino` | `varchar(500)` | Sim | Finalidade/observação. Tipo assegurado por migração administrativa idempotente |
| `rubrica_id` | `integer` | Não | `FK -> rubricas(id)` (`NOT NULL`) |
| `setor_id` | `integer` | Não | `FK -> setores(id)` (`NOT NULL`) — setor comprador/responsável |
| `setor_destino_id` | `integer` | Sim | `FK -> setores(id)` — setor beneficiário/destinatário |
| `fornecedor_id` | `integer` | Sim | `FK -> fornecedores(id)` |
| `orcamento_mensal_id` | `integer` | Sim | `FK -> orcamentos_mensais(id)` |

**Índices em `despesas`:**
- `idx_despesas_data_compra (data_compra)`
- `idx_despesas_rubrica_id (rubrica_id)`
- `idx_despesas_setor_id (setor_id)`
- `idx_despesas_fornecedor_id (fornecedor_id)`
- `idx_despesas_orcamento_mensal_id (orcamento_mensal_id)`
- `idx_despesas_rubrica_data (rubrica_id, data_compra)`
- `idx_despesas_setor_data (setor_id, data_compra)`
- `idx_despesas_data_compra_mes (EXTRACT(YEAR FROM data_compra), EXTRACT(MONTH FROM data_compra))`

---

### 2.2 `despesas_auditoria`
Trilha de auditoria populada automaticamente por trigger em `despesas`.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`IDENTITY`) | Não | `PK` |
| `despesa_id` | `integer` | Não | `FK -> despesas(id) ON DELETE CASCADE` |
| `acao` | `varchar(10)` | Não | `CHECK (acao IN ('INSERT', 'UPDATE', 'DELETE'))` |
| `dados_anteriores` | `jsonb` | Sim | Snapshot `OLD` em `UPDATE`/`DELETE` |
| `dados_novos` | `jsonb` | Sim | Snapshot `NEW` em `INSERT`/`UPDATE` |
| `usuario` | `text` | Sim | Role PostgreSQL (`current_user`) |
| `data_alteracao` | `timestamptz` | Sim | `DEFAULT now()` |

**Índice:** `idx_despesas_auditoria_despesa (despesa_id)`.  
**Trigger:** `trg_despesas_auditoria` (`AFTER INSERT OR UPDATE OR DELETE ON despesas`) executa `fn_auditar_despesa()`.

> **Nota:** Como `despesas_auditoria.despesa_id` utiliza `ON DELETE CASCADE`, a exclusão de uma despesa remove em cascata os registros vinculados em `despesas_auditoria`. Para retenção imutável pós-exclusão em futuras versões, recomenda-se remover a FK `CASCADE` na Fase de Auditoria do [`IMPLEMENTATION-PLAN.md`](./IMPLEMENTATION-PLAN.md).

---

### 2.3 `setores`
Departamentos ou centros de custo da organização.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`SERIAL`) | Não | `PK` |
| `nome` | `varchar` | Não | Nome do setor |
| `descricao` | `text` | Sim | Descrição opcional |
| `realiza_compras` | `boolean` | Não | `DEFAULT true` — define se o setor aparece como *Setor Responsável* em novas despesas |

---

### 2.4 `fornecedores`
Parceiros comerciais vinculados às despesas.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`SERIAL`) | Não | `PK` |
| `nome` | `varchar` | Não | Razão social ou nome fantasia |
| `descricao` | `text` | Sim | Detalhes opcionais |

---

### 2.5 `rubricas` *(exibidas como "Categorias" na interface)*
Classificações contábeis/gerenciais das despesas.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`SERIAL`) | Não | `PK` |
| `nome` | `varchar` | Não | Nome da categoria/rubrica |
| `descricao` | `text` | Sim | Descrição opcional |

---

### 2.6 `orcamentos_setores`
Tetos financeiros mensais definidos individualmente por setor e ano (fonte principal da Visão Resumida e do Resumo por Setor).

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`SERIAL`) | Não | `PK` |
| `setor_id` | `integer` | Não | `FK -> setores(id)` |
| `ano` | `integer` | Não | Ano de referência |
| `mes` | `integer` | Não | Mês (`1` a `12`) |
| `valor` | `numeric` | Não | Valor orçado (`>= 0`) |

**Unicidade:** `UNIQUE (setor_id, ano, mes)` — permite `ON CONFLICT DO UPDATE` atômico.

---

### 2.7 `orcamentos_anuais` e `orcamentos_mensais`
Estrutura consolidada anual/mensal mantida para vínculo referencial com `despesas`.

- **`orcamentos_anuais`:** `id (PK)`, `ano`, `valor_orcado` (`CHECK (valor_orcado IS NULL OR valor_orcado >= 0)`), `percentual_alerta`, `descricao`.
- **`orcamentos_mensais`:** `id (PK)`, `orcamento_anual_id (FK -> orcamentos_anuais)`, `mes (1..12)`, `valor` (`CHECK (valor >= 0)`), com unicidade `uq_orcamento_mensal_anual_mes UNIQUE (orcamento_anual_id, mes)`.

---

### 2.8 `usuarios`
Contas de acesso à aplicação web e suas permissões granulares.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`IDENTITY`) | Não | `PK` |
| `username` | `varchar(50)` | Não | `UNIQUE` (`idx_usuarios_username`) |
| `email` | `varchar(255)` | Sim | Índice único parcial case-insensitive `idx_usuarios_email_unique ON (LOWER(email)) WHERE email IS NOT NULL AND email <> ''` |
| `senha_hash` | `varchar(255)` | Não | Hash `bcrypt` (cost 12) |
| `nome_completo` | `varchar(100)` | Não | `DEFAULT ''` |
| `tipo` | `varchar(20)` | Não | `DEFAULT 'usuario'`, `CHECK (tipo IN ('admin', 'usuario'))` |
| `ativo` | `boolean` | Não | `DEFAULT true` |
| `permissoes` | `jsonb` | Não | `DEFAULT '{}'::jsonb` — mapa booleano das 8 permissões granulares |
| `session_version` | `integer` | Não | `DEFAULT 1` — incrementado em troca/reset de senha ou alteração de perfil/permissões |
| `telefone` | `text` | Sim | Telefone normalizado em E.164 (`+55...`), editável pelo próprio usuário em Minha Conta |
| `email_confirmado` | `boolean` | Não | `DEFAULT true` (legado); novos usuários nascem `false` e confirmam via OTP no primeiro login |
| `supabase_auth_id` | `text` | Sim | UUID vinculado em `auth.users` do Supabase Auth (`idx_usuarios_supabase_auth_id`) |
| `criado_em` | `timestamptz` | Não | `DEFAULT now()` |
| `ultimo_acesso` | `timestamptz` | Sim | Atualizado de forma assíncrona no login |

---

### 2.9 `tokens_recuperacao_senha` *(Legado)*
Tabela legada mantida por retrocompatibilidade (o fluxo ativo passou a usar `verificacoes_conta_otp` + Supabase Auth).

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` (`IDENTITY`) | Não | `PK` |
| `usuario_id` | `integer` | Não | `FK -> usuarios(id) ON DELETE CASCADE` |
| `token_hash` | `varchar(64)` | Não | `UNIQUE` — apenas o hash **SHA-256** do token é persistido |
| `expira_em` | `timestamptz` | Não | Expiração padrão: `now() + 30 min` |
| `usado_em` | `timestamptz` | Sim | Preenchido no consumo único |
| `ip_solicitante` | `varchar(64)` | Sim | IP registrado na solicitação |
| `criado_em` | `timestamptz` | Não | `DEFAULT now()` |

**Índices:** `idx_tokens_recuperacao_hash (token_hash)` e `idx_tokens_recuperacao_usuario (usuario_id)`.

---

### 2.10 `verificacoes_conta_otp`
Controla desafios de verificação OTP de 6 dígitos integrados ao Supabase Auth (`reset_senha`, `confirmar_cadastro`, `troca_email`), sem armazenar o código OTP em texto puro. Criada por `DB scripts/migration_otp_conta_ratelimit.sql`. O runtime verifica sua presença sem DDL.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `bigint` (`IDENTITY`) | Não | `PK` |
| `challenge_hash` | `text` | Não | `UNIQUE` — hash SHA-256 do ID opaco salvo na sessão Flask |
| `usuario_id` | `integer` | Não | `FK -> usuarios(id) ON DELETE CASCADE` |
| `tipo` | `text` | Não | `CHECK (tipo IN ('reset_senha', 'confirmar_cadastro', 'troca_email'))` |
| `email_destino` | `text` | Não | E-mail de destino do código OTP |
| `otp_dev_hash` | `text` | Sim | Hash HMAC-SHA256 usado exclusivamente no fallback local (`FLASK_DEBUG=1`) |
| `tentativas` | `integer` | Não | `DEFAULT 0`, `CHECK (tentativas >= 0)` |
| `max_tentativas` | `integer` | Não | `DEFAULT 5`, `CHECK (max_tentativas >= 1)` — invalida o desafio ao atingir o limite |
| `expira_em` | `timestamptz` | Não | Expiração padrão: `now() + 10 min` |
| `verificado_em` | `timestamptz` | Sim | Timestamp da verificação bem-sucedida do OTP |
| `reset_token_hash` | `text` | Sim | `UNIQUE` — hash SHA-256 do token curto liberado para a etapa 3 de nova senha |
| `reset_expira_em` | `timestamptz` | Sim | Validade da etapa 3 de redefinição de senha |
| `usado_em` | `timestamptz` | Sim | Preenchido no consumo único ou bloqueio por tentativas |
| `ip_solicitante` | `text` | Sim | IP registrado na solicitação |
| `criado_em` | `timestamptz` | Não | `DEFAULT now()` |

**Índices:** `idx_verificacoes_otp_usuario_tipo (usuario_id, tipo) WHERE usado_em IS NULL` e `idx_verificacoes_otp_expira_em (expira_em)`.

---

### 2.11 `rate_limits`
Contadores distribuídos e bloqueios progressivos persistentes entre múltiplos workers Gunicorn quando `REDIS_URL` não está configurado.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `chave` | `text` | Não | `PK` (ex.: `login_ip:<ip>`, `login_user:<user>`, `lock:login_user:<user>`) |
| `contagem` | `integer` | Não | `DEFAULT 1`, `CHECK (contagem >= 0)` — incrementado atomicamente via `INSERT ... ON CONFLICT DO UPDATE` |
| `expira_em` | `timestamptz` | Não | Expiração da janela atual |
| `bloqueado_ate` | `timestamptz` | Sim | Timestamp final do bloqueio progressivo (lockout) quando ativo |
| `atualizado_em` | `timestamptz` | Não | `DEFAULT now()` |

**Índices:** `idx_rate_limits_expira_em (expira_em)`.

---

### 2.12 `configuracoes_empresa`
Tabela singleton (`id = 1`) criada por `DB scripts/migration_runtime_least_privilege.sql` para armazenar a identidade visual da empresa. O runtime verifica sua presença sem DDL.

| Coluna | Tipo | Nulo | Restrições / Observações |
|---|---|---|---|
| `id` | `integer` | Não | `PK`, `DEFAULT 1`, `CHECK (id = 1)` |
| `nome_empresa` | `varchar(100)` | Não | `DEFAULT 'Controle Corporativo de Despesas'` (API valida 2 a 80 caracteres) |
| `icone_tipo` | `varchar(20)` | Não | `DEFAULT 'preset'` (`'preset'` ou `'upload'`) |
| `icone_preset` | `varchar(32)` | Não | `DEFAULT 'cifrao'` (validado contra lista branca de 10 ícones) |
| `icone_imagem` | `text` | Sim | Data URL (`data:image/(png|jpeg|webp);base64,...`, até 220.000 chars) |
| `atualizado_em` | `timestamptz` | Não | `DEFAULT now()` |

---

## 3. Regras de Acesso (Modelo de Defesa em Profundidade)

O controle de acesso do BudgetControl opera em **duas camadas complementares**:

### 3.1 Camada 1 — Banco de Dados (Row Level Security / Supabase)
Definida em [`DB scripts/security_hardening_rls.sql`](../DB%20scripts/security_hardening_rls.sql), [`DB scripts/migration_otp_conta_ratelimit.sql`](../DB%20scripts/migration_otp_conta_ratelimit.sql) e [`DB scripts/migration_runtime_least_privilege.sql`](../DB%20scripts/migration_runtime_least_privilege.sql):

- **RLS habilitado (`ENABLE ROW LEVEL SECURITY`) em todas as 13 tabelas** do schema `public`:
  `usuarios`, `tokens_recuperacao_senha`, `verificacoes_conta_otp`, `rate_limits`, `despesas`, `despesas_auditoria`, `setores`, `fornecedores`, `rubricas`, `orcamentos_setores`, `orcamentos_anuais`, `orcamentos_mensais`, `configuracoes_empresa`.
- **Negação por padrão (Deny-All) na API pública do Supabase:** nenhuma política `CREATE POLICY` é concedida às roles `anon` ou `authenticated` do PostgREST.
- **Role de runtime:** `budgetcontrol_app` é `NOLOGIN`, sem `BYPASSRLS`, sem superuser e sem privilégios de DDL. Recebe somente as operações de tabela usadas pelo backend e políticas RLS internas para o modelo compartilhado do aplicativo.
- **Login de aplicação:** uma role LOGIN dedicada, provisionada pelo administrador do banco, deve ser membro de `budgetcontrol_app`. A credencial permanece em secret manager. O usuário de runtime não deve ser proprietário das tabelas, superuser ou role com `BYPASSRLS`.
- **Verificação sem alteração:** `database.py` usa apenas consultas `SELECT ... LIMIT 0` para conferir schema e leitura. Estruturas faltantes devem ser corrigidas por migração administrativa antes do deploy.

### 3.2 Camada 2 — Aplicação (RBAC + Permissões Granulares)

Perfis existentes em `usuarios.tipo`:
- **`admin`:** recebe automaticamente `True` em todas as 8 permissões granulares + acesso exclusivo a rotas `@admin_required`.
- **`usuario`:** possui permissões configuráveis armazenadas em `usuarios.permissoes` (`jsonb`) e normalizadas por `database.normalizar_permissoes()`.

#### Catálogo das 8 Permissões Granulares (`PERMISSOES_PADRAO_USUARIO`)

| Chave | Padrão (`usuario`) | Escopo Controlado |
|---|---|---|
| `despesas_criar` | `true` | `POST /api/despesas` |
| `despesas_editar` | `true` | `PUT /api/despesas/<id>` |
| `despesas_excluir` | `false` | `DELETE /api/despesas/<id>` |
| `setores_gerenciar` | `false` | `POST/PUT/DELETE /api/setores` |
| `fornecedores_gerenciar` | `false` | `POST/PUT/DELETE /api/fornecedores` |
| `categorias_gerenciar` | `false` | `POST/PUT/DELETE /api/categorias` |
| `orcamentos_editar` | `false` | `POST /api/orcamentos-setor` |
| `relatorios_exportar` | `true` | `GET /api/exportar-pdf`, `/api/exportar-csv`, `/api/orcamentos-setor/resumo/exportar-*` |

#### Matriz de Acesso por Tabela e Operação

| Tabela | `anon` (PostgREST) | `usuario` (autenticado) | `admin` |
|---|---|---|---|
| `despesas` | Bloqueado (RLS) | `SELECT` sempre; `INSERT`/`UPDATE`/`DELETE` conforme `despesas_*` | Total (inclui `limpar-todas`) |
| `despesas_auditoria` | Bloqueado (RLS) | Apenas via trigger (sem rota direta) | Apenas via trigger (sem rota direta) |
| `setores` | Bloqueado (RLS) | `SELECT` sempre; escrita se `setores_gerenciar` | Total |
| `fornecedores` | Bloqueado (RLS) | `SELECT` sempre; escrita se `fornecedores_gerenciar` | Total |
| `rubricas` | Bloqueado (RLS) | `SELECT` sempre; escrita se `categorias_gerenciar` | Total |
| `orcamentos_setores` | Bloqueado (RLS) | `SELECT` sempre; escrita se `orcamentos_editar` | Total |
| `orcamentos_anuais` / `mensais` | Bloqueado (RLS) | Leitura/vínculo interno via backend | Leitura/vínculo interno via backend |
| `usuarios` | Bloqueado (RLS) | Própria senha (`/api/trocar-senha`) e própria conta (`/api/minha-conta/*`) | CRUD completo (com travas do último admin) |
| `verificacoes_conta_otp` | Bloqueado (RLS) | Fluxos OTP de reset, confirmação inicial e troca de e-mail | Disparo de OTP para terceiros |
| `rate_limits` | Bloqueado (RLS) | Controle interno exclusivo do backend | Controle interno exclusivo do backend |
| `tokens_recuperacao_senha` | Bloqueado (RLS) | Legado (somente invalidação em trocas de senha) | Legado |
| `configuracoes_empresa` | Bloqueado (RLS) | Leitura (via templates e `GET /api/configuracao-empresa`) | Leitura, edição (`PUT`) e restauração (`DELETE`) |

### 3.3 Travas de Integridade e Governança
1. **Último Administrador:** proibido excluir, desativar (`ativo = false`) ou rebaixar (`tipo = 'usuario'`) o último administrador ativo.
2. **Auto-proteção:** um administrador não pode excluir ou desativar a própria conta.
3. **Integridade Referencial em Cadastros:** `excluir_setor`, `excluir_fornecedor` e `excluir_categoria` verificam vínculos antes de deletar, retornando erro amigável sem quebrar FKs.
4. **Revogação de Sessão:** alterações em `senha_hash`, `ativo`, `tipo` ou `permissoes` incrementam `session_version`, invalidando cookies ativos imediatamente.
