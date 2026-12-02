# Fluxo do Usuário (User Flow) — BudgetControl SaaS

> **Produto:** BudgetControl SaaS  
> **Versão de referência:** v1.53  
> **Perfis suportados:** `admin` (acesso irrestrito) e `usuario` (controlado por 8 permissões granulares)

---

## 1. Mapa Geral de Navegação

```mermaid
flowchart TD
    Start(["Acesso ao Sistema"]) --> AuthCheck{"Sessão ativa?"}
    AuthCheck -- "Não" --> Login["Tela de Login (/login)"]
    Login --> Forgot["Esqueci minha senha (/esqueci-senha)"]
    Forgot --> Reset["Redefinir Senha (/redefinir-senha/token)"]
    Reset --> Login
    Login -- "Credenciais válidas" --> Dashboard["Dashboard Principal (/)"]
    AuthCheck -- "Sim" --> Dashboard

    Dashboard --> Visoes["Alternar Visão: Resumida ↔ Detalhada"]
    Dashboard --> Filtros["Filtros de Data, Presets, Gaveta Avançada e Busca"]
    Dashboard --> NovaDesp["Modal: Nova / Editar Despesa"]
    Dashboard --> Menu["Menu do Sistema (Dropdown)"]

    Menu --> Cadastros["Modais de Cadastros: Setores, Fornecedores, Categorias"]
    Menu --> OrcSetor["Modal: Orçamento por Setor (Grade 12 Meses + Resumo Anual)"]
    Menu --> Exportar["Exportações: PDF, CSV e PNG"]
    Menu --> TrocarSenha["Modal: Trocar Minha Senha"]
    Menu --> AdminUsers["Modal: Gestão de Usuários (Somente Admin)"]
    Menu --> LimparDesp["Limpar Todas as Despesas (Somente Admin)"]
    Dashboard --> Logout["Sair (/logout)"] --> Login
```

---

## 2. Jornada 1 — Autenticação e Sessão

```mermaid
sequenceDiagram
    actor U as Usuário
    participant B as Navegador
    participant A as Flask (app.py)
    participant D as PostgreSQL (database.py)

    U->>B: Acessa / ou /login
    B->>A: GET /login
    A->>D: Pré-aquecimento assíncrono do pool TLS
    A-->>B: Renderiza login.html com _csrf_token
    U->>B: Preenche usuário e senha e envia
    B->>A: POST /login (username, password, _csrf_token)
    A->>A: Valida CSRF + Rate Limit (10/min IP, 6/min user)
    A->>D: Busca usuário e verifica hash bcrypt (cost 12)
    alt Credenciais inválidas ou conta inativa
        A-->>B: Mensagem genérica (sem vazar existência da conta)
    else Credenciais válidas
        A->>D: Atualiza ultimo_acesso (assíncrono)
        A-->>B: Cria cookie HttpOnly/SameSite=Lax (8h) e redireciona para /
    end
```

**Regras de UX e Segurança:**
- Se o usuário acessou uma URL protegida antes do login, o parâmetro `next` é validado contra *Open Redirect* (apenas caminhos locais).
- Ao exceder o limite de tentativas, o sistema exibe alerta de bloqueio temporário (HTTP `429`).
- Se um administrador alterar permissões, desativar a conta ou redefinir a senha, o `session_version` é incrementado e o usuário é desconectado automaticamente na próxima requisição.

---

## 3. Jornada 2 — Recuperação de Senha (Magic Link) e Troca de Senha

### 3.1 Recuperação via `/esqueci-senha`
1. Na tela de login, o usuário clica em **"Esqueci minha senha"**.
2. Informa seu **usuário ou e-mail** cadastrado e envia o formulário.
3. O sistema aplica rate limit (`5` tentativas / `5 min`), invalida tokens anteriores pendentes, gera um token criptográfico de 256 bits e grava apenas seu hash **SHA-256** em `tokens_recuperacao_senha` (validade padrão: **30 minutos**).
4. O e-mail com o link é enviado de forma assíncrona via SMTP (em ambiente dev sem SMTP configurado, o link aparece no log do servidor).
5. A interface sempre retorna uma **mensagem genérica de confirmação**, evitando enumeração de contas.
6. Ao clicar no link `/redefinir-senha/<token>`:
   - Se o token for inválido, expirado ou já utilizado → tela informa indisponibilidade e orienta nova solicitação.
   - Se válido → usuário informa e confirma a nova senha (mínimo **8 caracteres**).
   - Ao salvar, o token é marcado como usado (`usado_em = now()`), a senha é atualizada em `bcrypt`, `session_version` é incrementado e o usuário é redirecionado ao `/login`.

### 3.2 Troca de Senha Autenticada
1. No header ou menu, o usuário abre o modal **Trocar Senha**.
2. Informa *Senha Atual*, *Nova Senha* (`>= 8` caracteres) e *Confirmação*.
3. O frontend envia `POST /api/trocar-senha` com `X-CSRF-Token`.
4. Em caso de sucesso, o SweetAlert2 confirma a atualização e a sessão é renovada com o novo `session_version`.

---

## 4. Jornada 3 — Exploração do Dashboard, Filtros e Drill-Down

```mermaid
flowchart LR
    Load["Carregamento Inicial"] --> Preset["Preset padrão: Este Mês"]
    Preset --> Fetch["GET /api/listas-auxiliares + GET /api/dados"]
    Fetch --> KPIs["Renderiza Cards de KPI e Barra de Consumo"]
    Fetch --> TabRes["Renderiza Tabela (Visão Resumida)"]

    TabRes -- "Clique no nome do mês" --> Drill["Aplica intervalo do mês + alterna para Visão Detalhada"]
    TabRes -- "Botão Visão Detalhada" --> TabDet["GET /api/despesas -> Tabela Analítica"]
    TabDet -- "Busca textual / Ordenação" --> LocalSort["Filtro e ordenação instantâneos client-side"]
    KPIs -- "Abrir Gaveta Filtros" --> Adv["Setor Responsável, Setor Destino, Fornecedor, Categoria"]
    Adv --> Refetch["Recarrega KPIs e Tabela com badge de filtros ativos"]
```

**Comportamentos esperados:**
- **Atalhos de data:** `Este Mês` (padrão), `Mês Anterior`, `Este Ano`, `Ano Anterior` e `Todo o Período`, além de seleção livre *De* / *Até*.
- **Gaveta retrátil de filtros:** exibe um badge numérico (`1`, `2`, `3`, `4`) indicando quantos filtros avançados estão ativos; botão **Limpar Filtros** restaura o estado padrão em 1 clique.
- **KPIs dinâmicos:** na Visão Detalhada, exibe o card **Categoria Mais Custosa** com o valor total da rubrica líder no recorte atual.
- **Status visual em 3 faixas:**
  - 🟢 `< 80%` → *Dentro do orçamento*
  - 🟡 `80% – 99,99%` → *Perto do orçamento*
  - 🔴 `≥ 100%` (ou gasto com orçamento `R$ 0,00`) → *Acima do orçamento*

---

## 5. Jornada 4 — Ciclo de Vida de uma Despesa

1. **Criar (`despesas_criar`):**
   - Usuário clica em **`+ Nova Despesa`** no header ou no Menu do Sistema.
   - Modal abre com campos vazios e **Data da Compra** preenchida com o dia atual.
   - O dropdown de **Setor Responsável** exibe apenas setores com `realiza_compras = true`.
   - Campos obrigatórios: *Descrição*, *Valor (`> 0`)*, *Data*, *Setor Responsável*, *Categoria (Rubrica)*. Opcionais: *Setor de Destino*, *Fornecedor*, *Destino/Finalidade* (até 500 caracteres).
   - Ao salvar (`POST /api/despesas`), o backend valida tudo, vincula o `orcamento_mensal_id`, grava no banco (disparando a trigger `trg_despesas_auditoria`) e o dashboard recarrega automaticamente.
2. **Editar (`despesas_editar`):**
   - Na Visão Detalhada, usuário clica no ícone **Editar** da linha.
   - Modal abre pré-preenchido; ao confirmar envia `PUT /api/despesas/<id>`.
3. **Excluir (`despesas_excluir`):**
   - Usuário clica no ícone **Excluir** → SweetAlert2 solicita confirmação → `DELETE /api/despesas/<id>`.
4. **Limpar Todas (`admin` exclusivo):**
   - Acessível no Menu do Sistema → exige **dupla confirmação** via SweetAlert2 → `DELETE /api/despesas/limpar-todas`.

---

## 6. Jornada 5 — Planejamento de Orçamento por Setor

```mermaid
flowchart TD
    Open["Menu do Sistema -> Orçamento por Setor"] --> TabChoice{"Aba Selecionada"}
    TabChoice -- "Lançamento (Grade 12 Meses)" --> Select["Seleciona Setor e Ano"]
    Select --> AutoLoad["Carregamento automático (GET /api/orcamentos-setor)"]
    AutoLoad --> EditMode{"Checkbox 'Aplicar para todos os meses'?"}
    EditMode -- "Desmarcado" --> SingleSave["Digita valor -> blur ou Enter -> POST /api/orcamentos-setor (1 mês)"]
    EditMode -- "Marcado" --> BatchSave["Replica nos 12 campos em tempo real -> POST atômico (aplicar_todos: true)"]
    SingleSave --> Sync["Atualiza Dashboard e KPIs"]
    BatchSave --> Sync

    TabChoice -- "Resumo Comparativo Anual" --> LoadSummary["GET /api/orcamentos-setor/resumo?ano=YYYY"]
    LoadSummary --> Cards["Exibe Orçado, Gasto, Saldo e Status por Setor"]
    Cards --> ExportSetor["Exportar Resumo em PDF ou CSV"]
```

- Somente usuários com `orcamentos_editar` (ou `admin`) podem alterar valores; usuários sem a permissão visualizam os dados em modo somente leitura.

---

## 7. Jornada 6 — Gestão de Cadastros Auxiliares

Acessíveis via **Menu do Sistema** (*Setores*, *Fornecedores*, *Categorias*):
1. Usuário visualiza a listagem com busca instantânea, quantidade de despesas vinculadas e valor total acumulado.
2. Usuários com permissão (`setores_gerenciar`, `fornecedores_gerenciar` ou `categorias_gerenciar`) podem:
   - **Criar** novo registro (para Setores, define também a flag `Realiza Compras`).
   - **Editar** nome, descrição (e `realiza_compras` em Setores).
   - **Excluir** registro com confirmação SweetAlert2.
3. **Trava de integridade:** se a entidade possuir despesas ou orçamentos vinculados, o backend bloqueia a exclusão (HTTP `400`) e exibe mensagem explicando o vínculo existente.

---

## 8. Jornada 7 — Exportação de Relatórios (PDF, CSV e PNG)

Requer permissão `relatorios_exportar` (para PDF e CSV no servidor):

| Formato | Origem | Comportamento |
|---|---|---|
| **PDF** | `GET /api/exportar-pdf` ou `/api/orcamentos-setor/resumo/exportar-pdf` | Respeita exatamente os filtros ativos e a visão atual; gera PDF em ReportLab (Google Sans), salva cópia com timestamp em `Exportações/` e inicia download no navegador. |
| **CSV** | `GET /api/exportar-csv` ou `/api/orcamentos-setor/resumo/exportar-csv` | Exporta UTF-8 com BOM (`utf-8-sig`), separador `;`, valores formatados em pt-BR e células sanitizadas contra *CSV Formula Injection*. |
| **PNG** | Client-side (`html2canvas`) | SweetAlert2 pergunta o escopo da captura (*Dashboard completo*, *Apenas KPIs* ou *Apenas Tabela*) e baixa a imagem PNG diretamente no navegador. |

---

## 9. Jornada 8 — Gestão de Usuários e Permissões (Painel Admin)

Exclusiva para usuários com `tipo = 'admin'`:
1. Abre **Gestão de Usuários** no Menu do Sistema (`GET /api/usuarios`).
2. Filtra operadores em tempo real por login, nome completo ou e-mail.
3. Pode **Criar** usuário (com `email` único obrigatório e senha inicial `>= 8` chars), **Editar** dados/perfil/status (`ativo`), **Configurar as 8 permissões granulares** individualmente, **Disparar Magic Link de redefinição por e-mail** em 1 clique, **Definir senha manualmente** ou **Excluir** usuário.
4. **Travas de proteção:** o sistema bloqueia auto-exclusão, auto-bloqueio e qualquer operação que deixe o sistema sem pelo menos **1 administrador ativo**.

---

## 10. Jornada 9 — Fluxos CLI (Terminal)

- **Relatório PDF em lote (`python "python sections/main.py"`):** consulta o PostgreSQL diretamente via `database.py`, gera PDF consolidado em `Exportações/` e registra execução em `Logs/`.
- **Redefinição emergencial de senha (`python "python sections/reset_senha.py"`):** solicita o `username`, lê a nova senha sem eco no terminal (`getpass`), aplica hash `bcrypt` (cost 12) e incrementa `session_version`.
