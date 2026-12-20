# Arquitetura e Dados — BudgetControl SaaS

> **Versão de referência:** v1.54  
> **Diretório de código-fonte:** `python sections/`  
> **Documentação Markdown:** `markdowns/`  
> **Scripts de banco de dados:** `DB scripts/`

---

## 1. Visão Geral do Sistema

O **BudgetControl SaaS** segue uma **arquitetura monolítica modular em camadas**, projetada para simplicidade operacional, baixa latência com banco gerenciado remoto (Supabase/PostgreSQL) e deploy direto via WSGI (Gunicorn / Render).

```mermaid
flowchart LR
    Browser["Navegador (HTML5 / CSS3 / Vanilla JS)"] -->|HTTP / JSON / Form| Flask["Servidor Web & API (app.py / Flask + Gunicorn)"]
    CLI["CLIs Locais (main.py / reset_senha.py)"] --> DB_Layer
    Flask --> Auth["Flask-Login + RBAC + CSRF + reCAPTCHA v2 + Rate Limit (Redis/PG/Mem)"]
    Auth --> DB_Layer["Camada de Dados (database.py / psycopg2 Pool)"]
    Flask --> SupaAuth["Supabase Auth REST API (OTP 6 dígitos)"]
    Flask --> Recaptcha["Google reCAPTCHA v2 siteverify"]
    Flask --> Report["Motor PDF (report.py + pdf_fonts.py / ReportLab)"]
    Flask --> SMTP["Notificações e Alertas SMTP (smtplib / STARTTLS ou SSL)"]
    DB_Layer -->|TLS sslmode=require| PG[("PostgreSQL / Supabase")]
    Report --> Export["Exportações/ (.pdf)"]
```

---

## 2. Stack Tecnológica

| Camada | Tecnologias | Papel |
|---|---|---|
| **Runtime & Linguagem** | Python 3.10+ | Backend web, acesso a dados, geração de relatórios e CLIs |
| **Web & WSGI** | Flask `>= 3.0`, Gunicorn `>= 21.0` | Roteamento HTTP, templates Jinja2, API REST e servidor de produção |
| **Autenticação & Cripto** | Flask-Login `>= 0.6`, `bcrypt >= 4.0`, `secrets`, `hashlib`/`hmac`, Supabase Auth REST API, Google reCAPTCHA v2 | Sessões seguras, hash de senhas (cost 12), desafios OTP 6 dígitos e proteção anti-bot |
| **Banco de Dados** | PostgreSQL (Supabase), `psycopg2-binary >= 2.9`, Redis opcional (`redis`) | Persistência relacional, pool thread-safe (`ThreadedConnectionPool`), triggers e rate limiting distribuído |
| **Configuração** | `python-dotenv >= 1.0` (`config.py`) | Carregamento e validação fail-fast de variáveis de ambiente |
| **Relatórios & Docs** | ReportLab `>= 4.0`, `csv` (stdlib) | Geração de PDFs formatados com *Google Sans* e exportação CSV |
| **Frontend** | HTML5, CSS3 (`static/css/style.css`), JavaScript Vanilla | SPA-like dashboard via `fetch`, modais (incluindo Minha Conta) e ordenação client-side |
| **Bibliotecas JS** | SweetAlert2, `html2canvas` (hospedados localmente) | Diálogos/alertas corporativos e exportação de imagem PNG |

---

## 3. Estrutura de Módulos

```text
Budget_Control/
├── DB scripts/
│   ├── migrationwithupdates.sql       # Constraints, índices, FK e trigger de auditoria
│   ├── add_usuarios.sql               # Tabelas usuarios e tokens_recuperacao_senha + admin inicial
│   ├── security_hardening_rls.sql     # RLS nas tabelas base e session_version
│   ├── migration_otp_conta_ratelimit.sql # Colunas telefone/email_confirmado/supabase_auth_id + verificacoes_conta_otp e rate_limits (RLS)
│   ├── migration_runtime_least_privilege.sql # Schema explícito, role de runtime sem DDL/BYPASSRLS e políticas internas
│   ├── inserts.sql / teste.sql        # Carga e testes SQL
│   └── rollbacksec.sql                # Reversão de migrações
├── Exportações/                       # PDFs gerados em tempo de execução
├── Logs/                              # Logs gerados por main.py e security.log
├── markdowns/                         # Documentação técnica e de produto (9 arquivos .md)
└── python sections/
    ├── config.py                      # Leitura de .env, constantes e validação obrigatória
    ├── database.py                    # Pool fork-safe, queries SQL, regras de negócio, auth/RBAC, OTP, rate_limits e identidade da empresa
    ├── app.py                         # Aplicação Flask, middlewares de segurança, reCAPTCHA v2, Supabase Auth OTP, rotas web e API REST
    ├── report.py                      # Geração de PDFs (resumo, detalhado e resumo por setor)
    ├── pdf_fonts.py                   # Registro da fonte Google Sans no ReportLab
    ├── main.py                        # CLI para geração de relatórios PDF
    ├── reset_senha.py                 # CLI para redefinição emergencial de senha
    ├── gerar_documentacao.py          # Gerador de documentação DOCX/PDF
    ├── static/                        # CSS modular (paleta #d9642b) e JS modular (js/app/ incluindo empresa.js e conta.js + libs locais)
    ├── templates/                     # index.html, login.html, redefinir_senha.html + layouts/, partials/ e modals/ (incluindo minha_conta.html)
    └── fonts/                         # GoogleSans-Regular.ttf, GoogleSans-Bold.ttf
```

---

## 4. Ciclo de Requisições (Request Lifecycle)

```mermaid
sequenceDiagram
    participant C as Cliente (Browser)
    participant B as app.py (before_request)
    participant A as Flask-Login / Decorators
    participant H as Handler de Rota
    participant D as database.py (Pool)
    participant P as PostgreSQL (Supabase)

    C->>B: HTTP Request (GET/POST/PUT/DELETE)
    B->>B: Valida HTTPS, CORS, Origin/Referer e CSRF + Rate Limit API
    B->>A: load_user(id:session_version) (USER_CACHE_TTL, padrão 0 -> DB)
    A->>A: @login_required / @admin_required / tem_permissao()
    A->>H: Executa lógica, reCAPTCHA v2 / OTP e valida payload
    H->>D: Chama função de domínio
    D->>D: _obter_pool() (por PID) + _preparar_conexao()
    D->>P: SQL parametrizado (%s) via TLS
    P-->>D: Resultado / Trigger auditoria
    D-->>H: Dados formatados (dict/list)
    H-->>C: Resposta + after_request (Security Headers, CSP escopada & Cache-Control)
```

### Detalhes do Ciclo
1. **`before_request` (`_proteger_csrf_e_rate_limit_api`):** para `POST`, `PUT`, `DELETE` e `PATCH`, compara `Origin` ou `Referer` contra `request.host` (ou `ALLOWED_ORIGINS`) e valida o token CSRF de sessão (`X-CSRF-Token` ou `_csrf_token`) via `hmac.compare_digest`.
2. **Autenticação e Sessão:** `Flask-Login` invoca `load_user(session_id)` validando `id` e `session_version`, com cache opcional configurável por `USER_CACHE_TTL` (padrão `0` em produção para consistência imediata entre workers Gunicorn, invalidado via `invalidar_cache_usuario`). O logout incrementa `session_version` para revogar sessões da conta em todos os workers.
3. **Context Processor:** `_injetar_csrf_templates()` injeta `csrf_token()`, `empresa_config`, `recaptcha_habilitado` e `recaptcha_site_key` nos templates Jinja2.
4. **Autorização:** rotas protegem acesso via `@login_required`, `@admin_required` e verificações explícitas `current_user.tem_permissao("<chave>")`.
5. **Camada de Dados:** `database.py` obtém conexão via `get_db_connection()` (autocommit habilitado por padrão para reduzir roundtrips remotos em leituras; `_get_db_transaction()` abre transação explícita para alterações compostas, inclusive consumo de tokens de senha e invalidação de desafios).
6. **`after_request` (`_aplicar_headers_seguranca`):** injeta cabeçalhos de segurança (`CSP` escopada para reCAPTCHA apenas em `/login` e `/esqueci-senha`, `HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) e define `Cache-Control`.

---

## 5. Modelo de Dados (PostgreSQL / Supabase)

```mermaid
erDiagram
    orcamentos_anuais ||--o{ orcamentos_mensais : possui
    orcamentos_mensais ||--o{ despesas : vincula
    setores ||--o{ despesas : "setor_id (responsavel)"
    setores ||--o{ despesas : "setor_destino_id (destino)"
    setores ||--o{ orcamentos_setores : define_teto
    fornecedores ||--o{ despesas : fornece
    rubricas ||--o{ despesas : classifica
    despesas ||--o{ despesas_auditoria : audita
    usuarios ||--o{ tokens_recuperacao_senha : solicita_legado
    usuarios ||--o{ verificacoes_conta_otp : verifica_otp
```

### Tabelas Principais e Restrições (13 Tabelas)
- **`despesas`:** lançamentos financeiros (`descricao`, `valor >= 0`, `data_compra`, `destino varchar(500)`, `rubrica_id NOT NULL`, `setor_id NOT NULL`, `setor_destino_id`, `fornecedor_id`, `orcamento_mensal_id`).
- **`setores`:** departamentos/centros de custo (`nome`, `descricao`, `realiza_compras boolean NOT NULL DEFAULT true`).
- **`fornecedores`:** parceiros comerciais (`nome`, `descricao`).
- **`rubricas`:** categorias de despesa (`nome`, `descricao`).
- **`orcamentos_setores`:** tetos mensais por setor (`setor_id`, `ano`, `mes 1..12`, `valor`), com unicidade `UNIQUE(setor_id, ano, mes)`.
- **`orcamentos_anuais` / `orcamentos_mensais`:** estrutura de orçamento consolidado anual/mensal (`uq_orcamento_mensal_anual_mes`, checks `valor >= 0`).
- **`despesas_auditoria`:** log preenchido automaticamente pela trigger `trg_despesas_auditoria` (`fn_auditar_despesa`) em `AFTER INSERT OR UPDATE OR DELETE`, armazenando `dados_anteriores` e `dados_novos` em `jsonb`.
- **`usuarios`:** `username UNIQUE`, `email` (índice único parcial case-insensitive `LOWER(email)`), `senha_hash` (bcrypt), `nome_completo`, `tipo IN ('admin', 'usuario')`, `ativo`, `permissoes jsonb`, `session_version`, `criado_em`, `ultimo_acesso`.
- **`tokens_recuperacao_senha`:** `usuario_id` (`ON DELETE CASCADE`), `token_hash varchar(64) UNIQUE` (SHA-256), `expira_em`, `usado_em`, `ip_solicitante`, `criado_em`.
- **`configuracoes_empresa`:** tabela singleton (`id = 1`) com `nome_empresa`, `icone_tipo`, `icone_preset`, `icone_imagem` (Data URL) e `atualizado_em`.

### Evolução Idempotente de Schema
As migrações em `DB scripts/` são responsáveis por alterar o schema. `database.py` verifica em modo somente leitura, uma vez por worker, se as colunas/tabelas necessárias existem e se a role tem leitura. A role de runtime não executa DDL. Aplique as migrações antes de iniciar a versão correspondente do aplicativo.

---

## 6. Regras de Dependência entre Camadas

O grafo de imports **deve permanecer estritamente acíclico e unidirecional**:

```text
app.py ──────────┬──▶ database.py ──▶ config.py
                 ├──▶ report.py ────┬──▶ config.py
                 │                  └──▶ pdf_fonts.py
                 └──▶ config.py

main.py ─────────┬──▶ config.py
                 ├──▶ database.py
                 └──▶ report.py

reset_senha.py ──▶ database.py ──▶ config.py
```

### Regras Obrigatórias
1. **`config.py`** não importa nenhum outro módulo do projeto.
2. **`database.py`** pode importar apenas `config.py` e bibliotecas externas/stdlib — **nunca** `app.py` ou `flask`.
3. **`report.py`** e **`pdf_fonts.py`** não acessam o banco diretamente; recebem dados já preparados e não importam `app.py`.
4. **SQL existe exclusivamente em `database.py`** (e scripts em `DB scripts/`). Rotas em `app.py` nunca executam queries SQL diretamente.
5. **Templates HTML** não contêm segredos nem lógica SQL; comunicam-se com o backend apenas via rotas Flask/API REST.

---

## 7. Segurança

| Vetor / Requisito | Controle Implementado |
|---|---|
| **Senhas** | Hash `bcrypt` (cost 12); mínimo de 8 caracteres; dummy hash constante (`_DUMMY_BCRYPT_HASH`) para mitigar enumeração via *Timing Attack*. |
| **Força Bruta, Flood e Monitoramento** | `ProxyFix` (`TRUSTED_PROXY_COUNT=0` por padrão e habilitação somente com cadeia de proxies verificada e origin protegido) contra spoof dos cabeçalhos forwarded. Limite de 10 anos por intervalo de relatório, timeout SQL local de 15s e máximo de 10.000 despesas detalhadas por resposta/exportação. Rate limiting com suporte opcional a **Redis** (`REDIS_URL`, script Lua atômico `INCR`/`EXPIRE`) e fallback automático em memória, `ThreadPoolExecutor(max_workers=2)` para SMTP, logger rotativo `Logs/security.log` e alerta assíncrono opcional via `SECURITY_ALERT_EMAIL`. |
| **Recuperação de Senha** | Token de 256 bits (`secrets.token_urlsafe(32)`), persistido apenas como hash **SHA-256**, uso único, expiração padrão de 30 min, resposta genérica anti-enumeração, `APP_BASE_URL` obrigatória em produção (contra Host Header Injection) e supressão de token nos logs fora de `FLASK_DEBUG`. |
| **Sessões e HTTPS** | `FORCE_HTTPS=1` (redirecionamento `301` em produção), `SECRET_KEY` obrigatória (>= 32 chars), cookies `SESSION_COOKIE_*` e `REMEMBER_COOKIE_*` com `HttpOnly`, `SameSite="Lax"`, `Secure=True`, rotação de `_csrf_token` + `session.clear()` no login, `/logout` restrito a `POST`, incremento de `session_version` no logout para revogar todas as sessões da conta e `USER_CACHE_TTL=0`. |
| **CSRF e CORS** | Token CSRF por sessão (`_csrf_token` / `X-CSRF-Token` automático no `fetch`) validado via `hmac.compare_digest` + validação estrita de `Origin` em `/api/*` (todos os métodos HTTP) contra mesma origem ou whitelist `ALLOWED_ORIGINS` (bloqueio `403`). |
| **Banco de Dados (RLS)** | Row Level Security nas 13 tabelas do domínio. `budgetcontrol_app` é uma role `NOLOGIN`, sem `BYPASSRLS` e sem DDL. O acesso do backend requer uma role LOGIN dedicada que seja membro dela. As roles públicas `anon` e `authenticated` não recebem políticas de acesso. |
| **Upload de Logo da Empresa** | Restrito a `@admin_required`, decodificação Base64 estrita (`validate=True`), limite de `160 KB` reais e verificação de *magic bytes* (PNG, JPEG, WebP) em `_validar_imagem_logo_data_url`. |
| **Open Redirect & Path Traversal** | `_url_redirecionamento_segura` bloqueia `next` externo; `/fonts/<arquivo>` restringe whitelist de extensões de fonte (`.ttf`, `.otf`, `.woff`, `.woff2`); `MAX_CONTENT_LENGTH` limita payloads (2 MB padrão). |
| **SQL Injection** | 100% das queries em `database.py` utilizam placeholders parametrizados (`%s`) do `psycopg2`. |
| **XSS / XML / CSV Injection** | CSP estrita sem `'unsafe-inline'` em scripts (`script-src 'self'`), zero `onclick` inline (delegação `addEventListener`), escape Jinja2/`escapeHtml`, `html.escape` em e-mails, `_esc` no ReportLab e `_sanitizar_celula_csv` em CSV. |
| **Headers HTTP & Erros** | `Content-Security-Policy` (`script-src 'self'`), `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `X-Permitted-Cross-Domain-Policies: none` e handlers globais `400`/`403`/`404`/`405`/`413`/`500` sem stack trace. |
| **Autorização (RBAC)** | `@admin_required` para gestão de usuários, identidade da empresa e ações críticas; 8 permissões granulares em `jsonb` normalizadas por `normalizar_permissoes()`. |

---

## 8. Tratamento de Falhas, Resiliência e Operação

### 8.1 Pool de Conexões Fork-Safe e Health-Check
- **Isolamento por PID (`_pool_pid`):** no Gunicorn (múltiplos workers após `fork()`), cada processo cria seu próprio `ThreadedConnectionPool(minconn=1, maxconn=10, sslmode="require")` sob demanda, evitando corrupção de sockets TLS e deadlocks.
- **Keepalives TCP:** `keepalives=1`, `keepalives_idle=20`, `keepalives_interval=10`, `keepalives_count=3`.
- **Health-Check transparente (`_preparar_conexao`):** conexões ociosas por `≥ 15s` executam `SELECT 1;` antes de serem entregues; em caso de queda pelo NAT do Render/Supabase, a conexão é descartada (`putconn(conn, close=True)`) e substituída automaticamente.
- **Pré-aquecimento assíncrono (`preaquecer_pool_async`):** daemon thread aquece o handshake TCP/TLS quando a tela `/login` é acessada.

### 8.2 Fail-Fast e Degradação Graciosa
- **Variáveis obrigatórias (`config.py`):** ausência de `DB_HOST`, `DB_NAME`, `DB_USER` ou `DB_PASSWORD` encerra a inicialização com mensagem explícita (`sys.exit(1)`).
- **SMTP em desenvolvimento:** se `SMTP_HOST` não estiver definido, o link de recuperação de senha é impresso no log do servidor em vez de falhar a operação.
- **Bibliotecas JS locais com fallback:** `SweetAlert2` e `html2canvas` são servidos localmente em `static/js/` com fallback automático para CDN caso o asset local não carregue.
- **Respostas de erro da API:** erros de validação retornam HTTP `400` com `{"erro": "mensagem clara"}`; autorização retorna `403`; não encontrado `404`; exceções inesperadas são registradas via `logging` e retornam HTTP `500` genérico sem expor stack traces ao cliente.
