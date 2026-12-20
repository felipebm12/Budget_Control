# BudgetControl SaaS v1.54

Sistema corporativo completo de **Controle Orçamentário e Gestão de Despesas Empresariais** com backend em Python (PostgreSQL / Supabase), geração de relatórios em PDF com ReportLab, interface web responsiva com Flask e CLI via terminal.

---

## Funcionalidades

- **Dashboard Web Interativo e Responsivo**:
  - Interface corporativa com paleta baseada em `#d9642b`, cards de KPIs dinâmicos e tabelas responsivas.
  - Alternância instantânea entre **Visão Resumida** (consolidado mês a mês) e **Visão Detalhada** (lançamentos individuais com ações), preservando a posição de rolagem de cada visão.
  - Estrutura de frontend modularizada em CSS (`static/css/base/`, `layout/`, `components/`, `pages/`) e JavaScript Vanilla (`static/js/app/`).
- **Identidade da Empresa Personalizável (Exclusivo Administrador)**:
  - Modal **Identidade da Empresa** no menu *Administração* permitindo personalizar o **nome da empresa** e o **ícone/logo** (escolha entre 10 ícones predefinidos ou upload de imagem PNG/JPG/WebP redimensionada automaticamente).
  - Pré-visualização ao vivo do cabeçalho e sincronização automática com o cabeçalho principal, tela de login e tela de recuperação de senha, acompanhados da legenda *"Gestão empresarial de despesas"*.
  - Botão **Restaurar padrão** isolado como ação destrutiva com confirmação preventiva.
- **Menu Suspenso do Sistema (Ações Rápidas)**:
  - Header limpo e organizado com menu suspenso categorizado:
    - **Lançamentos & Cadastros**: *Nova Despesa*, *Setores*, *Fornecedores*, *Categorias* e *Orçamento por Setor*.
    - **Relatórios & Manutenção**: *Exportar PDF*, *Exportar CSV*, *Exportar Imagem (PNG)* e *Trocar Senha*.
    - **Administração**: *Usuários* e *Identidade da Empresa*.
    - **Zona de Perigo**: *Limpar Despesas* (isolado por divisor visual dedicado).
  - Fechamento ao clicar fora, selecionar um item ou pressionar `Esc`.
- **Filtro Dinâmico por Intervalo de Datas**:
  - Seleção livre do período desejado nos campos **Data inicial** e **Data final** (com rótulos sempre visíveis acima dos campos).
  - **Atalhos rápidos de navegação** (com indicação de seleção além da cor via marcador visual e `aria-pressed`):
    - `Este Mês` *(selecionado por padrão)*
    - `Mês Anterior`
    - `Este Ano`
    - `Ano Anterior`
    - `Todo o Período`
  - **Gaveta Retrátil de Filtros Avançados**:
    - Filtros por **Setor**, **Setor de Destino**, **Fornecedor** e **Categoria** recolhidos em painel expansível com contador de filtros ativos e botão **Limpar Filtros**.
  - Busca textual instantânea na tabela detalhada (filtra em tempo real por descrição, setor, setor de destino, fornecedor, categoria, destino ou data).
- **Orçamento por Setor**:
  - Tabela dedicada `orcamentos_setores` com tetos definidos por setor, ano e mês.
  - Indicador de progresso em 3 etapas (*1. Selecionar Setor e Ano* -> *2. Definir Valores Mensais* -> *3. Conferir Resumo*).
  - Botão **Carregar** desativado com instrução clara enquanto nenhum setor estiver selecionado.
  - **Grade de 12 Meses**: edição rápida com salvamento automático ao sair do campo (`blur`) ou pressionar `Enter`.
  - **Opção "Aplicar para todos os meses"**: replica valores em tempo real e executa persistência atômica em lote.
  - **Resumo Comparativo por Setor**: aba visual com cards mostrando orçamento, gasto executado, saldo e status por setor, com exportação em PDF, CSV e PNG.
- **Gestão Completa de Setores, Fornecedores & Categorias**:
  - CRUD completo em modais dedicados com busca instantânea, preservação de rolagem/filtro após edições, estados vazios informativos com próximo passo e proteção visual/lógica contra exclusão de entidades com lançamentos vinculados.
  - Setores possuem a flag `Realiza Compras` para distinguir setores compradores de setores destinatários.
- **Cadastro & Edição de Despesas Empresariais**:
  - Formulários com validação inline explicativa junto a cada campo, campos limpos por padrão no novo lançamento e preservação da posição da lista + destaque suave da linha ao retornar de uma edição.
  - Registro discriminando: *Descrição*, *Valor*, *Data da Compra*, *Setor Responsável*, *Setor de Destino*, *Fornecedor*, *Categoria* e *Destino/Finalidade* (até 500 caracteres).
- **Cards Inteligentes na Visão Detalhada**:
  - Exibe quantidade de lançamentos, soma total, **Categoria Mais Custosa** e **Maior Lançamento**.
- **Ordenação Multicoluna da Grade**:
  - Controle de ordenação alinhado ao botão **Nova Despesa** (`40px` de altura) com dropdown de coluna, alternador **Crescente / Decrescente** e cabeçalhos clicáveis (`<th>`).
- **Exclusão e Limpeza de Despesas**:
  - Ações destrutivas separadas visualmente das ações rotineiras nas tabelas e no menu.
  - Confirmação via SweetAlert2 com posicionamento padronizado (`Cancelar` à esquerda, ação principal à direita).
- **Exportação em PDF, CSV e Imagem (PNG)**:
  - Geração de relatórios respeitando os filtros ativos; PDFs salvos na pasta `Exportações/` com timestamp e CSVs sanitizados contra *CSV Formula Injection*.
- **Status e Alertas Orçamentários**:
  - Indicadores visuais com texto explícito, badge e barra de progresso em 3 faixas:
    - **Dentro do orçamento**: consumo abaixo de 80% do teto definido.
    - **Perto do orçamento**: consumo entre 80% e 99%, sinalizando atenção preventiva.
    - **Acima do orçamento**: consumo em 100% ou superior (ou gasto sem orçamento definido).
- **Autenticação, Recuperação de Senha por E-mail & Segurança de Produção**:
  - Login com `Flask-Login`, `bcrypt` (cost 12), rotação de token CSRF no login, `/logout` restrito a `POST` com CSRF, proteção CSRF dupla (`Origin`/`Referer` + token), redirecionamento obrigatório HTTP -> HTTPS (`FORCE_HTTPS=1`), CORS estrito (`ALLOWED_ORIGINS`) e CSP estrita (`script-src 'self'`, zero scripts ou `onclick` inline).
  - **Rate Limiting Distribuído (Redis Opcional + Fallback em Memória):** suporta `REDIS_URL` com script Lua atômico (`INCR`/`EXPIRE`) para múltiplos workers/instâncias, com degradação graciosa para memória local.
  - **Monitoramento e Alertas:** log rotativo `Logs/security.log` registrando falhas de login, bloqueios de rate limit, violações CSRF/CORS e acessos `403`, com alerta assíncrono opcional por e-mail (`SECURITY_ALERT_EMAIL`).
  - **Validação de Upload (Magic Bytes):** logos enviados passam por decodificação Base64 estrita, limite de 160 KB e validação de assinatura binária real (PNG, JPEG, WebP).
  - **Recuperação de Senha via Magic Link (`/esqueci-senha` e `/redefinir-senha/<token>`)**: indicador de progresso em 3 etapas, token de uso único armazenado como hash **SHA-256** em `tokens_recuperacao_senha`, validação inline e envio assíncrono via **SMTP**.
  - Modal de **Troca de Senha** e script CLI `reset_senha.py` para redefinição emergencial pelo terminal.
- **Gestão de Usuários e Permissões Granulares (Painel do Administrador)**:
  - CRUD completo de usuários (`@admin_required`), configuração das **8 permissões granulares** (`jsonb`), disparo de Magic Link ou redefinição manual de senha, travas de proteção do último administrador e explicação acessível em botões bloqueados.
- **CLI via Terminal e CI Automatizado**:
  - Script autônomo `main.py` para geração de relatórios PDF pelo console.
  - Suíte automatizada de 16 testes de segurança (`tests/test_security.py`) executada no GitHub Actions (`.github/workflows/ci.yml`).

---

## Estrutura do Projeto

```text
Budget_Control/
├── .env.example                   # Modelo de variáveis de ambiente (segredos vs. configs públicas)
├── .github/workflows/
│   └── ci.yml                     # Pipeline CI (checagem de .env, py_compile e testes de segurança)
├── DB scripts/
│   ├── add_usuarios.sql           # Migração de usuários, e-mail, permissões e tokens de recuperação
│   ├── inserts.sql
│   ├── migrationwithupdates.sql   # Tabelas base, constraints e triggers
│   ├── migration_otp_conta_ratelimit.sql # OTP, telefone, conta e rate limits
│   ├── migration_runtime_least_privilege.sql # Role interna e grants de runtime
│   ├── rollbacksec.sql            # Script de reversão
│   ├── security_hardening_rls.sql # Ativação de Row Level Security (RLS) nas 11 tabelas
│   └── teste.sql
├── Documentation/
│   ├── BudgetControl_Documentacao_Sistema_v1.00.docx
│   └── BudgetControl_Documentacao_Sistema_v1.00.pdf
├── Exportações/                   # PDFs gerados pelo sistema (ignorado no Git)
├── Logs/                          # Logs operacionais e Logs/security.log (ignorado no Git)
├── markdowns/                     # Documentação técnica e de produto em Markdown
│   ├── AI-AGENTS.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE-SCHEMA.md
│   ├── DESIGN-SYSTEM.md
│   ├── IMPLEMENTATION-PLAN.md
│   ├── Product Requirements.md
│   ├── README.md
│   ├── TRD.md
│   └── USER-FLOW.md
├── tests/
│   └── test_security.py           # Suíte automatizada de 16 testes de segurança defensiva
└── python sections/
    ├── .env                       # Credenciais do banco e SMTP (ignorado no Git)
    ├── config.py                  # Leitura de variáveis de ambiente (Banco, Flask, Segurança, Redis, SMTP)
    ├── database.py                # Camada de dados, SQL, usuários, tokens, upload seguro e identidade
    ├── gerar_documentacao.py      # Gerador automatizado de documentação (PDF e DOCX)
    ├── pdf_fonts.py               # Registro de fontes Google Sans para ReportLab
    ├── report.py                  # Geração de PDFs com ReportLab (resumido, detalhado e setores)
    ├── app.py                     # Servidor Web, Autenticação, Segurança HTTP, SMTP e API REST (Flask)
    ├── main.py                    # Script CLI para terminal
    ├── reset_senha.py             # CLI para redefinição emergencial de senhas
    ├── requirements.txt           # Dependências Python
    ├── static/
    │   ├── css/                   # style.css + base/, layout/, components/, pages/auth.css
    │   └── js/                    # app/ (11 módulos Vanilla JS, incluindo auth.js e empresa.js) + libs locais
    └── templates/
        ├── layouts/base.html
        ├── partials/              # header, empresa_icone, filtros, kpis, tabelas, footer
        ├── modals/                # despesa_nova/editar, entidades, orcamento, usuarios, identidade_empresa
        ├── index.html             # Interface Web do Dashboard
        ├── login.html             # Tela de Login Responsiva
        └── redefinir_senha.html   # Fluxo de Solicitação e Redefinição de Senha por Token
```

---

## Modelo de Dados (PostgreSQL / Supabase)

O banco possui **11 tabelas** no schema `public` (todas com Row Level Security habilitado):

- `orcamentos_anuais`, `orcamentos_mensais`, `despesas`, `despesas_auditoria`
- `setores`, `fornecedores`, `rubricas`, `orcamentos_setores`
- `usuarios`, `tokens_recuperacao_senha`
- `configuracoes_empresa` (singleton `id = 1` armazenando `nome_empresa`, `icone_tipo`, `icone_preset` e `icone_imagem`)

Consulte o diagrama completo e o dicionário de colunas em [`DATABASE-SCHEMA.md`](./DATABASE-SCHEMA.md).

---

## Pré-requisitos

- **Python** 3.10 ou superior
- Instância PostgreSQL no [Supabase](https://supabase.com) (ou servidor local)
- Dependências instaladas via `requirements.txt`
- *(Opcional em produção multi-instância)* Redis via `REDIS_URL` para rate limiting distribuído

---

## Instalação e Execução

### 1. Clonar o repositório
```bash
git clone https://github.com/felipebm12/Budget_Control.git
cd "Budget_Control/python sections"
```

### 2. Criar e ativar o ambiente virtual
```bash
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate
```

### 3. Instalar dependências
```bash
pip install -r requirements.txt
```

### 4. Configurar `.env`
Copie [`.env.example`](../.env.example) para `.env` na raiz do projeto (ou em `python sections/.env`) e preencha os valores reais:
- **Segredos de servidor:** `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `SECRET_KEY` (mínimo 32 caracteres em produção), `SMTP_*`.
- **Role de banco em produção:** `DB_USER` deve ser um login dedicado membro de `budgetcontrol_app`. O login e a senha são provisionados no provedor e mantidos no secret manager. Não use `postgres` ou role com `BYPASSRLS` no runtime.
- **Supabase Auth (OTP de 6 dígitos):** `SUPABASE_URL`, `SUPABASE_ANON_KEY` (ou `SUPABASE_PUBLISHABLE_KEY`), `SUPABASE_SERVICE_ROLE_KEY` (ou `SUPABASE_SECRET_KEY`).
- **Google reCAPTCHA v2 Checkbox:** `RECAPTCHA_ENABLED`, `RECAPTCHA_SITE_KEY`, `RECAPTCHA_SECRET_KEY`.
- **Segurança e produção:** `FLASK_DEBUG=0`, `FORCE_HTTPS=1`, `SESSION_COOKIE_SECURE=1`, `APP_BASE_URL`, `ALLOWED_ORIGINS`, `MAX_CONTENT_LENGTH`, `SECURITY_ALERT_EMAIL`, `REDIS_URL` (opcional), `RATE_LIMIT_PG_FALLBACK=1`.

### 5. Iniciar a Aplicação Web
```bash
python app.py
```
Acesse no navegador: [http://127.0.0.1:5000](http://127.0.0.1:5000)

### 6. Executar Testes de Segurança
A partir da raiz do repositório:
```bash
python -m unittest discover -s tests -v
```

---

## Rotas & API REST (Endpoints)

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/` | Dashboard principal |
| `GET/POST` | `/login` | Autenticação com Google reCAPTCHA v2, rate limit persistente e lockout progressivo |
| `GET/POST` | `/confirmar-cadastro` | Confirmação de e-mail via OTP de 6 dígitos no primeiro acesso de novos usuários |
| `POST` | `/confirmar-cadastro/reenviar` | Reenvio de código OTP de confirmação inicial (cooldown 60s) |
| `POST` | `/logout` | Encerramento da sessão autenticada (protegido por CSRF) |
| `GET/POST` | `/esqueci-senha` | Etapa 1: solicitação de código OTP de 6 dígitos (Supabase Auth + reCAPTCHA v2) |
| `GET/POST` | `/esqueci-senha/verificar` | Etapa 2: validação do código OTP de 6 dígitos |
| `POST` | `/esqueci-senha/reenviar` | Reenvio de código OTP de recuperação (cooldown 60s) |
| `GET/POST` | `/esqueci-senha/nova-senha` | Etapa 3: cadastro da nova senha após validação OTP |
| `GET/POST` | `/redefinir-senha/<token>` | Rota legada (redireciona para `/esqueci-senha`) |
| `POST` | `/api/validar-senha` | Valida força da senha via JSON e token CSRF. A senha não é enviada na URL |
| `POST` | `/api/trocar-senha` | Troca de senha pelo próprio usuário autenticado |
| `GET` | `/api/minha-conta` | Consulta dos dados da própria conta (e-mail e telefone) |
| `POST` | `/api/minha-conta/email/solicitar` | Solicitação de troca de e-mail com senha atual e envio de OTP ao novo e-mail |
| `POST` | `/api/minha-conta/email/confirmar` | Confirmação da troca de e-mail mediante código OTP de 6 dígitos |
| `PUT` | `/api/minha-conta/telefone` | Atualização do telefone do próprio usuário (com senha atual e aviso de segurança) |
| `GET` | `/api/configuracao-empresa` | Retorna nome e ícone configurados da empresa |
| `PUT/DELETE` | `/api/configuracao-empresa` | Atualiza ou restaura a identidade da empresa (`@admin_required`) |
| `GET/POST` | `/api/usuarios` | Listagem e cadastro de usuários com e-mail obrigatório (`@admin_required`) |
| `PUT/DELETE` | `/api/usuarios/<id>` | Edição de dados/e-mail/status e exclusão de usuário (`@admin_required`) |
| `PUT` | `/api/usuarios/<id>/permissoes` | Atualização de permissões granulares de um usuário (`@admin_required`) |
| `PUT` | `/api/usuarios/<id>/senha` | Redefinição manual de senha pelo administrador (`@admin_required`) |
| `POST` | `/api/usuarios/<id>/enviar-otp-reset` | Disparo de código OTP de 6 dígitos via Supabase Auth (`@admin_required`) |
| `GET` | `/api/dados` | Dados consolidados por mês com orçamentos e gastos |
| `GET/POST` | `/api/despesas` | Listagem filtrada e cadastro de nova despesa empresarial |
| `PUT/DELETE` | `/api/despesas/<id>` | Edição e exclusão de despesa individual |
| `DELETE` | `/api/despesas/limpar-todas` | Limpeza de todas as despesas (`@admin_required`) |
| `GET/POST` | `/api/setores` | Listagem e cadastro de setores |
| `PUT/DELETE` | `/api/setores/<id>` | Edição e exclusão de setor (protegida contra vínculos) |
| `GET/POST` | `/api/fornecedores` | Listagem e cadastro de fornecedores |
| `PUT/DELETE` | `/api/fornecedores/<id>` | Edição e exclusão de fornecedor (protegida contra vínculos) |
| `GET/POST` | `/api/categorias` | Listagem e cadastro de categorias (rubricas) |
| `PUT/DELETE` | `/api/categorias/<id>` | Edição e exclusão de categoria (protegida contra vínculos) |
| `GET` | `/api/orcamentos-setor?setor_id=X&ano=YYYY` | 12 meses de orçamento e gasto de um setor |
| `POST` | `/api/orcamentos-setor` | Salvar orçamento mensal (`aplicar_todos: true` para lote) |
| `GET` | `/api/orcamentos-setor/resumo?ano=YYYY` | Resumo anual comparativo de todos os setores |
| `GET` | `/api/orcamentos-setor/resumo/exportar-pdf` | Exportação em PDF do resumo anual por setor |
| `GET` | `/api/orcamentos-setor/resumo/exportar-csv` | Exportação em CSV do resumo anual por setor |
| `GET` | `/api/exportar-pdf` | Geração e download do relatório principal em PDF |
| `GET` | `/api/exportar-csv` | Geração e download dos lançamentos filtrados em CSV |

---

## Stack Tecnológica

| Camada | Tecnologias |
|---|---|
| **Linguagem** | Python 3.10+ |
| **Backend Web & Auth** | Flask, Flask-Login, Bcrypt, Gunicorn, Supabase Auth REST API (OTP), Google reCAPTCHA v2, SMTP (`smtplib` / `ssl`) |
| **Banco de Dados & Cache/RL** | PostgreSQL (Supabase) via `psycopg2` (ThreadedConnectionPool + `rate_limits`), Redis opcional (`redis`) |
| **Relatórios PDF & Docs** | ReportLab, python-docx |
| **Frontend** | HTML5 semântico, CSS3 Modular (`style.css`), JavaScript Vanilla (`addEventListener` / CSP estrita) |
| **Alertas & Capturas** | SweetAlert2, html2canvas |
| **Qualidade & CI** | `unittest` (`tests/test_security.py` — 21 testes), GitHub Actions (`.github/workflows/ci.yml`) |
