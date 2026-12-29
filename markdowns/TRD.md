# Technical Requirements Document (TRD) — BudgetControl SaaS

> **Produto:** BudgetControl SaaS  
> **Versão de referência:** v1.54  
> **Código-fonte:** `python sections/`  
> **Documentação:** `markdowns/`  
> **Migrações SQL:** `DB scripts/`  
> **Documentos complementares:** [`Product Requirements.md`](./Product%20Requirements.md) | [`ARCHITECTURE.md`](./ARCHITECTURE.md) | [`DATABASE-SCHEMA.md`](./DATABASE-SCHEMA.md) | [`USER-FLOW.md`](./USER-FLOW.md) | [`DESIGN-SYSTEM.md`](./DESIGN-SYSTEM.md)

---

## 1. Objetivo Técnico

Este documento formaliza os **requisitos técnicos, contratos de interface, configurações de ambiente, controles de segurança, limites operacionais e critérios de implantação** do **BudgetControl SaaS**, servindo como referência objetiva para engenharia, auditoria técnica e agentes de IA.

---

## 2. Stack e Dependências Fixadas

### 2.1 Runtime e Backend (`python sections/requirements.txt`)

| Componente | Versão / Faixa | Finalidade |
|---|---|---|
| **Python** | `>= 3.10` | Runtime da aplicação web, camada de dados e CLIs |
| **Flask** | `>= 3.1.0, < 4.0.0` | Framework web HTTP, templates Jinja2 e API REST |
| **Flask-Login** | `>= 0.6.3, < 1.0.0` | Gestão de sessão autenticada e controle de acesso |
| **Gunicorn** | `>= 23.0.0, < 24.0.0` | Servidor WSGI multi-worker para produção |
| **psycopg2-binary** | `>= 2.9.9, < 3.0.0` | Driver PostgreSQL e `ThreadedConnectionPool` |
| **bcrypt** | `>= 4.2.0, < 5.0.0` | Hash adaptativo de senhas (cost `12`) |
| **ReportLab** | `>= 4.2.0, < 5.0.0` | Motor de geração de relatórios PDF corporativos |
| **python-dotenv** | `>= 1.0.1, < 2.0.0` | Carregamento de variáveis de ambiente via `.env` |

### 2.2 Banco de Dados e Frontend

| Camada | Tecnologia | Observação Técnica |
|---|---|---|
| **Banco de Dados** | PostgreSQL (Supabase) | Conexão obrigatória via TLS (`sslmode="require"`), compatível com Session/Transaction Pooler |
| **Frontend** | HTML5 + CSS3 + JavaScript Vanilla | Sem frameworks SPA pesados; comunicação assíncrona via `fetch` com header `X-CSRF-Token` |
| **UI Auxiliar** | SweetAlert2 + `html2canvas` | Servidos localmente em `python sections/static/js/` (com fallback) |
| **Tipografia** | Google Sans (`Regular` / `Bold`) | Auto-hospedada em `python sections/fonts/` (Web e ReportLab) |

---

## 3. Variáveis de Ambiente e Configuração (`python sections/config.py`)

O módulo `config.py` aplica **validação fail-fast** na inicialização: a ausência de variáveis obrigatórias encerra o processo com código `1`.

### 3.1 Variáveis Obrigatórias

| Variável | Exemplo | Regra de Validação |
|---|---|---|
| `DB_HOST` | `aws-1-sa-east-1.pooler.supabase.com` | Obrigatória (fail-fast) |
| `DB_NAME` | `postgres` | Obrigatória (fail-fast) |
| `DB_USER` | `budgetcontrol_login` | Role LOGIN dedicada e membro de `budgetcontrol_app` em produção |
| `DB_PASSWORD` | `***` | Obrigatória (fail-fast) |
| `SECRET_KEY` | `<hex 64 chars>` | Obrigatória em produção (`FLASK_DEBUG=0`) com mínimo de **32 caracteres**. Em debug, gera chave efêmera caso omitida. |

### 3.2 Variáveis Opcionais / Operacionais

| Variável | Padrão | Descrição |
|---|---|---|
| `DB_PORT` | `5432` | Porta PostgreSQL (`6543` para Supabase Pooler) |
| `FLASK_DEBUG` | `0` | Modo desenvolvimento (`1`/`true`/`yes`) |
| `FLASK_PORT` | `5000` | Porta local ao executar `python app.py` |
| `SESSION_COOKIE_SECURE` | `1` (prod) / `0` (debug) | Restringe cookie de sessão a HTTPS |
| `TRUSTED_PROXY_COUNT` | `0` | Quantidade exata de hops confiáveis para `x_for`, `x_proto` e `x_host`. Configure valor maior que zero somente após confirmar a cadeia e bloquear o acesso direto ao origin |
| `USER_CACHE_TTL` | `0` | TTL em segundos do cache de `load_user` (`0` = desabilitado para consistência entre workers Gunicorn) |
| `APP_BASE_URL` | `""` | URL pública base (ex.: `https://app.seudominio.com`); usada para links externos e validação de `hostname` do reCAPTCHA |
| `RESET_TOKEN_EXPIRA_MINUTOS` | `30` | Validade legada de token de recuperação |
| `SUPABASE_URL` | `""` | URL do projeto Supabase (`https://<ref>.supabase.co`) para disparo/verificação OTP |
| `SUPABASE_ANON_KEY` *(ou `SUPABASE_PUBLISHABLE_KEY`)* | `""` | Chave pública da API Supabase Auth |
| `SUPABASE_SERVICE_ROLE_KEY` *(ou `SUPABASE_SECRET_KEY`)* | `""` | Chave privada server-side para provisionar/sincronizar usuários em `auth.users` (suporta `sb_secret_...` e JWT legado `service_role`) |
| `OTP_PROVIDER` | `auto` | Estratégia de envio OTP: `auto` (Supabase Auth com fallback SMTP ou SMTP direto), `supabase` (somente Supabase Auth) ou `smtp` (somente SMTP próprio) |
| `OTP_EXPIRA_MINUTOS` | `10` | Validade do código OTP de 6 dígitos (alinhar com `Email OTP Expiration = 600s` no Supabase) |
| `OTP_RESEND_COOLDOWN_SEGUNDOS` | `60` | Intervalo mínimo entre reenvios de código OTP |
| `OTP_MAX_TENTATIVAS` | `5` | Máximo de erros antes de invalidar o desafio OTP ativo |
| `RECAPTCHA_ENABLED` | auto | Ativa automaticamente se Site Key e Secret Key existirem; `1` exige chaves em produção (fail-fast) |
| `RECAPTCHA_SITE_KEY` / `RECAPTCHA_SECRET_KEY` | `""` | Chaves do Google reCAPTCHA v2 Checkbox ("Não sou um robô") |
| `RECAPTCHA_VERIFY_HOSTNAME` | `1` (prod) / `0` (debug) | Valida que o `hostname` retornado pelo Google corresponde ao domínio da aplicação |
| `RATE_LIMIT_PG_FALLBACK` | `1` | Habilita fallback persistente na tabela `public.rate_limits` quando `REDIS_URL` estiver vazio |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | `""` / `587` | Servidor SMTP para notificações de segurança (senha/telefone alterados) e alertas |
| `SMTP_USE_TLS` / `SMTP_USE_SSL` | `1` / `0` | Criptografia de transporte SMTP |

---

## 4. Especificação da API REST e Rotas Web

Todas as rotas `/api/*` retornam JSON (`application/json`), exceto os endpoints de exportação (`application/pdf` e `text/csv; charset=utf-8`). Erros padronizados seguem o formato `{"erro": "mensagem clara"}`. Respostas `429` incluem `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` e `X-RateLimit-Reset`.

### 4.1 Autenticação, OTP, Minha Conta e Assets

| Método | Rota | Acesso | Função |
|---|---|---|---|
| `GET` | `/` | `@login_required` | Renderiza o dashboard principal (`index.html`) |
| `GET`, `POST` | `/login` | Público | Autenticação de usuário com Google reCAPTCHA v2 Checkbox, rate limit persistente e lockout progressivo; redireciona novos usuários não confirmados para `/confirmar-cadastro` |
| `GET`, `POST` | `/confirmar-cadastro` | Sessão pendente | Confirmação de e-mail via OTP de 6 dígitos no primeiro acesso de novos usuários |
| `POST` | `/confirmar-cadastro/reenviar` | Sessão pendente | Reenvia código OTP de confirmação respeitando cooldown de 60s e cota em 15 min |
| `POST` | `/logout` | `@login_required` | Encerra a sessão atual e revoga todas as sessões da conta via `session_version` com POST protegido por CSRF. Se o banco falhar, encerra a sessão local e retorna `503` |
| `GET`, `POST` | `/esqueci-senha` | Público | Etapa 1: solicita código OTP de 6 dígitos via Supabase Auth (com reCAPTCHA v2 e anti-enumeração) |
| `GET`, `POST` | `/esqueci-senha/verificar` | Sessão OTP | Etapa 2: valida código OTP de 6 dígitos (máx. 5 tentativas) e emite `reset_token` temporário |
| `POST` | `/esqueci-senha/reenviar` | Sessão OTP | Reenvia código OTP de recuperação respeitando cooldown de 60s e cota em 15 min |
| `GET`, `POST` | `/esqueci-senha/nova-senha` | Sessão OTP verificada | Etapa 3: redefine senha (`>= 8` chars), incrementa `session_version` e envia aviso de segurança |
| `GET`, `POST` | `/redefinir-senha/<token>` | Público | Rota legada mantida como redirect (`302`) para `/esqueci-senha` |
| `POST` | `/api/validar-senha` | Público com CSRF | JSON: `senha`; validação de força sem incluir a senha na URL (rate limit: 30/min por IP) |
| `POST` | `/api/trocar-senha` | `@login_required` | Troca de senha do usuário autenticado (rate limit persistente + aviso de segurança) |
| `GET` | `/api/minha-conta` | `@login_required` | Retorna dados atuais da conta (`username`, `nome_completo`, `email`, `telefone`, `email_confirmado`) |
| `POST` | `/api/minha-conta/email/solicitar` | `@login_required` | Valida senha atual e envia OTP de 6 dígitos via Supabase Auth para o novo e-mail |
| `POST` | `/api/minha-conta/email/confirmar` | `@login_required` | Valida código OTP e atualiza o e-mail na conta local e no Supabase Auth |
| `PUT` | `/api/minha-conta/telefone` | `@login_required` | Valida senha atual, normaliza telefone (BR/E.164), salva e envia notificação de segurança |
| `GET` | `/favicon.ico` | Público | Serve ícone da aplicação (cache `7 dias, immutable`) |
| `GET` | `/fonts/<nome_arquivo>` | Público | Serve arquivos de fonte Google Sans com whitelist de extensão (cache `7 dias, immutable`) |

### 4.2 Gestão de Usuários (Exclusivo Administrador)

Todas exigem `@login_required` + `@admin_required`.

| Método | Rota | Descrição / Regras Técnicas |
|---|---|---|
| `GET` | `/api/usuarios` | Lista todos os usuários (sem expor `senha_hash`) |
| `POST` | `/api/usuarios` | Cria usuário (`username`, `email` único obrigatório, `senha >= 8`, `nome_completo`, `tipo`, `permissoes`, `email_confirmado=false`; rate limit persistente 15/5min) |
| `PUT` | `/api/usuarios/<id>` | Atualiza dados/status/tipo (bloqueia auto-bloqueio e remoção do último admin ativo; incrementa `session_version`) |
| `PUT` | `/api/usuarios/<id>/permissoes` | Atualiza objeto `jsonb` normalizado das 8 permissões granulares e incrementa `session_version` |
| `PUT` | `/api/usuarios/<id>/senha` | Redefinição manual de senha pelo admin (`>= 8` chars) + revogação de sessões ativas + aviso de segurança (rate limit 15/5min) |
| `POST` | `/api/usuarios/<id>/enviar-otp-reset` *(alias `/enviar-link-reset`)* | Dispara código OTP de 6 dígitos via Supabase Auth para o e-mail do usuário (rate limit persistente: 5/5min) |
| `DELETE` | `/api/usuarios/<id>` | Exclui usuário (bloqueia auto-exclusão e exclusão do último admin ativo; rate limit 15/5min) |
| `GET` | `/api/configuracao-empresa` | Retorna nome e ícone atuais da empresa (`@login_required`) |
| `PUT` | `/api/configuracao-empresa` | Atualiza nome (2–80 chars) e ícone (`preset` ou `upload` Data URL PNG/JPG/WebP <= 220 KB) (`@admin_required`; rate limit 10/5min) |
| `DELETE` | `/api/configuracao-empresa` | Restaura nome e ícone da empresa para o padrão do sistema (`@admin_required`; rate limit 10/5min) |

### 4.3 Dashboard, Despesas e Cadastros Auxiliares

| Método | Rota | Permissão Exigida | Parâmetros / Payload Principal |
|---|---|---|---|
| `GET` | `/api/listas-auxiliares` | Autenticado | Retorna `{anos, setores, fornecedores, categorias}` em uma chamada |
| `GET` | `/api/dados` | Autenticado | Query: `data_inicio`, `data_fim`, `setor_id`, `setor_destino_id`, `fornecedor_id`, `categoria_id`. Intervalo máximo de 10 anos e timeout SQL de 15s |
| `GET` | `/api/despesas` | Autenticado | Mesmos filtros de `/api/dados`. Intervalo máximo de 10 anos, timeout SQL de 15s e máximo de 10.000 resultados |
| `POST` | `/api/despesas` | `despesas_criar` | JSON: `descricao`, `valor` (`> 0` e `<= 999999999.99`), `data_compra`, `setor_id`, `fornecedor_id`, `categoria_id`, `destino` (`<= 500`), `setor_destino_id` |
| `PUT` | `/api/despesas/<id>` | `despesas_editar` | Mesmo payload de `POST /api/despesas` |
| `DELETE` | `/api/despesas/<id>` | `despesas_excluir` | Exclui lançamento individual (auditado por trigger) |
| `DELETE` | `/api/despesas/limpar-todas` | `@admin_required` | Remove todas as despesas da base (rate limit persistente: 3/15min) |
| `GET` | `/api/setores` | Autenticado | Lista setores com contagem de despesas, total gasto e `realiza_compras` |
| `POST` / `PUT` / `DELETE` | `/api/setores` e `/api/setores/<id>` | `setores_gerenciar` | CRUD de setores (`nome`, `descricao`, `realiza_compras`); exclusão bloqueada se houver vínculos |
| `GET` | `/api/fornecedores` | Autenticado | Lista fornecedores com totais vinculados |
| `POST` / `PUT` / `DELETE` | `/api/fornecedores` e `/api/fornecedores/<id>` | `fornecedores_gerenciar` | CRUD de fornecedores; exclusão bloqueada se houver vínculos |
| `GET` | `/api/categorias` *(alias `/api/rubricas`)* | Autenticado | Lista categorias/rubricas com totais vinculados |
| `POST` / `PUT` / `DELETE` | `/api/categorias` e `/api/categorias/<id>` | `categorias_gerenciar` | CRUD de categorias; exclusão bloqueada se houver vínculos |

### 4.4 Orçamentos por Setor e Exportações

| Método | Rota | Permissão Exigida | Descrição |
|---|---|---|---|
| `GET` | `/api/orcamentos-setor` | Autenticado | Query: `setor_id`, `ano`; retorna grade de 12 meses (orçado x gasto) |
| `POST` | `/api/orcamentos-setor` | `orcamentos_editar` | Salva 1 mês (`setor_id`, `ano`, `mes`, `valor >= 0`) ou os 12 meses atomicamente (`aplicar_todos: true`) |
| `GET` | `/api/orcamentos-setor/resumo` | Autenticado | Query: `ano`; comparativo anual consolidado de todos os setores |
| `GET` | `/api/orcamentos-setor/resumo/exportar-pdf` | `relatorios_exportar` | Exporta PDF do resumo anual por setor em memória com logo/nome centralizados no topo, KPIs e paginação (rate limit: 15/min) |
| `GET` | `/api/orcamentos-setor/resumo/exportar-csv` | `relatorios_exportar` | Exporta CSV do resumo anual por setor (rate limit: 15/min) |
| `GET` | `/api/exportar-pdf` | `relatorios_exportar` | Exporta PDF resumido ou detalhado em memória com logo/nome centralizados no topo, filtros ativos, KPIs e paginação. Intervalo máximo de 10 anos, timeout SQL de 15s e máximo de 10.000 despesas no modo detalhado (rate limit: 15/min) |
| `GET` | `/api/exportar-csv` | `relatorios_exportar` | Exporta CSV (`utf-8-sig`, separador `;`, anti CSV-Injection). Intervalo máximo de 10 anos, timeout SQL de 15s e máximo de 10.000 despesas (rate limit: 15/min) |

---

## 5. Requisitos de Segurança

### 5.1 Autenticação, OTP, reCAPTCHA e Sessão
- **Criptografia de senha:** `bcrypt` com `gensalt(rounds=12)`; política mínima de **8 caracteres**.
- **Anti-Timing Attack:** `_DUMMY_BCRYPT_HASH` avaliado quando o usuário não existe no login ou na recuperação de senha.
- **Google reCAPTCHA v2 Checkbox:** exigido em `/login` e `/esqueci-senha` quando configurado, com validação server-side fail-closed em `https://www.google.com/recaptcha/api/siteverify` e verificação de `hostname`.
- **OTP de 6 dígitos (híbrido Supabase Auth + SMTP):** conforme `OTP_PROVIDER` (`auto` por padrão), solicita e verifica códigos via API REST do Supabase Auth (`/auth/v1/otp` e `/auth/v1/verify`, com suporte a `sb_secret_...` apenas no header `apikey`) e, se indisponível ou em falha de entrega, realiza envio/fallback automático via servidor SMTP próprio (armazenando somente o HMAC-SHA256 em `verificacoes_conta_otp.otp_dev_hash`). Em todos os modos aplica controle de tentativas no banco (máx. 5 erros por código) e cooldown de 60s para reenvio.
- **Cookies de sessão:** `HttpOnly=True`, `SameSite="Lax"`, `Secure=True` em produção, expiração de **8 horas** (`PERMANENT_SESSION_LIFETIME`).
- **Revogação imediata:** `User.get_id()` codifica `"{id}:{session_version}"`. Alterações de senha, status, permissões e logout incrementam `session_version`, invalidando todas as sessões existentes da conta. O cache de usuário é desabilitado por padrão (`USER_CACHE_TTL=0`) para refletir a revogação entre workers Gunicorn. Se o banco falhar no logout, o navegador encerra sua sessão local e recebe `503`. As outras sessões só serão revogadas quando a escrita no banco puder ser concluída.
- **Redefinição de senha:** consumo de token OTP, invalidação de desafios pendentes, atualização do hash e incremento de `session_version` são agrupados em transação explícita, apesar de conexões de uso geral operarem em autocommit.

### 5.2 Proteção CSRF e Origem (`before_request`)
- Todas as mutações (`POST`, `PUT`, `DELETE`, `PATCH`) passam por duas validações simultâneas:
  1. **Same-Origin:** `Origin` ou `Referer` deve corresponder exatamente a `request.host` (ou `ALLOWED_ORIGINS`).
  2. **Token CSRF de Sessão:** header `X-CSRF-Token` ou campo de formulário `_csrf_token` validado via `hmac.compare_digest` contra `session["_csrf_token"]`.

### 5.3 Rate Limiting em 3 Camadas (Redis -> PostgreSQL -> Memória) e Lockout Progressivo
O motor `_avaliar_rate_limit()` opera em failover transparente:
1. **Redis (`REDIS_URL`):** script Lua atômico retornando `{contagem, ttl}`.
2. **PostgreSQL (`public.rate_limits`):** quando `REDIS_URL` não está configurado e `RATE_LIMIT_PG_FALLBACK=1`, rotas críticas de autenticação, OTP, Minha Conta e administração usam `INSERT ... ON CONFLICT DO UPDATE` atômico, garantindo consistência entre múltiplos workers Gunicorn.
3. **Memória local thread-safe:** fallback final com `threading.Lock` e teto `_RATE_LIMIT_MAX_KEYS = 5.000`.

Todas as respostas `429` retornam `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` e `X-RateLimit-Reset`. No `/login`, falhas consecutivas acumulam **lockout progressivo** em janela de 1 hora: **6 falhas -> 2 min**, **10 falhas -> 15 min**, **15+ falhas -> 60 min**.

| Escopo | Limite | Janela | Persistência sem Redis |
|---|---|---|---|
| Global `/api/*` (por usuário ou IP) | `120` reqs | `60s` | Memória |
| Login por IP / por `username` | `10` / `6` tentativas | `60s` | PostgreSQL |
| Lockout progressivo de login (IP / usuário) | `6` / `10` / `15+` falhas | `3600s` (2m / 15m / 60m) | PostgreSQL |
| Solicitar/reenviar OTP (`/esqueci-senha`, `/confirmar-cadastro`) | `5` por IP / `3` por conta + cooldown `60s` | `900s` | PostgreSQL |
| Verificar OTP (`/esqueci-senha/verificar`, `/confirmar-cadastro`) | `10` por IP / `5` erros por código | `900s` | PostgreSQL |
| Salvar nova senha (`/esqueci-senha/nova-senha`) | `8` reqs por IP | `900s` | PostgreSQL |
| `/api/trocar-senha` por usuário | `5` reqs | `60s` | PostgreSQL |
| `/api/minha-conta/email/solicitar` e `/confirmar` | `3` / `10` reqs por usuário | `900s` | PostgreSQL |
| `/api/minha-conta/telefone` | `5` reqs por usuário | `300s` | PostgreSQL |
| `/api/usuarios` (`POST`, `PUT /senha`, `DELETE`) | `15` reqs por admin | `300s` | PostgreSQL |
| `/api/usuarios/<id>/enviar-otp-reset` | `5` reqs por admin | `300s` | PostgreSQL |
| `DELETE /api/despesas/limpar-todas` | `3` reqs por admin | `900s` | PostgreSQL |
| `PUT/DELETE /api/configuracao-empresa` | `10` reqs por admin | `300s` | PostgreSQL |
| Endpoints de exportação PDF/CSV | `15` reqs | `60s` | Memória |

### 5.4 Cabeçalhos HTTP de Segurança, HTTPS e CORS (`before_request` / `after_request`)
- **HTTPS Obrigatório:** `FORCE_HTTPS=1` (padrão em produção) redireciona `http://` para `https://` (`301`) respeitando `ProxyFix`.
- **CORS Estrito:** `Origin` em `/api/*` é validado em todos os métodos HTTP contra mesma origem ou whitelist explícita `ALLOWED_ORIGINS` (bloqueio `403` para origens não autorizadas).
- `Content-Security-Policy`: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`. **Exclusivamente** nas rotas `/login` e `/esqueci-senha` quando `RECAPTCHA_ENABLED` está ativo, a CSP autoriza estritamente os domínios oficiais do Google reCAPTCHA (`https://www.google.com/recaptcha/`, `https://www.gstatic.com/recaptcha/`, `https://recaptcha.google.com/recaptcha/`), mantendo zero scripts inline e zero `onclick`.
- `Strict-Transport-Security`: `max-age=31536000; includeSubDomains` (ativo em produção sobre HTTPS)
- `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `X-Permitted-Cross-Domain-Policies: none`
- `Cache-Control`: `public, max-age=604800, immutable` para `/static/`, `/fonts/`, `/favicon.ico`; `no-store, no-cache, must-revalidate, max-age=0` + `Vary: Cookie` para `/api/` e páginas autenticadas/auth/OTP.

### 5.5 Sanitização, Upload Seguro e Monitoramento
- **SQL Injection:** 100% de queries parametrizadas com `%s` (`psycopg2`).
- **CSV Formula Injection:** `_sanitizar_celula_csv` prefixa com `'` valores iniciados por `=`, `+`, `-`, `@`, `\t`, `\r`.
- **XSS / XML Injection:** `html.escape` em e-mails HTML, escape automático Jinja2, `escapeHtml`/`escapeJsAttr` no JS e `_esc` em parágrafos ReportLab.
- **Open Redirect:** `_url_redirecionamento_segura` bloqueia `next` com `scheme`, `netloc` ou prefixo `//`.
- **Upload de Logo (Magic Bytes):** `_validar_imagem_logo_data_url` decodifica Base64 estrito, limita a `300 KB` reais e valida assinaturas binárias reais de PNG, JPEG e WebP.
- **Log de Segurança e Alertas:** `Logs/security.log` (`RotatingFileHandler`) registra falhas de login, lockouts, violações de reCAPTCHA, falhas/bloqueios OTP, CSRF/CORS e acessos `403`, com alerta assíncrono opcional via `SECURITY_ALERT_EMAIL` e notificações de segurança para senha e telefone alterados.
- **Tratamento Global de Erros:** handlers `400`, `403`, `404`, `405`, `413` e `500` retornam mensagens seguras sem stack traces.

---

## 6. Requisitos de Performance, Conexão e Resiliência

1. **Pool Fork-Safe (`database.py`):** `ThreadedConnectionPool(minconn=1, maxconn=10, sslmode="require")` recriado automaticamente se `os.getpid() != _pool_pid` (compatibilidade total com workers Gunicorn).
2. **Keepalives TCP:** `keepalives=1`, `keepalives_idle=20`, `keepalives_interval=10`, `keepalives_count=3`.
3. **Health-Check Transparente:** conexões ociosas por `>= 15s` executam `SELECT 1;` antes de uso; conexões mortas são fechadas e repostas sem erro para o cliente.
4. **Pré-aquecimento Assíncrono:** `preaquecer_pool_async()` aquece o handshake TCP/TLS ao carregar `/login`.
5. **Envio SMTP Não-Bloqueante:** `ThreadPoolExecutor(max_workers=2)` evita travamento de workers HTTP durante envio de notificações e alertas de segurança.
6. **Schema explícito:** `database.py` verifica as colunas e tabelas em modo somente leitura. Alterações de schema exigem migração administrativa antes do deploy.

---

## 7. Requisitos de Implantação (Deploy) e Operação

- **Comando de produção recomendado (Gunicorn):**
  ```bash
  gunicorn --chdir "python sections" --workers 2 --threads 4 --bind 0.0.0.0:$PORT app:app
  ```
- **Ordem de migração de banco em novo ambiente:**
  1. Criar tabelas base + aplicar `DB scripts/migrationwithupdates.sql`.
  2. Aplicar `DB scripts/add_usuarios.sql`.
  3. Aplicar `DB scripts/security_hardening_rls.sql`.
  4. Aplicar `DB scripts/migration_otp_conta_ratelimit.sql`.
  5. Aplicar `DB scripts/migration_runtime_least_privilege.sql` como role administrativa.
  6. Provisionar no provedor uma role LOGIN dedicada, sem superuser nem `BYPASSRLS`, e conceder a ela membership de `budgetcontrol_app`.
  7. Configurar `DB_USER` e `DB_PASSWORD` para essa role e verificar grants, RLS e políticas públicas antes de reiniciar o app.
  8. Criar/definir senha do administrador inicial via `python "python sections/reset_senha.py" --usuario admin`.
- **Observabilidade:** logs estruturados no `stdout` via módulo `logging` (`INFO` em produção, `DEBUG` em desenvolvimento) e logs de segurança rotativos em `Logs/security.log`.
- **Artefatos gerados em runtime:** PDFs exportados são gravados temporariamente/historicamente em `Exportações/` (ignorado pelo Git).

---

## 8. Critérios de Validação Técnica

Antes de qualquer release ou merge em `main` (automatizado em `.github/workflows/ci.yml`):
1. Compilação limpa sem erros de sintaxe: `python -m py_compile "python sections"/*.py` e `node --check "python sections/static/js/app/"*.js`.
2. Suíte automatizada de testes de segurança verde (21 testes): `python -m unittest discover -s tests -v`.
3. Zero imports circulares (respeito estrito ao grafo em [`ARCHITECTURE.md`](./ARCHITECTURE.md)).
4. Validação de RLS ativo em todas as 13 tabelas no Supabase (`rowsecurity = true`) e da role runtime sem `BYPASSRLS`/DDL.
5. Verificação de ausência de segredos ou arquivos `.env` no `git status` (usando `.env.example` como modelo).
