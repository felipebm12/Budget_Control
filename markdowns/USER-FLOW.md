# Fluxo do Usuário (User Flow) — BudgetControl SaaS

> **Produto:** BudgetControl SaaS  
> **Versão de referência:** v1.54  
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
    Menu --> Identidade["Modal: Identidade da Empresa (Somente Admin)"]
    Menu --> LimparDesp["Zona de Perigo: Limpar Despesas (Somente Admin)"]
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
    A-->>B: Renderiza login.html com logo/nome da empresa e _csrf_token
    U->>B: Preenche usuário e senha (validação inline) e envia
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
- A tela de login exibe a logo, o nome da empresa configurada e a legenda *"Gestão empresarial de despesas"*, mantendo apenas o link **"Esqueceu a senha?"** junto ao campo de senha.
- Campos vazios exibem erro explicativo inline abaixo do respectivo campo.
- Se o usuário acessou uma URL protegida antes do login, o parâmetro `next` é validado contra *Open Redirect*.
- Ao exceder o limite de tentativas, o sistema exibe alerta de bloqueio temporário (HTTP `429`).
- Alterações de permissões, status ou senha incrementam `session_version` e desconectam sessões antigas automaticamente.

---

## 3. Jornada 2 — Recuperação de Senha (Magic Link) e Troca de Senha

### 3.1 Recuperação via `/esqueci-senha` (Fluxo em 3 Etapas)
O fluxo exibe indicador de progresso (**Etapa 1 de 3**: *Solicitar link* -> **Etapa 2 de 3**: *Abrir e-mail* -> **Etapa 3 de 3**: *Nova senha*):
1. Na tela de login, o usuário clica em **"Esqueceu a senha?"**.
2. Informa seu **usuário ou e-mail** cadastrado e envia o formulário (com validação inline).
3. O sistema aplica rate limit (`5` tentativas / `5 min`), invalida tokens anteriores pendentes, gera um token criptográfico de 256 bits e grava apenas seu hash **SHA-256** em `tokens_recuperacao_senha` (validade padrão: **30 minutos**).
4. O e-mail com o link é enviado de forma assíncrona via SMTP (em ambiente dev sem SMTP configurado, o link aparece no log do servidor) e a tela avança para a Etapa 2 com **mensagem genérica de confirmação** anti-enumeração.
5. Ao clicar no link `/redefinir-senha/<token>` (Etapa 3):
   - Se o token for inválido, expirado ou já utilizado -> tela informa indisponibilidade e orienta nova solicitação.
   - Se válido -> usuário informa e confirma a nova senha (mínimo **8 caracteres**, com validação inline em tempo real).
   - Ao salvar, o token é marcado como usado (`usado_em = now()`), a senha é atualizada em `bcrypt`, `session_version` é incrementado e o usuário é redirecionado ao `/login`.

### 3.2 Troca de Senha Autenticada
1. No menu do sistema, o usuário abre o modal **Trocar Senha**.
2. Informa *Senha Atual*, *Nova Senha* (`>= 8` caracteres) e *Confirmação* (validação inline junto aos campos).
3. O frontend envia `POST /api/trocar-senha` com `X-CSRF-Token`.
4. Em caso de sucesso, a sessão é renovada com o novo `session_version`.

---

## 4. Jornada 3 — Exploração do Dashboard, Filtros e Drill-Down

```mermaid
flowchart LR
    Load["Carregamento Inicial"] --> Preset["Preset padrão: Este Mês"]
    Preset --> Fetch["GET /api/listas-auxiliares + GET /api/dados"]
    Fetch --> KPIs["Renderiza Cards de KPI e Barra de Consumo"]
    Fetch --> TabRes["Renderiza Tabela (Visão Resumida)"]

    TabRes -- "Clique no nome do mês" --> Drill["Salva scroll + aplica mês + Visão Detalhada"]
    TabRes -- "Botão Visão Detalhada" --> TabDet["GET /api/despesas -> Tabela Analítica"]
    TabDet -- "Busca textual / Ordenação" --> LocalSort["Filtro e ordenação instantâneos client-side"]
    KPIs -- "Abrir Gaveta Filtros" --> Adv["Setor Responsável, Setor Destino, Fornecedor, Categoria"]
    Adv --> Refetch["Recarrega KPIs e Tabela com badge de filtros ativos"]
```

**Comportamentos esperados:**
- **Atalhos de data:** `Este Mês` (padrão), `Mês Anterior`, `Este Ano`, `Ano Anterior` e `Todo o Período`, além de seleção livre *Data inicial* / *Data final* (rótulos acima dos campos e seleção indicada além da cor).
- **Gaveta retrátil de filtros:** exibe badge numérico (`1` a `4`) e botão **Limpar Filtros**.
- **Estados vazios informativos:** explicam o motivo (filtros ativos, período sem lançamentos ou base vazia) e oferecem ações diretas (`Limpar filtros`, `Ver todo o período`, `+ Nova Despesa`).
- **Preservação de contexto:** alternar entre Visão Resumida e Detalhada restaura a posição de rolagem anterior de cada visão.
- **Status visual em 3 faixas:**
  - **Dentro do orçamento** (`< 80%`)
  - **Perto do orçamento** (`80% – 99,99%`)
  - **Acima do orçamento** (`>= 100%` ou gasto com orçamento `R$ 0,00`)

---

## 5. Jornada 4 — Ciclo de Vida de uma Despesa

1. **Criar (`despesas_criar`):**
   - Usuário clica em **`+ Nova Despesa`** no cabeçalho da tabela ou no Menu do Sistema.
   - Modal abre com campos vazios, **Data da Compra** preenchida com o dia atual e validação inline em cada campo obrigatório.
   - O dropdown de **Setor Responsável** exibe apenas setores com `realiza_compras = true`.
   - Ao salvar (`POST /api/despesas`), o backend valida, grava no banco (disparando `trg_despesas_auditoria`) e atualiza o dashboard.
2. **Editar (`despesas_editar`):**
   - Na Visão Detalhada, usuário clica no ícone **Editar** da linha (separado visualmente do botão **Excluir**).
   - Modal abre pré-preenchido; ao confirmar (`PUT /api/despesas/<id>`), o dashboard recarrega silenciosamente preservando a posição de rolagem, a busca ativa e destacando brevemente a linha editada.
3. **Excluir (`despesas_excluir`):**
   - Usuário clica no ícone **Excluir** -> SweetAlert2 solicita confirmação (`Cancelar` à esquerda, `Sim, excluir` à direita) -> `DELETE /api/despesas/<id>` com preservação da posição na lista.
4. **Limpar Todas (`admin` exclusivo):**
   - Isolado na seção **Zona de Perigo** do Menu do Sistema -> exige confirmação preventiva -> `DELETE /api/despesas/limpar-todas`.

---

## 6. Jornada 5 — Planejamento de Orçamento por Setor (3 Etapas)

```mermaid
flowchart TD
    Open["Menu do Sistema -> Orçamento por Setor (Etapa 1)"] --> Select["Seleciona Setor e Ano (libera botão Carregar)"]
    Select --> Load["GET /api/orcamentos-setor -> Grade 12 Meses (Etapa 2)"]
    Load --> EditMode{"Checkbox 'Aplicar para todos os meses'?"}
    EditMode -- "Desmarcado" --> SingleSave["Digita valor -> blur ou Enter -> POST /api/orcamentos-setor (1 mês)"]
    EditMode -- "Marcado" --> BatchSave["Replica nos 12 campos em tempo real -> POST atômico (aplicar_todos: true)"]
    SingleSave --> Summary["Aba Resumo por Setor (Etapa 3) -> PDF / CSV / PNG"]
    BatchSave --> Summary
```

- Enquanto nenhum setor estiver selecionado, o botão **Carregar** permanece desativado com dica explicativa logo abaixo.
- Somente usuários com `orcamentos_editar` (ou `admin`) podem alterar valores; demais usuários visualizam em modo somente leitura.

---

## 7. Jornada 6 — Gestão de Cadastros Auxiliares

Acessíveis via **Menu do Sistema** (*Setores*, *Fornecedores*, *Categorias*):
1. Usuário visualiza a listagem com busca rotulada, quantidade de despesas vinculadas e valor total acumulado.
2. Usuários com permissão (`setores_gerenciar`, `fornecedores_gerenciar` ou `categorias_gerenciar`) podem criar, editar e excluir registros com validação inline e preservação do scroll interno e termo buscado.
3. **Botões bloqueados explicativos:** entidades com despesas vinculadas exibem o botão excluir visualmente bloqueado (`aria-disabled="true"`) com explicação do motivo e de como liberar a exclusão.

---

## 8. Jornada 7 — Exportação de Relatórios (PDF, CSV e PNG)

Requer permissão `relatorios_exportar` (para PDF e CSV no servidor):

| Formato | Origem | Comportamento |
|---|---|---|
| **PDF** | `GET /api/exportar-pdf` ou `/api/orcamentos-setor/resumo/exportar-pdf` | Respeita exatamente os filtros ativos e a visão atual; gera PDF em ReportLab (Google Sans), salva cópia com timestamp em `Exportações/` e inicia download. |
| **CSV** | `GET /api/exportar-csv` ou `/api/orcamentos-setor/resumo/exportar-csv` | Exporta UTF-8 com BOM (`utf-8-sig`), separador `;`, valores formatados em pt-BR e células sanitizadas contra *CSV Formula Injection*. |
| **PNG** | Client-side (`html2canvas`) | SweetAlert2 pergunta o escopo da captura (*Dashboard completo*, *Apenas KPIs* ou *Apenas Tabela*) e baixa a imagem PNG diretamente no navegador. |

---

## 9. Jornada 8 — Gestão de Usuários e Identidade da Empresa (Painel Admin)

Exclusivas para usuários com `tipo = 'admin'`:

### 9.1 Gestão de Usuários
1. Abre **Usuários** no Menu do Sistema (`GET /api/usuarios`).
2. Filtra operadores em tempo real por login, nome completo ou e-mail, preservando rolagem e busca após alterações.
3. Pode **Criar**, **Editar**, **Configurar as 8 permissões granulares**, **Disparar Magic Link** em 1 clique, **Definir senha manualmente** ou **Excluir** usuário (com explicação acessível nos botões bloqueados para própria conta ou perfil admin).

### 9.2 Identidade da Empresa
1. Abre **Identidade da Empresa** no Menu do Sistema (`GET /api/configuracao-empresa`).
2. Edita o **Nome da Empresa** (com contador `0/80`) e escolhe entre **10 ícones predefinidos** ou **upload de logo** (PNG/JPG/WebP redimensionado automaticamente), visualizando o resultado ao vivo no banner de pré-visualização.
3. O botão **Salvar Identidade** permanece desativado com dica clara até que haja alteração válida; ao salvar (`PUT /api/configuracao-empresa`), o cabeçalho atualiza imediatamente sem recarregar a página e a tela de login passa a refletir a nova identidade.
4. O botão **Restaurar padrão** fica isolado à esquerda no rodapé e exige confirmação antes de chamar `DELETE /api/configuracao-empresa`.

---

## 10. Jornada 9 — Fluxos CLI (Terminal)

- **Relatório PDF em lote (`python "python sections/main.py"`):** consulta o PostgreSQL diretamente via `database.py`, gera PDF consolidado em `Exportações/` e registra execução em `Logs/`.
- **Redefinição emergencial de senha (`python "python sections/reset_senha.py"`):** solicita o `username`, lê a nova senha sem eco no terminal (`getpass`), aplica hash `bcrypt` (cost 12) e incrementa `session_version`.
