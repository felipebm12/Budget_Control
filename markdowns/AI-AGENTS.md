# Instruções para Agentes de IA — BudgetControl SaaS

> Este documento define o contrato operacional para agentes de IA que contribuem neste repositório. Leia-o integralmente antes de propor ou aplicar alterações.

---

## 1. Contexto do Projeto

- **Produto:** BudgetControl SaaS (v1.54) — Sistema corporativo de Controle Orçamentário e Gestão de Despesas Empresariais.
- **Stack:** Python 3.10+ (Flask, Flask-Login, Gunicorn, `psycopg2-binary`, `bcrypt`, ReportLab) + PostgreSQL/Supabase + Frontend HTML5/CSS3/Vanilla JS (`SweetAlert2` e `html2canvas`).
- **Atenção ao caminho de código:** todo o código-fonte Python, templates e assets estáticos residem na pasta **`python sections/`** (com espaço no nome — sempre coloque entre aspas em comandos shell, ex.: `"python sections/app.py"`). A documentação em Markdown reside em **`markdowns/`**.
- **Idioma padrão:** português brasileiro (`pt-BR`) para textos de interface, mensagens de erro, nomes de funções/variáveis de domínio, commits e documentação. Evitar emojis na documentação e na interface.

---

## 2. Fonte da Verdade (Hierarquia)

Em caso de dúvida sobre o comportamento atual ou esperado do sistema, consulte nesta ordem de prioridade:

1. **Código-fonte e Scripts SQL** (`python sections/*.py`, `python sections/static/css/style.css`, `python sections/templates/*.html`, `DB scripts/*.sql`) — verdade absoluta do que roda em produção.
2. **[`TRD.md`](./TRD.md)** — requisitos técnicos formais, variáveis de ambiente, contratos da API REST, rate limits e headers de segurança.
3. **[`DATABASE-SCHEMA.md`](./DATABASE-SCHEMA.md)** — esquema completo das 11 tabelas, constraints, índices, triggers e regras de acesso (RLS + RBAC).
4. **[`ARCHITECTURE.md`](./ARCHITECTURE.md)** — limites de camadas, ciclo de requisições, grafo de dependências e resiliência.
5. **[`Product Requirements.md`](./Product%20Requirements.md)** — regras de negócio, escopo MVP vs. pós-MVP e critérios de aceite.
6. **[`USER-FLOW.md`](./USER-FLOW.md)** — jornadas completas do usuário, fluxos de autenticação, CRUDs, identidade da empresa e exportações.
7. **[`DESIGN-SYSTEM.md`](./DESIGN-SYSTEM.md)** — paleta ativa (`#d9642b`), tipografia, 10 diretrizes de UI/UX, componentes e acessibilidade.
8. **[`IMPLEMENTATION-PLAN.md`](./IMPLEMENTATION-PLAN.md)** — estado atual entregue e roadmap evolutivo faseado.
9. **[`README.md`](./README.md)** — visão geral, instruções de instalação e catálogo de endpoints.

> **Regra obrigatória de documentação:** a cada modificação ou implantação no código, **atualize imediatamente os arquivos Markdown correspondentes em `markdowns/`** (sem uso de emojis) na mesma entrega.

---

## 2.1 Padrão de Código do Repositório

- **Idioma e nomenclatura:** funções, variáveis de domínio, comentários, mensagens de UI/API e commits em **português brasileiro (`pt-BR`)** usando `snake_case` em Python/SQL e `kebab-case` em classes CSS e rotas HTTP.
- **Separação estrita de camadas:**
  - `config.py`: apenas leitura/validação fail-fast de `.env` e constantes; nunca importa módulos internos.
  - `database.py`: única camada que escreve SQL (100% parametrizado com `%s` via `get_db_connection()`); nunca importa `app.py` ou `flask`.
  - `app.py`: rotas Flask, validação de payload, HTTPS/CORS/CSRF/rate-limit (Redis opcional + fallback em memória)/RBAC, error handlers e serialização JSON; nunca executa SQL direto.
  - `report.py` / `pdf_fonts.py`: geração de PDF com dados já prontos; sem acesso direto ao banco.
- **Contrato de respostas HTTP/JSON:** erros retornam `{"erro": "mensagem clara em pt-BR"}` com código apropriado (`400`, `401`, `403`, `404`, `405`, `413`, `429`, `500`), nunca expondo stack traces.
- **Validação e segurança em mutações:** toda rota `POST/PUT/DELETE` exige autenticação (`@login_required`), autorização (`@admin_required` ou `_negar_se_sem_permissao`), validação de tipos/limites (`_validar_valor_monetario`, `_validar_data_iso`) e token CSRF (`X-CSRF-Token` / `_csrf_token`).
- **Frontend Vanilla enxuto e CSP estrita (`script-src 'self'`):** HTML5 semântico + CSS3 modular em `python sections/static/css/` + JavaScript Vanilla com `fetch`, `SweetAlert2` (`reverseButtons: true`), validação inline (`mostrarErroCampo`), `tabular-nums` em valores financeiros e **zero `<script>` executável inline ou atributos `onclick=`** (use `addEventListener` e delegação `data-action` em `core.js`).

---

## 2.2 O que a IA NUNCA Pode Mexer (Áreas Intocáveis)

Sem autorização **explícita e nominal** do usuário, agentes de IA **NUNCA** podem:

1. **Segredos e arquivos de ambiente:** nunca ler, imprimir, commitar ou alterar `python sections/.env`, chaves `SECRET_KEY`, senhas SMTP ou credenciais do Supabase/Redis (use apenas `.env.example` como modelo).
2. **Controles de segurança já endurecidos:**
   - Não remover nem enfraquecer `DB scripts/security_hardening_rls.sql` ou desativar `ROW LEVEL SECURITY` em nenhuma das 11 tabelas.
   - Não remover `FORCE_HTTPS`, CORS estrito (`ALLOWED_ORIGINS`), validação CSRF dupla (`Origin`/`Referer` + `_csrf_token`/`X-CSRF-Token`), `/logout` restrito a `POST`, `ProxyFix`, rate limiting (Redis/memória), `bcrypt` (cost 12), `session_version`, `sslmode="require"`, validação de magic bytes no upload de logo ou headers `CSP` (`script-src 'self'`)/`HSTS`/`X-Frame-Options`/`COOP`/`CORP`.
   - Não remover as travas de proteção do último administrador ativo nem de auto-exclusão/auto-bloqueio.
3. **Migrações SQL já aplicadas em produção:** nunca reescrever de forma destrutiva (`DROP TABLE`, `DROP COLUMN`, `TRUNCATE`) scripts existentes em `DB scripts/` (`migrationwithupdates.sql`, `add_usuarios.sql`, `security_hardening_rls.sql`); crie sempre uma nova migração idempotente e retrocompatível.
4. **Licenças e assets de terceiros:** não alterar `python sections/fonts/OFL.txt` nem substituir as bibliotecas locais (`sweetalert2.all.min.js`, `html2canvas.min.js`) por scripts externos que violem a `Content-Security-Policy` (`script-src 'self'`).
5. **Stack base:** não introduzir frameworks pesados de frontend (React, Vue, Tailwind, Bootstrap, jQuery) nem novas dependências em `requirements.txt` sem aprovação prévia.
6. **Artefatos de runtime:** nunca commitar arquivos gerados em `Exportações/`, `Logs/` ou `__pycache__/`.

---

## 3. Fluxo de Trabalho Obrigatório

1. **Explorar antes de editar:** leia os arquivos relevantes e verifique como o padrão já está implementado no repositório (ex.: como rotas validam permissões ou como modais são estilizados).
2. **Planejar com escopo mínimo:** altere apenas o necessário para atender o pedido. Não refatore código não relacionado nem remova comentários existentes sem solicitação explícita.
3. **Respeitar as fronteiras de arquitetura:**
   - Queries SQL e lógica de persistência -> `python sections/database.py` (e migração em `DB scripts/` quando aplicável).
   - Rotas HTTP, validação de entrada, auth/permissões e serialização -> `python sections/app.py`.
   - Geração de PDF -> `python sections/report.py` e `python sections/pdf_fonts.py`.
   - Estilos -> `python sections/static/css/` (manifesto `style.css` + módulos `base/`, `layout/`, `components/` e `pages/auth.css`, respeitando a paleta `#d9642b` em `base/tokens.css` e `base/refinamento.css`).
   - Scripts -> `python sections/static/js/app/` (`auth.js`, `core.js`, `utils.js`, `dashboard.js`, `entidades.js`, `filtros-export.js`, `despesas-modal.js`, `orcamento.js`, `usuarios.js`, `empresa.js`, `init.js`) + bibliotecas locais em `static/js/`.
   - Interface -> `python sections/templates/` (`index.html`, `login.html`, `redefinir_senha.html` + `layouts/base.html`, `partials/` incluindo `empresa_icone.html`, e `modals/` incluindo `identidade_empresa.html`).
   - Testes automatizados e CI -> `tests/test_security.py` e `.github/workflows/ci.yml`.
4. **Validar:** execute o checklist da Seção 5 antes de finalizar.
5. **Atualizar documentação:** sincronize os arquivos relevantes em `markdowns/` (sem emojis) a cada modificação ou implantação realizada.
6. **Reportar com clareza:** resuma o que mudou, quais arquivos foram tocados, o que foi validado e eventuais pré-requisitos (como rodar um script SQL ou configurar uma variável no `.env`).

---

## 4. Regras: O que FAZER vs. O que EVITAR

### O que FAZER
- **SQL 100% parametrizado:** use sempre placeholders `%s` do `psycopg2` em `database.py`.
- **Usar `get_db_connection()`:** sempre obtenha conexões pelo context manager do pool fork-safe em `database.py`.
- **Proteger todas as novas rotas:** aplique `@login_required`, `@admin_required` ou verificação `current_user.tem_permissao("<chave>")` conforme o nível de acesso exigido.
- **Validar entrada no backend:** nunca confie apenas em validação do frontend; valide tipos, datas ISO (`_validar_data_iso`), limites monetários (`_validar_valor_monetario`), tamanhos de string e chaves estrangeiras no servidor.
- **Sanitizar saídas sensíveis:** use `_sanitizar_celula_csv` em novos campos CSV, `_esc` em novos campos de PDF ReportLab e `html.escape` em templates de e-mail.
- **Usar `addEventListener` / delegação `data-action`:** nunca adicionar `onclick="..."` ou `<script>` executável inline nos templates/JS.
- **Usar tokens CSS ativos e diretrizes de UI/UX:** utilize as variáveis da paleta `#d9642b` (`--primaria`, `--primaria-hover`, `--primaria-light`, `--primaria-border`, `--verde`, `--vermelho`, `--azul`, `--roxo`, `--ambar`, `--cinza-*`, `--radius`, `--sombra-*`) e siga os 10 padrões de UI/UX documentados em `DESIGN-SYSTEM.md`.
- **Invalidar caches ao atualizar estado:** chame `invalidar_cache_usuario(user_id)` ao alterar `usuarios` e `invalidar_cache_config_empresa()` ao alterar `configuracoes_empresa`.
- **Preservar compatibilidade Gunicorn/Render:** mantenha inicialização lazy/fork-safe do pool de banco e do cliente Redis, sem estado mutável global não sincronizado (use `threading.Lock`).

### O que EVITAR
- **Nunca** escrever SQL diretamente em `app.py`, `report.py` ou templates.
- **Nunca** importar `app.py` dentro de `database.py`, `report.py` ou `config.py` (evitar dependência circular).
- **Nunca** introduzir `<script>` inline executável ou handlers `on*=` inline (quebra CSP `script-src 'self'`).
- **Nunca** expor stack traces, credenciais, tokens ou conteúdo de `.env` em respostas HTTP, logs ou commits.
- **Nunca** introduzir frameworks pesados de frontend (React, Tailwind, Bootstrap, jQuery) ou novas dependências Python sem aprovação explícita — o projeto é intencionalmente enxuto em Vanilla JS e CSS modular.
- **Nunca** desabilitar ou enfraquecer proteções existentes (`FORCE_HTTPS`, CORS, CSRF, rate limiting, `bcrypt`, `sslmode="require"`, headers de segurança, travas do último admin).
- **Nunca** editar apenas `static/css/base/tokens.css` sem verificar `static/css/base/refinamento.css` (último import de `style.css`).
- **Nunca** retornar mensagens que revelem se um usuário/e-mail existe em fluxos públicos (`/login`, `/esqueci-senha`).

---

## 5. Checklist de Validação

Antes de considerar uma tarefa concluída, verifique todos os itens aplicáveis:

- [ ] **Sintaxe Python e JS válida:** executar `python3 -m py_compile "python sections"/*.py` e `node --check "python sections/static/js/app/"*.js` sem erros.
- [ ] **Testes de segurança verdes:** executar `python -m unittest discover -s tests -v` sem falhas ou warnings.
- [ ] **Sem imports quebrados ou circulares:** respeita o grafo de dependências de `ARCHITECTURE.md`.
- [ ] **Segurança, CSP e RBAC:** novas rotas possuem autenticação, checagem de permissão, validação de payload, não burlam CSRF e mantêm zero JS/`onclick` inline.
- [ ] **Banco de dados seguro:** queries parametrizadas, sem quebra de integridade referencial e migração SQL documentada/idempotente se houve alteração de schema.
- [ ] **UI e Design System:** usa tokens ativos do `DESIGN-SYSTEM.md`, mantém `tabular-nums` em valores financeiros, funciona em desktop e mobile (`<= 768px` e `<= 480px`), inclui rótulos acima dos campos, erros inline e atributos ARIA adequados.
- [ ] **Exportações preservadas:** se alterou campos de despesa ou orçamento, verificar impacto em PDF (`report.py`), CSV (`/api/exportar-csv`) e PNG (`filtros-export.js`).
- [ ] **Higiene de Git:** nenhum arquivo `.env`, log temporário ou PDF de teste foi incluído acidentalmente (`git status` limpo de artefatos indesejados).
- [ ] **Documentação sincronizada (obrigatório em toda mudança):** todos os documentos impactados em `markdowns/` atualizados na mesma entrega, sem uso de emojis.

---

## 6. Tratamento de Conflitos e Ambiguidades

1. **Conflito entre documentação e código:** o código em produção prevalece para entender o comportamento atual; reporte a divergência ao usuário e proponha alinhar a documentação (ou corrigir o código, se for um bug evidente).
2. **Conflito no `style.css`:** considere sempre `static/css/base/refinamento.css` (último import da cascata) como padrão oficial ativo.
3. **Requisitos subespecificados:** se uma solicitação envolver mudança destrutiva de banco, nova permissão granular, alteração de regra de negócio financeira ou nova dependência externa, **pergunte antes de assumir**.
4. **Alterações de schema em produção:** prefira sempre migrações retrocompatíveis e idempotentes (`IF NOT EXISTS`, valores `DEFAULT`) para evitar downtime entre deploy de código e execução do SQL no Supabase.

---

## 7. Definição de Pronto (Definition of Done — DoD)

Uma tarefa só está **Pronta** quando:
1. Todos os requisitos funcionais e critérios de aceite da solicitação foram atendidos.
2. O código segue os padrões de arquitetura, segurança e design system deste repositório.
3. As validações aplicáveis (compilação/sintaxe, revisão de diff, checagem de segurança e regressão) foram executadas e passaram.
4. Nenhum arquivo sensível ou temporário foi deixado no workspace.
5. A documentação relevante foi atualizada e a entrega foi comunicada de forma clara e objetiva.
