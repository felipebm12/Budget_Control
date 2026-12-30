// ── Utilitários de Formatação e Máscara Monetária ──────────────────────
const fmtMoeda = (val) =>
  "R$ " + Number(val || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function fmtValorMoedaInput(val) {
  const num = Number(val || 0);
  if (!Number.isFinite(num) || num < 0) return "0,00";
  return num.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function parseValorMoedaInput(str) {
  const digitos = String(str ?? "").replace(/\D/g, "").slice(0, 11);
  if (!digitos) return 0;
  return parseInt(digitos, 10) / 100;
}

/**
 * Aplica máscara de moeda padrão brasileiro (centavos e separador de milhar automáticos)
 * e sobreposição imediata ao focar/digitar em qualquer input monetário do sistema.
 */
function vincularMascaraMoeda(input, opcoes = {}) {
  if (!input || input.dataset.mascaraMoedaVinculada === "1") return;
  input.dataset.mascaraMoedaVinculada = "1";

  input.addEventListener("focus", () => {
    input.dataset.sobreporAoDigitar = "1";
    setTimeout(() => input.select(), 0);
  });

  input.addEventListener("mouseup", (e) => {
    if (input.dataset.sobreporAoDigitar === "1") {
      e.preventDefault();
      input.select();
    }
  });

  input.addEventListener("keydown", (e) => {
    if (opcoes.blurNoEnter && e.key === "Enter") {
      e.preventDefault();
      input.blur();
      return;
    }
    if (e.key === "Escape" && typeof opcoes.aoCancelar === "function") {
      e.preventDefault();
      input.dataset.sobreporAoDigitar = "0";
      opcoes.aoCancelar(input);
      return;
    }

    if (input.dataset.sobreporAoDigitar === "1") {
      if (/^[0-9]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        const novoValor = parseInt(e.key, 10) / 100;
        input.value = fmtValorMoedaInput(novoValor);
        input.dataset.sobreporAoDigitar = "0";
        const len = input.value.length;
        input.setSelectionRange(len, len);
        if (typeof opcoes.aoAlterar === "function") opcoes.aoAlterar(input);
        return;
      }
      if (e.key === "Backspace" || e.key === "Delete") {
        e.preventDefault();
        input.value = "0,00";
        input.dataset.sobreporAoDigitar = "0";
        const len = input.value.length;
        input.setSelectionRange(len, len);
        if (typeof opcoes.aoAlterar === "function") opcoes.aoAlterar(input);
        return;
      }
    }
  });

  input.addEventListener("input", (e) => {
    if (input.dataset.sobreporAoDigitar === "1") {
      input.dataset.sobreporAoDigitar = "0";
      if (e.inputType === "insertText" && e.data && /\d/.test(e.data)) {
        const dig = e.data.replace(/\D/g, "").slice(0, 11);
        input.value = fmtValorMoedaInput(dig ? parseInt(dig, 10) / 100 : 0);
      } else {
        input.value = fmtValorMoedaInput(parseValorMoedaInput(input.value));
      }
    } else {
      input.value = fmtValorMoedaInput(parseValorMoedaInput(input.value));
    }
    const len = input.value.length;
    input.setSelectionRange(len, len);
    if (typeof opcoes.aoAlterar === "function") opcoes.aoAlterar(input);
  });

  input.addEventListener("blur", async () => {
    input.dataset.sobreporAoDigitar = "0";
    input.value = fmtValorMoedaInput(parseValorMoedaInput(input.value));
    if (typeof opcoes.aoSair === "function") {
      await opcoes.aoSair(input);
    }
  });
}

const fmtPct = (val) =>
  Number(val || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";

const fmtDataBR = (isoStr) => {
  if (!isoStr) return "";
  const [y, m, d] = isoStr.split("-");
  return `${d}/${m}/${y}`;
};

function obterDataHojeIso() {
  if (typeof Temporal !== "undefined" && Temporal?.Now?.plainDateISO) {
    return Temporal.Now.plainDateISO().toString();
  }
  const hoje = new Date();
  const y = hoje.getFullYear();
  const m = String(hoje.getMonth() + 1).padStart(2, "0");
  const d = String(hoje.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

// ── Lógica de Status do Orçamento ──────────────────────────────────────
function obterStatusOrcamento(percentual, orcado, gasto) {
  const pct = Number(percentual || 0);
  const orc = Number(orcado || 0);
  const gst = Number(gasto || 0);

  // Se orçado é 0 e há gasto registrado, está acima do orçamento
  if (orc <= 0 && gst > 0) {
    return {
      texto: "Acima do orçamento",
      classeBadge: "badge-acima",
      classeDot: "dot-acima",
      classeLinha: "linha-alerta",
      classeProg: "prog-alerta",
      tipo: "acima"
    };
  }

  if (pct >= 100) {
    return {
      texto: "Acima do orçamento",
      classeBadge: "badge-acima",
      classeDot: "dot-acima",
      classeLinha: "linha-alerta",
      classeProg: "prog-alerta",
      tipo: "acima"
    };
  } else if (pct >= 80) {
    return {
      texto: "Perto do orçamento",
      classeBadge: "badge-perto",
      classeDot: "dot-perto",
      classeLinha: "linha-perto",
      classeProg: "prog-perto",
      tipo: "perto"
    };
  } else {
    return {
      texto: "Dentro do orçamento",
      classeBadge: "badge-ok",
      classeDot: "dot-ok",
      classeLinha: "",
      classeProg: "prog-ok",
      tipo: "ok"
    };
  }
}

// ── SweetAlert2 Toast Helper ───────────────────────────────────────────
const Toast = Swal.mixin({
  toast: true,
  position: 'bottom-end',
  showConfirmButton: false,
  timer: 3000,
  timerProgressBar: true,
});

function avisarSucesso(mensagem) {
  Toast.fire({ icon: 'success', title: mensagem });
}

function avisarErro(mensagem) {
  Toast.fire({ icon: 'error', title: mensagem });
}

// ── Validação Inline Explicativa Perto do Campo ────────────────────────
function mostrarErroCampo(campoOuId, mensagem, focar = false) {
  const el = typeof campoOuId === "string" ? document.getElementById(campoOuId) : campoOuId;
  if (!el) return null;

  el.classList.add("campo-invalido");
  el.setAttribute("aria-invalid", "true");

  const ancora = el.closest(".login-input-wrap") || el;
  const errId = `${el.id || "campo"}-erro-inline`;
  let msgEl = ancora.nextElementSibling;
  if (!msgEl || !msgEl.classList.contains("campo-erro-msg")) {
    msgEl = document.createElement("span");
    msgEl.className = "campo-erro-msg";
    msgEl.id = errId;
    msgEl.setAttribute("role", "alert");
    ancora.insertAdjacentElement("afterend", msgEl);
  }
  msgEl.textContent = mensagem;
  el.setAttribute("aria-describedby", msgEl.id);

  if (focar) {
    el.focus();
  }
  return msgEl;
}

function limparErroCampo(campoOuId) {
  const el = typeof campoOuId === "string" ? document.getElementById(campoOuId) : campoOuId;
  if (!el) return;

  el.classList.remove("campo-invalido");
  el.removeAttribute("aria-invalid");
  el.removeAttribute("aria-describedby");

  const ancora = el.closest(".login-input-wrap") || el;
  const msgEl = ancora.nextElementSibling;
  if (msgEl && msgEl.classList.contains("campo-erro-msg")) {
    msgEl.remove();
  }
}

function limparErrosFormulario(container) {
  if (!container) return;
  container.querySelectorAll(".campo-invalido").forEach((el) => {
    el.classList.remove("campo-invalido");
    el.removeAttribute("aria-invalid");
    el.removeAttribute("aria-describedby");
  });
  container.querySelectorAll(".campo-erro-msg").forEach((el) => el.remove());
}

function vincularLimpezaErroAoEditar(container) {
  if (!container || container.dataset.limpezaErroVinculada === "1") return;
  container.dataset.limpezaErroVinculada = "1";
  const limpar = (e) => {
    const alvo = e.target;
    if (alvo && alvo.classList && alvo.classList.contains("campo-invalido")) {
      limparErroCampo(alvo);
    }
  };
  container.addEventListener("input", limpar);
  container.addEventListener("change", limpar);
}

// ── Funções de Ordenação ───────────────────────────────────────────────
const OPCOES_RESUMIDA = [
  { value: "mes_num",    label: "Mês" },
  { value: "orcado",     label: "Orçado" },
  { value: "gasto",      label: "Gasto" },
  { value: "saldo",      label: "Saldo" },
  { value: "percentual", label: "% Utilizado" },
];

const OPCOES_DETALHADA = [
  { value: "data",           label: "Data" },
  { value: "valor",          label: "Valor" },
  { value: "descricao",      label: "Descrição" },
  { value: "setor",          label: "Setor" },
  { value: "setor_destino",  label: "Setor Destino" },
  { value: "fornecedor",     label: "Fornecedor" },
  { value: "categoria",      label: "Categoria" },
  { value: "destino",        label: "Destino" },
];

function configurarSelectOrdenacao(opcoes, campoPadrao, direcaoPadrao) {
  const sel = document.getElementById("sel-ordenar-campo");
  sel.innerHTML = opcoes.map(o => `<option value="${o.value}">${o.label}</option>`).join("");
  estado.ordenacao.campo = campoPadrao;
  estado.ordenacao.direcao = direcaoPadrao;
  sel.value = campoPadrao;
  atualizarControlesOrdenacao();
}

function atualizarControlesOrdenacao() {
  const { campo, direcao } = estado.ordenacao;
  const sel = document.getElementById("sel-ordenar-campo");
  if (sel) sel.value = campo;

  const btn = document.getElementById("btn-toggle-ordem");
  const txt = document.getElementById("txt-ordem-direcao");
  const svg = document.getElementById("svg-ordem-icone");
  if (!btn || !txt || !svg) return;

  if (direcao === "asc") {
    txt.textContent = "Crescente";
    btn.classList.remove("ativo");
    svg.innerHTML = `<line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/>`;
  } else {
    txt.textContent = "Decrescente";
    btn.classList.add("ativo");
    svg.innerHTML = `<line x1="12" y1="5" x2="12" y2="19"/><polyline points="19 12 12 19 5 12"/>`;
  }

  atualizarIndicadoresCabecalhoTabela();
}

function atualizarIndicadoresCabecalhoTabela() {
  const { campo, direcao } = estado.ordenacao;
  document.querySelectorAll("thead th.th-sortable").forEach((th) => {
    const thCampo = th.getAttribute("data-sort");
    const icon = th.querySelector(".th-sort-icon");
    if (thCampo === campo) {
      th.classList.add("sort-ativo");
      if (icon) icon.textContent = direcao === "asc" ? "▲" : "▼";
    } else {
      th.classList.remove("sort-ativo");
      if (icon) icon.textContent = "";
    }
  });
}

function ordenarLista(lista, campo, direcao) {
  return [...lista].sort((a, b) => {
    let va = a[campo];
    let vb = b[campo];

    // Ordenação cronológica por Ano + Mês (ex: Jan/2025..Dez/2025 -> Jan/2026..Dez/2026)
    if (campo === "mes_num") {
      const chaveA = (Number(a.ano) || 0) * 100 + (Number(a.mes_num) || 0);
      const chaveB = (Number(b.ano) || 0) * 100 + (Number(b.mes_num) || 0);
      return direcao === "asc" ? chaveA - chaveB : chaveB - chaveA;
    }

    // Campos numéricos
    if (["orcado", "gasto", "saldo", "percentual", "valor"].includes(campo)) {
      va = Number(va) || 0;
      vb = Number(vb) || 0;
      if (va !== vb) {
        return direcao === "asc" ? va - vb : vb - va;
      }
      // Desempate cronológico quando houver ano/mes_num
      const chaveA = (Number(a.ano) || 0) * 100 + (Number(a.mes_num) || 0);
      const chaveB = (Number(b.ano) || 0) * 100 + (Number(b.mes_num) || 0);
      return chaveA - chaveB;
    }

    // Ordenação por data usando o campo raw (YYYY-MM-DD)
    if (campo === "data") {
      const dataA = a["data_raw"] || va || "";
      const dataB = b["data_raw"] || vb || "";
      return direcao === "asc"
        ? dataA.localeCompare(dataB)
        : dataB.localeCompare(dataA);
    }

    // Campos de texto
    va = String(va || "");
    vb = String(vb || "");
    const cmp = va.localeCompare(vb, "pt-BR", { sensitivity: "base" });
    return direcao === "asc" ? cmp : -cmp;
  });
}

function reaplicarOrdenacaoTabela() {
  const { campo, direcao } = estado.ordenacao;
  const termo = (document.getElementById("filtro-busca-tabela")?.value || "").toLowerCase().trim();

  let lista = estado.despesasLista;
  if (termo) {
    lista = lista.filter(d =>
      d.descricao.toLowerCase().includes(termo) ||
      d.setor.toLowerCase().includes(termo) ||
      (d.setor_destino && d.setor_destino.toLowerCase().includes(termo)) ||
      d.fornecedor.toLowerCase().includes(termo) ||
      d.categoria.toLowerCase().includes(termo) ||
      (d.destino && d.destino.toLowerCase().includes(termo)) ||
      d.data.includes(termo)
    );
  }
  const ordenada = ordenarLista(lista, campo, direcao);
  renderTabelaDetalhada(ordenada);

  if (lista.length === 0) {
    renderCardsDetalheVazio();
  } else {
    renderCardsDetalhe({
      quantidade: lista.length,
      total_gasto: lista.reduce((acc, x) => acc + Number(x.valor || 0), 0),
      despesas: lista
    });
  }
}


function configurarDatasIniciais() {
  const hoje = new Date();
  const y = hoje.getFullYear();
  const m = hoje.getMonth() + 1;
  const ultimoDia = new Date(y, m, 0).getDate();

  estado.dataInicio = `${y}-${String(m).padStart(2, "0")}-01`;
  estado.dataFim = `${y}-${String(m).padStart(2, "0")}-${String(ultimoDia).padStart(2, "0")}`;
  estado.presetAtivo = "este-mes";

  document.getElementById("filtro-data-inicio").value = estado.dataInicio;
  document.getElementById("filtro-data-fim").value = estado.dataFim;
  document.getElementById("desp-data").value = hoje.toISOString().split("T")[0];
}

async function inicializar() {
  configurarDatasIniciais();
  await Promise.all([
    carregarListasAuxiliares(),
    carregarDadosView(),
  ]);
}
