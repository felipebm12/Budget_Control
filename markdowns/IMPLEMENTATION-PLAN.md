# Plano de Implementação (Implementation Plan) — BudgetControl SaaS

> **Produto:** BudgetControl SaaS  
> **Baseline atual:** v1.54 (Núcleo Operacional + Hardening de Segurança + 10 Diretrizes de UI/UX + Identidade da Empresa)  
> **Referências:** [`Product Requirements.md`](./Product%20Requirements.md) | [`TRD.md`](./TRD.md) | [`DATABASE-SCHEMA.md`](./DATABASE-SCHEMA.md)

---

## 1. Estado Atual (Fase 0 — Entregue em v1.54)

O núcleo operacional do BudgetControl SaaS já está implementado e pronto para uso corporativo em single-tenant:

- [x] **Autenticação, OTP Supabase, reCAPTCHA v2 e Segurança de Produção:** `Flask-Login`, `bcrypt` (cost 12), proteção anti-timing attack, **Google reCAPTCHA v2 Checkbox** em `/login` e `/esqueci-senha` (validação server-side fail-closed + `hostname` + CSP estritamente escopada), recuperação de senha em 3 etapas via **OTP de 6 dígitos (Supabase Auth)** com notificação de senha alterada, **confirmação de e-mail via OTP no primeiro acesso** de novos usuários (`/confirmar-cadastro`), modal **Minha Conta** para alteração de e-mail (via OTP) e telefone (com notificação de segurança), `session_version` para revogação imediata, rotação de CSRF no login, `/logout` restrito a `POST`, `FORCE_HTTPS=1`, CORS estrito (`ALLOWED_ORIGINS`), CSP estrita (`script-src 'self'` nas rotas autenticadas), rate limiting em 3 camadas (**Redis -> PostgreSQL `rate_limits` -> Memória**) com **bloqueio progressivo (lockout)** e headers `Retry-After`/`X-RateLimit-*`, validação de *magic bytes* no upload de logo, `Logs/security.log` + alerta `SECURITY_ALERT_EMAIL`, error handlers globais e RLS habilitado nas 13 tabelas no Supabase.
- [x] **Governança (RBAC) e Identidade da Empresa:** perfis `admin` e `usuario` + 8 permissões granulares em `jsonb` + painel de gestão de usuários com travas do último administrador + personalização de nome e logo/ícone da empresa (`configuracoes_empresa`) sincronizada no cabeçalho, login e recuperação de senha.
- [x] **Core Financeiro:** CRUD completo de despesas (com *Setor Responsável* e *Setor de Destino*), setores (`realiza_compras`), fornecedores, categorias (rubricas) e orçamentos por setor (grade 12 meses, auto-save, lote atômico e resumo comparativo anual).
- [x] **Dashboard, UI/UX & Exportações:** paleta `#d9642b` com neutros quentes, 10 padrões de UI/UX implementados (validação inline, rótulos acima de todos os campos/buscas, preservação de scroll e busca, steppers de 3 etapas, seleção óbvia além da cor, separação de ações destrutivas, estados vazios informativos, explicação de botões desativados e limite `65ch`), visões Resumida e Detalhada, KPIs dinâmicos e exportações em PDF, CSV e PNG.
- [x] **Testes de Segurança, CI & Documentação:** suíte automatizada com 21 testes defensivos em `tests/test_security.py`, pipeline GitHub Actions em `.github/workflows/ci.yml`, `.env.example`, CLIs `main.py` e `reset_senha.py`, auditoria automática por trigger em `despesas_auditoria` e documentação consolidada em `markdowns/`.

---

## 2. Roadmap Evolutivo (Fases Pós-MVP)

As fases abaixo estão ordenadas por **redução de risco técnico** primeiro, seguida por **maior impacto operacional** e, por fim, **expansão SaaS**.

```mermaid
flowchart LR
    F0["Fase 0: Core + Security v1.54 (Concluído)"] --> F1["Fase 1: Testes de Integração DB & CI (Parcialmente Concluído)"]
    F1 --> F2["Fase 2: Tela de Auditoria & Retenção"]
    F2 --> F3["Fase 3: Gráficos & Importação em Lote"]
    F3 --> F4["Fase 4: Anexos/NF & Alertas Proativos"]
    F4 --> F5["Fase 5: Fluxo de Aprovação"]
    F5 --> F6["Fase 6: Multi-Tenancy SaaS"]
```

---

### Fase 1 — Qualidade, Testes Automatizados e CI/CD *(Segurança e CI base concluídos)*
**Objetivo:** consolidar rede de segurança contra regressões antes de adicionar novas funcionalidades complexas.

- **Já entregue:**
  - Suíte `tests/test_security.py` (16 testes cobrindo HTTPS, headers/CSP estrita, cookies, auth, CSRF, `/logout` POST, CORS, RBAC `403`, rate limit + Redis/fallback, Open Redirect, XSS, upload magic bytes, `/fonts` traversal, validação server-side, `bcrypt`, CSV injection e error handlers).
  - Pipeline `.github/workflows/ci.yml` executando checagem de `.env`, `py_compile` e `unittest` em cada push/PR na `main`.
- **Próximos entregáveis da fase:**
  - Testes de integração com banco PostgreSQL efêmero (service container no CI) executando os scripts de `DB scripts/` do zero e validando regras de domínio (`calcular_status_orcamento`, orçamentos em lote, travas do último admin e fluxo completo de Magic Link).
- **Critério de Pronto (DoD):** CI verde em `main` com cobertura de segurança e integração real de banco sem alterar o comportamento da v1.54.

---

### Fase 2 — Interface de Auditoria e Retenção Imutável
**Objetivo:** dar visibilidade administrativa ao histórico já capturado em `despesas_auditoria` e impedir perda de histórico ao excluir despesas.

- **Entregáveis:**
  - **Migração SQL idempotente:** remover `ON DELETE CASCADE` de `despesas_auditoria.despesa_id` (mantendo o ID histórico) e adicionar coluna `usuario_app_id` / `usuario_app_username` preenchida via `SET LOCAL app.current_user` na transação de mutação.
  - **Backend:** rota `GET /api/auditoria` (`@admin_required`) com paginação e filtros por ação (`INSERT`, `UPDATE`, `DELETE`), período, usuário e `despesa_id`.
  - **Frontend:** modal ou aba administrativa de **Histórico de Auditoria** com visualização legível de *Antes vs. Depois* (`dados_anteriores` vs. `dados_novos`).
- **Arquivos impactados:** `DB scripts/auditoria_hardening.sql` *(novo)*, `python sections/database.py`, `python sections/app.py`, `python sections/templates/index.html`, `python sections/static/css/style.css`.
- **Critério de Pronto (DoD):** exclusão de despesa preserva registro `DELETE` em `despesas_auditoria` com identificação do usuário da aplicação e consulta paginada no painel admin.

---

### Fase 3 — Visualizações Gráficas e Importação em Lote
**Objetivo:** acelerar a análise executiva e eliminar digitação manual de grandes volumes de lançamentos.

- **Entregáveis:**
  - **Gráficos interativos no Dashboard:** tendência mensal (*Orçado vs. Gasto*), distribuição por categoria e comparativo por setor (biblioteca leve auto-hospedada em `static/js/`, respeitando a CSP `script-src 'self'`).
  - **Importação em Lote (CSV/XLSX):** endpoint `POST /api/despesas/importar` (permissão `despesas_criar`) com etapa prévia de **dry-run/validação** (mostra linhas válidas, erros de valor/data/setor/categoria e só persiste em transação atômica após confirmação).
  - **Template de planilha modelo** para download direto no modal de importação.
- **Arquivos impactados:** `python sections/database.py`, `python sections/app.py`, `python sections/templates/index.html`, `python sections/static/js/`.
- **Critério de Pronto (DoD):** importação de 500 linhas validada em lote atômico com relatório claro de erros por linha e gráficos renderizando sem violar CSP.

---

### Fase 4 — Anexos (Notas Fiscais/Comprovantes) e Alertas Proativos
**Objetivo:** completar a rastreabilidade documental das despesas e avisar gestores antes do estouro do orçamento.

- **Entregáveis:**
  - **Anexos em Despesas:** tabela `despesas_anexos` (com RLS ativo) + upload seguro para Supabase Storage / S3 (validação de MIME/extensão PDF/PNG/JPG, limite de tamanho, download via URL assinada temporária).
  - **Alertas Proativos:** gatilho após cadastro/edição de despesa que verifica se o setor cruzou `80%` (*Perto*) ou `100%` (*Acima*) do teto mensal, disparando notificação por e-mail/webhook (com deduplicação por `setor_id + ano + mes + faixa` para evitar spam).
- **Arquivos impactados:** `DB scripts/anexos_e_alertas.sql` *(novo)*, `python sections/config.py`, `python sections/database.py`, `python sections/app.py`, `python sections/templates/index.html`.
- **Critério de Pronto (DoD):** anexo vinculado/removido com segurança e alerta disparado exatamente 1 vez por faixa atingida no mês.

---

### Fase 5 — Fluxo de Aprovação de Despesas
**Objetivo:** suportar governança prévia de compras em organizações maiores.

- **Entregáveis:**
  - Coluna `status` em `despesas` (`'aprovada'` por padrão para retrocompatibilidade, `'pendente'`, `'rejeitada'`), `aprovado_por` e `aprovado_em`.
  - Nova permissão granular `despesas_aprovar` em `PERMISSOES_PADRAO_USUARIO`.
  - Fila de aprovação no painel e opção nos filtros/KPIs para incluir ou isolar despesas pendentes.
- **Critério de Pronto (DoD):** despesas existentes permanecem `'aprovada'`; fluxo completo de solicitação → aprovação/rejeição auditado e protegido por permissão.

---

### Fase 6 — Evolução Multi-Tenancy SaaS
**Objetivo:** permitir múltiplas empresas isoladas na mesma instância com segurança estrita.

- **Entregáveis:**
  - Tabela `organizacoes` (`tenants`) e coluna `organizacao_id NOT NULL` em todas as tabelas de domínio + índices compostos iniciados por `organizacao_id`.
  - Escopo obrigatório de `organizacao_id` em 100% das queries de `database.py` e políticas RLS por tenant (`current_setting('app.tenant_id')`).
  - Gestão de planos, limites e onboarding de novas empresas.
- **Risco crítico:** vazamento cross-tenant. **Mitigação:** exigir testes automatizados de isolamento (Fase 1) cobrindo todas as rotas antes de liberar multi-tenancy.

---

## 3. Diretrizes Gerais de Execução

1. **Migrações sempre idempotentes e retrocompatíveis:** todo script em `DB scripts/` deve usar `IF NOT EXISTS`, `DEFAULT` seguro e habilitar `ENABLE ROW LEVEL SECURITY` em qualquer nova tabela.
2. **Entregas verticais pequenas:** cada fase deve ser quebrada em PRs independentes (Migração SQL → Camada `database.py` → API `app.py` → UI `templates/` + `style.css` → Documentação).
3. **Rate limiting distribuído (quando escalar horizontalmente):** ao migrar para múltiplas instâncias/containers, substituir `_rate_limit_buckets` em memória por Redis compartilhado mantendo as mesmas janelas e limites do [`TRD.md`](./TRD.md).
4. **Sincronização documental obrigatória:** ao concluir cada entrega, atualizar `Product Requirements.md`, `TRD.md`, `DATABASE-SCHEMA.md`, `USER-FLOW.md` e `README.md`.
