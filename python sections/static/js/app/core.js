// Leitura segura do contexto inicial injetado via <script type="application/json"> (CSP estrita)
const _APP_BOOT = (() => {
  try {
    const el = document.getElementById("app-boot-data");
    return el ? JSON.parse(el.textContent || "{}") : {};
  } catch {
    return {};
  }
})();
const CURRENT_USER_ID = _APP_BOOT.userId ?? null;
const CURRENT_USER_TIPO = _APP_BOOT.userTipo || "";
const CURRENT_USER_PERMISSOES = _APP_BOOT.userPermissoes || {};
const EMPRESA_CONFIG_INICIAL = _APP_BOOT.empresaConfig || {};

// Proteção CSRF automática: anexa X-CSRF-Token em todas as requisições de mutação de mesma origem
(() => {
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (input, init = {}) {
    const method = String(init?.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
    const url = typeof input === "string" ? input : (input instanceof URL ? input.href : input?.url || "");
    const mesmaOrigem = !url || url.startsWith("/") || url.startsWith(window.location.origin);
    if (csrfToken && mesmaOrigem && ["POST", "PUT", "DELETE", "PATCH"].includes(method)) {
      const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : undefined));
      if (!headers.has("X-CSRF-Token")) {
        headers.set("X-CSRF-Token", csrfToken);
      }
      init = { ...init, headers };
    }
    return originalFetch(input, init);
  };
})();

// Delegação centralizada de eventos de clique (substitui atributos onclick inline para CSP sem unsafe-inline)
document.addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-action]");
  if (!btn) return;
  const acao = btn.dataset.action;

  switch (acao) {
    case "limpar-busca-tabela": {
      const i = document.getElementById("filtro-busca-tabela");
      if (i) {
        i.value = "";
        reaplicarOrdenacaoTabela();
        i.focus();
      }
      break;
    }
    case "editar-despesa":
      abrirModalEditarDespesa(Number(btn.dataset.id));
      break;
    case "excluir-despesa":
      confirmarExcluirDespesa(Number(btn.dataset.id), btn.dataset.descricao || "", btn.dataset.valorFmt || "");
      break;
    case "abrir-orcamento-setor":
      abrirOrcamentoSetor(Number(btn.dataset.setorId), btn.dataset.setorNome || "", Number(btn.dataset.ano));
      break;
    case "preset-permissoes":
      aplicarPresetPermissoes(btn.dataset.prefixo || "", btn.dataset.preset || "");
      break;
    case "limpar-busca-usuarios": {
      const i = document.getElementById("busca-usuario-modal");
      if (i) {
        i.value = "";
        renderTabelaUsuariosGestao(estado.usuarios);
        i.focus();
      }
      break;
    }
    case "clicar-alvo": {
      const alvo = document.getElementById(btn.dataset.targetId || "");
      if (alvo) alvo.click();
      break;
    }
    case "gerenciar-permissoes-usuario":
      gerenciarPermissoesUsuario(Number(btn.dataset.id));
      break;
    case "avisar-erro":
      avisarErro(btn.dataset.msg || "Ação não permitida.");
      break;
    case "excluir-usuario":
      confirmarExcluirUsuario(Number(btn.dataset.id), btn.dataset.username || "");
      break;
    case "editar-usuario":
      editarUsuario(
        Number(btn.dataset.id),
        btn.dataset.nome || "",
        btn.dataset.tipo || "usuario",
        btn.dataset.ativo === "true"
      );
      break;
    case "redefinir-senha-usuario":
      redefinirSenhaUsuario(Number(btn.dataset.id), btn.dataset.username || "");
      break;
    case "limpar-busca-setores": {
      const i = document.getElementById("busca-setor-modal");
      if (i) {
        i.value = "";
        renderTabelaSetoresGestao(estado.setores);
        i.focus();
      }
      break;
    }
    case "editar-setor":
      editarSetor(
        Number(btn.dataset.id),
        btn.dataset.nome || "",
        btn.dataset.descricao || "",
        btn.dataset.realizaCompras === "true"
      );
      break;
    case "excluir-setor":
      confirmarExcluirSetor(Number(btn.dataset.id), btn.dataset.nome || "", Number(btn.dataset.qtdDespesas || 0));
      break;
    case "limpar-busca-fornecedores": {
      const i = document.getElementById("busca-fornecedor-modal");
      if (i) {
        i.value = "";
        renderTabelaFornecedoresGestao(estado.fornecedores);
        i.focus();
      }
      break;
    }
    case "editar-fornecedor":
      editarFornecedor(Number(btn.dataset.id), btn.dataset.nome || "", btn.dataset.descricao || "");
      break;
    case "excluir-fornecedor":
      confirmarExcluirFornecedor(Number(btn.dataset.id), btn.dataset.nome || "", Number(btn.dataset.qtdDespesas || 0));
      break;
    case "limpar-busca-categorias": {
      const i = document.getElementById("busca-categoria-modal");
      if (i) {
        i.value = "";
        renderTabelaCategoriasGestao(estado.categorias);
        i.focus();
      }
      break;
    }
    case "editar-categoria":
      editarCategoria(Number(btn.dataset.id), btn.dataset.nome || "", btn.dataset.descricao || "");
      break;
    case "excluir-categoria":
      confirmarExcluirCategoria(Number(btn.dataset.id), btn.dataset.nome || "", Number(btn.dataset.qtdDespesas || 0));
      break;
    default:
      break;
  }
});

const CATALOGO_PERMISSOES = [
  { chave: "despesas_criar", titulo: "Cadastrar Despesas", desc: "Registrar novos lançamentos financeiros", grupo: "Despesas", padrao: true },
  { chave: "despesas_editar", titulo: "Editar Despesas", desc: "Alterar lançamentos existentes", grupo: "Despesas", padrao: true },
  { chave: "despesas_excluir", titulo: "Excluir Despesas", desc: "Remover lançamentos individuais", grupo: "Despesas", padrao: false },
  { chave: "setores_gerenciar", titulo: "Gerenciar Setores", desc: "Criar, editar e excluir setores/departamentos", grupo: "Cadastros", padrao: false },
  { chave: "fornecedores_gerenciar", titulo: "Gerenciar Fornecedores", desc: "Criar, editar e excluir fornecedores", grupo: "Cadastros", padrao: false },
  { chave: "categorias_gerenciar", titulo: "Gerenciar Categorias", desc: "Criar, editar e excluir categorias/rubricas", grupo: "Cadastros", padrao: false },
  { chave: "orcamentos_editar", titulo: "Definir Orçamentos por Setor", desc: "Criar e alterar limites mensais de orçamento", grupo: "Orçamentos & Relatórios", padrao: false },
  { chave: "relatorios_exportar", titulo: "Exportar Relatórios (PDF / CSV / Imagem)", desc: "Baixar relatórios em PDF, planilhas CSV e capturas em imagem", grupo: "Orçamentos & Relatórios", padrao: true },
];

function temPermissao(chave) {
  if (CURRENT_USER_TIPO === "admin") return true;
  return Boolean(CURRENT_USER_PERMISSOES && CURRENT_USER_PERMISSOES[chave]);
}

function aplicarPermissoesInterface() {
  const podeCriarDespesa = temPermissao("despesas_criar");
  const btnMenuDespesa = document.getElementById("btn-abrir-modal-despesa");
  const btnAtalhoDespesa = document.getElementById("btn-atalho-nova-despesa");
  if (btnMenuDespesa) btnMenuDespesa.style.display = podeCriarDespesa ? "" : "none";
  if (btnAtalhoDespesa) btnAtalhoDespesa.style.display = podeCriarDespesa ? "" : "none";

  const btnNovoSetor = document.getElementById("btn-abrir-novo-setor-inline");
  if (btnNovoSetor) btnNovoSetor.style.display = temPermissao("setores_gerenciar") ? "" : "none";

  const btnNovoForn = document.getElementById("btn-abrir-novo-fornecedor-inline");
  if (btnNovoForn) btnNovoForn.style.display = temPermissao("fornecedores_gerenciar") ? "" : "none";

  const btnNovaCat = document.getElementById("btn-abrir-nova-categoria-inline");
  if (btnNovaCat) btnNovaCat.style.display = temPermissao("categorias_gerenciar") ? "" : "none";

  const podeExportar = temPermissao("relatorios_exportar");
  const grupoRelatorios = document.getElementById("sidebar-grupo-relatorios");
  const btnExportarPdf = document.getElementById("btn-exportar-pdf");
  const btnExportarCsv = document.getElementById("btn-exportar-csv");
  const btnExportarImagem = document.getElementById("btn-exportar-imagem");
  const boxExportarResumoSetor = document.getElementById("box-exportar-resumo-setor");
  if (grupoRelatorios) grupoRelatorios.style.display = podeExportar ? "" : "none";
  if (btnExportarPdf) btnExportarPdf.style.display = podeExportar ? "" : "none";
  if (btnExportarCsv) btnExportarCsv.style.display = podeExportar ? "" : "none";
  if (btnExportarImagem) btnExportarImagem.style.display = podeExportar ? "" : "none";
  if (boxExportarResumoSetor) boxExportarResumoSetor.style.display = podeExportar ? "flex" : "none";
}

// ── Estado Global ──────────────────────────────────────────────────────
const estado = {
  dataInicio: "",
  dataFim: "",
  presetAtivo: "este-mes",
  setorId: 0,
  setorDestinoId: 0,
  fornecedorId: 0,
  categoriaId: 0,
  visao: "resumida",
  dadosResumo: null,
  despesasLista: [],
  setores: [],
  fornecedores: [],
  categorias: [],
  usuarios: [],
  ordenacao: { campo: "data", direcao: "desc" },
  scrollPorVisao: { resumida: 0, detalhada: 0 },
};
