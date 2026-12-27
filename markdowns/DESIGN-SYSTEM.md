# Design System — BudgetControl SaaS

> **Fonte principal de estilos:** `python sections/static/css/style.css` (manifesto modular que importa `base/`, `layout/` e `components/`, com `pages/auth.css` para telas de autenticação)  
> **Fontes locais:** `python sections/fonts/GoogleSans-Regular.ttf` e `GoogleSans-Bold.ttf`  
> **Paleta de relatórios PDF:** `python sections/report.py`

---

## 1. Direção Visual

O BudgetControl SaaS adota a linguagem visual **"Painel Operacional Corporativo"**, orientada a clareza financeira, leitura rápida de grandes volumes numéricos e baixa fadiga visual:

- **Identidade corporativa em terracota (`#d9642b`):** o cabeçalho principal utiliza degradê corporativo a partir de `#d9642b`, enquanto os textos e títulos sobre superfícies claras utilizam neutro escuro (`#231e1b`) para preservar conforto de leitura, reservando `#d9642b` para botões primários, estados ativos, bordas de foco e destaques pontuais.
- **Telas de autenticação leves:** fundo suave em degradê pêssego/creme (`#f7e4d9` -> `#fbf5f0` -> `#fdfaf7`) com card branco elevado, título em neutro escuro (`#231e1b`), botão principal em `#d9642b` e logo/nome sincronizados com a identidade da empresa.
- **Semântica objetiva por cor:** verde para criação de despesa e status saudável; âmbar para atenção preventiva e setores; vermelho para estouro orçamentário e ações destrutivas; azul para edição e fornecedores; roxo para categorias/rubricas.
- **Precisão numérica:** valores monetários e percentuais usam `font-variant-numeric: tabular-nums` para alinhamento vertical perfeito em tabelas e KPIs.
- **Elevação contida:** bordas sutis de `1px` combinadas com sombras neutras quentes (`rgba(35, 30, 27, ...)`) e `color-scheme: light`.

---

## 2. Paleta de Cores

### 2.1 Tokens Ativos da Interface Web (`static/css/base/tokens.css` e `static/css/base/refinamento.css`)

> **Importante:** `tokens.css` e `refinamento.css` (importado por último em `style.css`) compartilham a paleta oficial baseada em `#d9642b`. Toda nova feature deve utilizar exclusivamente os tokens CSS abaixo.

#### Cores de Marca e Ação
| Token CSS | Valor Hex | Uso Principal |
|---|---|---|
| `--primaria` | `#d9642b` | Cabeçalho principal (degradê até `#bd521e`), botões primários, presets ativos, foco de campos e badges de seleção |
| `--primaria-hover` | `#b8501f` | Hover de botões primários, coluna ordenada ativa e texto sobre `--primaria-light` |
| `--primaria-dark` | `#8f3b14` | Contraste profundo para seleção de texto e sombras quentes |
| `--primaria-light` | `#fdf0e8` | Fundo de destaque suave, abas ativas, coluna ordenada ativa e botão de filtros ativo |
| `--primaria-border` | `#f0b899` | Borda de realce quente em cards, filtros ativos e opções de ícone |
| `--verde` | `#16845b` | CTA "Nova Despesa", status *Dentro do orçamento*, avatar do usuário |
| `--verde-hover` | `#0f6b49` | Hover do CTA verde e texto de status positivo |
| `--verde-bg` | `#e5f5ed` | Fundo de badges/tags verdes e item destaque do menu |

#### Cores Semânticas e de Entidades
| Token CSS | Valor Hex | Uso Principal |
|---|---|---|
| `--vermelho` | `#c53030` | Alerta *Acima do orçamento*, exclusão, validação inline, Zona de Perigo |
| `--vermelho-bg` | `#fdecec` | Fundo de tags de estouro, botões de exclusão e item perigoso no menu |
| `--azul` | `#2563a6` | Tags de **Fornecedor** e botão editar |
| `--azul-bg` | `#e7f0fa` | Fundo de `.badge-fornecedor` e `.btn-icone-edit` |
| `--roxo` | `#6d46c4` | Tags de **Categoria (Rubrica)** |
| `--roxo-bg` | `#f1ecfd` | Fundo de `.badge-categoria` |
| `--ambar` | `#b45309` | Tags de **Setor** / **Setor Destino** e alerta *Perto do orçamento* |
| `--ambar-bg` | `#fef3c7` | Fundo de `.badge-setor` e destaque preventivo |

#### Escala Neutra Quente e Superfícies
| Token CSS | Valor Hex | Uso Principal |
|---|---|---|
| `--branco` | `#ffffff` | Superfície de cards, modais, toolbar, tabelas e inputs |
| *(body background)* | `#faf7f5` | Fundo geral da aplicação |
| `--cinza-50` | `#fcfaf8` | Superfícies secundárias e cabeçalhos sutis (`#faf6f3` em `thead`) |
| `--cinza-100` | `#f4efec` | Fundos de agrupamento leve |
| `--cinza-200` | `#e7dfd9` | Bordas de cards, divisores, trilho da barra de progresso |
| `--cinza-300` | `#d5c9c1` | Bordas de inputs e botões outline |
| `--cinza-400` | `#786d66` | Placeholders, ícones secundários, textos auxiliares |
| `--cinza-600` | `#574e48` | Subtítulos de KPI, cabeçalhos de tabela (`thead th`), descrições |
| `--cinza-700` | `#3d3632` | Textos de controles e labels |
| `--cinza-800` | `#231e1b` | Texto principal, títulos e links de mês em repouso |

### 2.2 Paleta e Estrutura de Relatórios PDF (`python sections/report.py`)
Os 3 relatórios PDF gerados pelo ReportLab (**Visão Resumida**, **Relatório Detalhado** e **Resumo por Setor**) seguem a mesma paleta terracota e escala neutra quente da interface web:
- **Identidade centralizada no topo:** faixa decorativa superior em `#D9642B` (`3 pt`), logo enviada em PNG/JPG/WebP preservando proporção (ou emblema vetorial `#D9642B` dos 10 ícones predefinidos), nome da empresa em caixa alta (`#B8501F`), título em `#231E1B`, subtítulo e divisória terracota (`1.2 pt`), além de faixa opcional de filtros ativos.
- **Cards executivos (KPIs):** 4 indicadores acima da tabela em fundo `#FAF7F5`, borda `#E7DFD9` e barra superior semântica (`#2563A6`, `#D9642B`, `#16845B` ou cor de status).
- **Cabeçalho da tabela (`COR_PRIMARIA`):** `#D9642B` com linha inferior `#B8501F` e repetição automática em todas as páginas (`repeatRows=1`).
- **Linha de totalização (`COR_TOTAL_BG` / `COR_PRIMARIA_E`):** `#FDF0E8` com linha superior `#B8501F` (`1.2 pt`).
- **Zebrado (`COR_ZEBRA`):** `#FCFAF8` | **Grade (`COR_GRADE`):** `#E7DFD9` | **Borda externa (`COR_BORDA_FORTE`):** `#D5C9C1`.
- **Status no PDF:** OK `#E5F5ED` (texto `#0F6B49`), Perto `#FEF3C7` (texto `#B45309`), Alerta `#FDECEC` (texto `#C53030`), Sem orçamento `#574E48` / `#786D66`.
- **Rodapé institucional:** divisória `#E7DFD9` com nome da empresa, título curto do relatório, data/hora de geração e numeração `"Página X de Y"`.

---

## 3. Tipografia e Medida de Leitura

### 3.1 Família Tipográfica
- **Fonte primária:** `"Google Sans"` (auto-hospedada em `python sections/fonts/` e servida via `/fonts/` com `font-display: swap`).
- **Fallback:** `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`.
- **Cobertura total:** aplicada também a elementos nativos (`button`, `input`, `select`, `textarea`, `option`) e modais SweetAlert2 (`.swal2-*`).
- **PDFs:** mesma família *Google Sans* registrada no ReportLab via `python sections/pdf_fonts.py`.

### 3.2 Limite na Largura de Texto
- Textos corridos, instruções de modais, subtítulos de painéis e mensagens de estado vazio/erro respeitam **`max-width: 65ch`** e `line-height: 1.5–1.55` para leitura confortável em telas largas.

### 3.3 Escala Tipográfica e Pesos
| Elemento | Tamanho | Peso | Tracking / Detalhes |
|---|---|---|---|
| Valor de KPI (`.card-valor`) | `1.65rem` (`1.3rem` mobile) | `700` | `letter-spacing: -0.025em`, `tabular-nums` |
| Título da marca no Header | `1.125rem` | `700` | `letter-spacing: -0.015em`, `line-height: 1.2` |
| Título de painel (`.painel-titulo-box h2`) | `1.06rem` | `700` | `letter-spacing: -0.012em` |
| Botão CTA / Padrão (`.btn`) | `0.84rem` – `0.88rem` | `600` – `700` | `white-space: nowrap` |
| Corpo / Células de tabela | `0.82rem` – `0.88rem` | `400` – `600` | `tabular-nums` nas tabelas |
| Labels e cabeçalhos de tabela (`thead th`, `.card-label`) | `0.70rem` – `0.78rem` | `600` – `700` | `uppercase`, `letter-spacing: 0.04em` – `0.075em` |
| Badges, tags e subtítulos | `0.68rem` – `0.80rem` | `400` – `700` | `line-height: 1.25` – `1.55` |

---

## 4. Espaçamento, Grid e Responsividade

### 4.1 Container e Ritmo Espacial
- **Largura máxima:** `1360px` (`.header-content`, `.toolbar-container`, `main`), centralizado horizontalmente.
- **Alinhamento de controles da tabela:** busca (`.busca-input`), grupo de ordenação (`.grupo-ordenacao`) e CTA `+ Nova Despesa` possuem altura padronizada em `40px` (com controles internos de ordenação em `30px`).

### 4.2 Breakpoints Responsivos
| Breakpoint | Alvo | Comportamento |
|---|---|---|
| `> 768px` | Desktop | Layout completo até `1360px`, grid de KPIs em 4 colunas fluidas, barra de filtros em linha. |
| `<= 768px` | Tablet / Mobile | Header com padding `1rem`, `.cards-grid` em `repeat(2, minmax(0, 1fr))`, `.card-valor` em `1.3rem`, `.painel-header` empilhado. |
| `<= 480px` | Mobile compacto | Subtítulo do header oculto, `.cards-grid` em `1fr`, campos de filtro em `100%` de largura, `.view-btn` compacto. |

---

## 5. Diretrizes de UI e UX Aplicadas

Os 10 padrões de usabilidade abaixo fazem parte do contrato visual do produto:

1. **Botão principal no mesmo lugar:** em todos os modais HTML e diálogos SweetAlert2 (`reverseButtons: true`), `Cancelar` fica à esquerda e a ação principal à direita.
2. **Rótulo visível acima do campo:** todos os campos de formulário, barra de filtros e campos de busca possuem `<label>` visível posicionado acima do input/select.
3. **Erro explicativo perto do campo:** validação inline via `mostrarErroCampo()` (`.campo-invalido` + `.campo-erro-msg` com `role="alert"` e `aria-invalid="true"`), limpa automaticamente ao editar o campo.
4. **Manter a posição na lista:** reloads pós-edição/exclusão preservam `window.scrollY`, busca ativa e destacam brevemente a linha alterada (`.linha-destacada-retorno`); modais com rolagem interna preservam `scrollTop` e busca ativa.
5. **Progresso em várias etapas:** steppers de 3 etapas nos fluxos sequenciais de **Recuperação de Senha** (`redefinir_senha.html`) e **Orçamento por Setor** (`orcamento_setor.html`).
6. **Seleção óbvia além da cor:** atalhos de data, alternador de visão, abas de orçamento e seletor de ícones da empresa combinam marcador estrutural (check / ponto / borda) com atributos `aria-pressed` ou `aria-selected`.
7. **Separação de ações destrutivas:** botões de exclusão nas tabelas são isolados por `.acoes-tabela-perigo` (margem e divisória lateral); `Limpar Despesas` fica na seção dedicada **Zona de Perigo** do menu; `Restaurar padrão` fica isolado à esquerda no rodapé do modal de Identidade da Empresa.
8. **Tela vazia informativa:** componente `.empty-state-card` explicando o motivo da ausência de dados e oferecendo botões diretos de próximo passo (`Limpar filtros`, `Limpar busca`, `Ver todo o período`, `+ Nova Despesa` / `+ Novo ...`).
9. **Explicação de botão desativado:** dicas visíveis próximas ao botão desativado (`#orc-dica-carregar`, `#emp-dica-salvar`) e tooltips acessíveis `[data-motivo-bloqueio]` (hover e `:focus-visible`) em botões bloqueados de tabelas.
10. **Limite na largura do texto:** textos corridos e descrições limitados a `65ch`.

---

## 6. Catálogo de Componentes de UI

1. **Header Corporativo (`header`)**: logo/ícone dinâmico (`empresa_icone.html`), título da empresa configurado e legenda *"Gestão empresarial de despesas"*; menu suspenso categorizado, badge do usuário autenticado e botão **Sair**.
2. **Toolbar de Filtros (`.toolbar`)**: campos *Data inicial* / *Data final* com rótulos acima, botão **Filtros** (`aria-expanded`), alternador de visão (**Resumida** / **Detalhada**), atalhos de período e gaveta retrátil.
3. **Cards de KPI (`.cards-grid` / `.card`)**: altura mínima `142px`, ícone contextual, valor tabular e barra de progresso.
4. **Painel de Tabela (`.painel-tabela`)**: cabeçalho com busca rotulada, ordenação alinhada (`40px`), CTA `+ Nova Despesa` (`40px`), estados vazios informativos (`.empty-state-card`) e ações separadas (`.acoes-tabela`).
5. **Modais e Diálogos**: Despesa (nova/editar), Setores, Fornecedores, Categorias, Orçamento por Setor (stepper 3 etapas + grade 12 meses + resumo), Usuários (com cabeçalho fixo no topo e coluna **Ações** fixa à direita via `position: sticky` para acesso direto sem rolagem horizontal), Identidade da Empresa (pré-visualização ao vivo + 10 ícones + upload de logo) e SweetAlert2.
6. **Telas de Autenticação (`login.html`, `redefinir_senha.html`)**: fundo suave pêssego/creme, card branco com logo/nome da empresa, legenda *"Gestão empresarial de despesas"*, validação inline e stepper na recuperação de senha.

---

## 7. Acessibilidade (a11y)

- **Foco visível consistente** via `:focus-visible` (`outline: 3px solid rgba(217, 100, 43, .35)`).
- **Navegação por teclado:** fechamento de dropdowns e modais com `Esc`; salvamento na grade de orçamento com `Enter`; tooltips de botões bloqueados acessíveis via `:focus-visible`.
- **Atributos ARIA:** `aria-pressed`, `aria-expanded`, `aria-selected`, `aria-invalid`, `aria-describedby`, `aria-disabled`, `role="tablist"`/`"tab"`/`"alert"`.
- **Semântica HTML5:** `<header>`, `<nav>`, `<main>`, `<table>`, `<label>` sempre associado e `<footer>`.
