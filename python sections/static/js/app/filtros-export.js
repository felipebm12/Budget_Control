// ── Estados Auxiliares ─────────────────────────────────────────────────
function mostrarLoading() {
  document.getElementById("estado-loading").style.display = "";
  document.getElementById("estado-erro").style.display = "none";
  document.getElementById("estado-vazio").style.display = "none";
  document.getElementById("wrap-tabela-resumo").style.display = "none";
  document.getElementById("wrap-tabela-detalhada").style.display = "none";
}

function mostrarErro(msg) {
  document.getElementById("estado-loading").style.display = "none";
  document.getElementById("estado-vazio").style.display = "none";
  document.getElementById("wrap-tabela-resumo").style.display = "none";
  document.getElementById("wrap-tabela-detalhada").style.display = "none";
  document.getElementById("erro-detalhe").textContent = msg;
  document.getElementById("estado-erro").style.display = "";
}

function mostrarVazio() {
  document.getElementById("estado-loading").style.display = "none";
  document.getElementById("estado-erro").style.display = "none";
  document.getElementById("wrap-tabela-resumo").style.display = "none";
  document.getElementById("wrap-tabela-detalhada").style.display = "none";

  const tituloEl = document.getElementById("vazio-titulo");
  const descEl = document.getElementById("vazio-desc");
  const acoesEl = document.getElementById("vazio-acoes");

  if (tituloEl && descEl && acoesEl) {
    const temFiltrosAvancados = estado.setorId > 0 || estado.setorDestinoId > 0 || estado.fornecedorId > 0 || estado.categoriaId > 0;
    const ehTodoPeriodo = estado.presetAtivo === "todos";

    if (temFiltrosAvancados) {
      tituloEl.textContent = "Nenhum registro encontrado para os filtros ativos";
      descEl.textContent = "Os filtros selecionados (setor, destino, fornecedor ou categoria) não retornaram despesas neste período. Remova os filtros ou amplie a data.";
    } else if (!ehTodoPeriodo) {
      tituloEl.textContent = `Nenhum lançamento entre ${fmtDataBR(estado.dataInicio)} e ${fmtDataBR(estado.dataFim)}`;
      descEl.textContent = "Não há despesas registradas neste intervalo de datas. Você pode consultar todo o período ou cadastrar uma nova despesa.";
    } else {
      tituloEl.textContent = "Nenhuma despesa cadastrada ainda";
      descEl.textContent = "Comece registrando sua primeira despesa empresarial para acompanhar orçamentos, saldos e indicadores.";
    }

    acoesEl.innerHTML = "";
    if (temFiltrosAvancados) {
      const btnLimpar = document.createElement("button");
      btnLimpar.type = "button";
      btnLimpar.className = "btn btn-outline";
      btnLimpar.textContent = "Limpar filtros";
      btnLimpar.addEventListener("click", () => document.getElementById("btn-limpar-filtros-avancados")?.click());
      acoesEl.appendChild(btnLimpar);
    }
    if (!ehTodoPeriodo) {
      const btnTodos = document.createElement("button");
      btnTodos.type = "button";
      btnTodos.className = "btn btn-outline";
      btnTodos.textContent = "Ver todo o período";
      btnTodos.addEventListener("click", () => document.querySelector('.btn-preset[data-preset="todos"]')?.click());
      acoesEl.appendChild(btnTodos);
    }
    if (temPermissao("despesas_criar")) {
      const btnNova = document.createElement("button");
      btnNova.type = "button";
      btnNova.className = "btn btn-cadastrar-despesa";
      btnNova.textContent = "+ Nova Despesa";
      btnNova.addEventListener("click", () => abrirModalNovaDespesa());
      acoesEl.appendChild(btnNova);
    }
  }

  document.getElementById("estado-vazio").style.display = "";
}

// ── Eventos de Filtro e Presets ────────────────────────────────────────
document.getElementById("filtro-data-inicio").addEventListener("change", (e) => {
  estado.dataInicio = e.target.value;
  desmarcarPresets();
  carregarDadosView();
});

document.getElementById("filtro-data-fim").addEventListener("change", (e) => {
  estado.dataFim = e.target.value;
  desmarcarPresets();
  carregarDadosView();
});

function atualizarBadgeFiltros() {
  let ativos = 0;
  if (estado.setorId > 0) ativos++;
  if (estado.setorDestinoId > 0) ativos++;
  if (estado.fornecedorId > 0) ativos++;
  if (estado.categoriaId > 0) ativos++;

  const btnToggle = document.getElementById("btn-toggle-filtros");
  const badge = document.getElementById("badge-filtro-cont");

  if (badge && btnToggle) {
    if (ativos > 0) {
      badge.textContent = ativos;
      badge.style.display = "inline-block";
      btnToggle.classList.add("com-filtro");
    } else {
      badge.style.display = "none";
      btnToggle.classList.remove("com-filtro");
    }
  }
}

// Toggle Gaveta de Filtros Avançados
const btnToggleFiltros = document.getElementById("btn-toggle-filtros");
const painelFiltros = document.getElementById("painel-filtros-avancados");
if (btnToggleFiltros && painelFiltros) {
  btnToggleFiltros.addEventListener("click", () => {
    const aberto = painelFiltros.classList.toggle("aberto");
    btnToggleFiltros.classList.toggle("aberto", aberto);
    btnToggleFiltros.setAttribute("aria-expanded", aberto ? "true" : "false");
  });
}

// Botão Limpar Filtros da Gaveta
document.getElementById("btn-limpar-filtros-avancados")?.addEventListener("click", () => {
  estado.setorId = 0;
  estado.setorDestinoId = 0;
  estado.fornecedorId = 0;
  estado.categoriaId = 0;
  document.getElementById("filtro-setor").value = "0";
  document.getElementById("filtro-setor-destino").value = "0";
  document.getElementById("filtro-fornecedor").value = "0";
  document.getElementById("filtro-categoria").value = "0";
  atualizarBadgeFiltros();
  carregarDadosView();
});

document.getElementById("filtro-setor").addEventListener("change", (e) => {
  estado.setorId = parseInt(e.target.value, 10);
  atualizarBadgeFiltros();
  carregarDadosView();
});

document.getElementById("filtro-setor-destino").addEventListener("change", (e) => {
  estado.setorDestinoId = parseInt(e.target.value, 10);
  atualizarBadgeFiltros();
  carregarDadosView();
});

document.getElementById("filtro-fornecedor").addEventListener("change", (e) => {
  estado.fornecedorId = parseInt(e.target.value, 10);
  atualizarBadgeFiltros();
  carregarDadosView();
});

document.getElementById("filtro-categoria").addEventListener("change", (e) => {
  estado.categoriaId = parseInt(e.target.value, 10);
  atualizarBadgeFiltros();
  carregarDadosView();
});

let _requisicaoPeriodoSeq = 0;

function desmarcarPresets() {
  _requisicaoPeriodoSeq++;
  estado.presetAtivo = null;
  document.querySelectorAll(".btn-preset").forEach((btn) => {
    btn.classList.remove("ativo");
    btn.setAttribute("aria-pressed", "false");
  });
}

async function aplicarPeriodoTotalDespesas(opcoes = {}) {
  const { silencioso = false, notificarVazio = false } = opcoes;
  const reqSeq = ++_requisicaoPeriodoSeq;

  if (!silencioso) {
    mostrarLoading();
  }

  try {
    const res = await fetch("/api/despesas/periodo");
    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }

    if (reqSeq !== _requisicaoPeriodoSeq || estado.presetAtivo !== "todos") {
      return false;
    }

    if (!res.ok || data.erro) {
      const msgErro = data.erro || "Falha ao consultar o período das despesas.";
      if (!silencioso) {
        mostrarErro(msgErro);
      } else {
        avisarErro(msgErro);
      }
      return false;
    }

    if (data.data_inicio && data.data_fim) {
      estado.dataInicio = data.data_inicio;
      estado.dataFim = data.data_fim;
    } else {
      const hojeIso = obterDataHojeIso();
      estado.dataInicio = hojeIso;
      estado.dataFim = hojeIso;
      if (notificarVazio && estado.visao === "resumida") {
        Toast.fire({ icon: "info", title: "Nenhuma despesa cadastrada ainda." });
      }
    }

    document.getElementById("filtro-data-inicio").value = estado.dataInicio;
    document.getElementById("filtro-data-fim").value = estado.dataFim;
    return true;
  } catch (e) {
    if (reqSeq !== _requisicaoPeriodoSeq || estado.presetAtivo !== "todos") {
      return false;
    }
    const msgErro = "Falha ao comunicar com o servidor: " + e.message;
    if (!silencioso) {
      mostrarErro(msgErro);
    } else {
      avisarErro(msgErro);
    }
    return false;
  }
}

async function sincronizarPeriodoTodoSeAtivo(opcoes = {}) {
  if (estado.presetAtivo !== "todos") return true;
  return aplicarPeriodoTotalDespesas({ silencioso: true, notificarVazio: false, ...opcoes });
}

// Atalhos Rápidos de Data
document.querySelectorAll(".btn-preset").forEach((btn) => {
  btn.addEventListener("click", async () => {
    desmarcarPresets();
    btn.classList.add("ativo");
    btn.setAttribute("aria-pressed", "true");

    const tipo = btn.getAttribute("data-preset");
    estado.presetAtivo = tipo;

    if (tipo === "todos") {
      const ok = await aplicarPeriodoTotalDespesas({ silencioso: false, notificarVazio: true });
      if (ok) {
        await carregarDadosView();
      }
      return;
    }

    const hoje = new Date();
    const y = hoje.getFullYear();
    const m = hoje.getMonth() + 1;

    if (tipo === "este-mes") {
      const ultimoDia = new Date(y, m, 0).getDate();
      estado.dataInicio = `${y}-${String(m).padStart(2, "0")}-01`;
      estado.dataFim = `${y}-${String(m).padStart(2, "0")}-${String(ultimoDia).padStart(2, "0")}`;
    } else if (tipo === "mes-anterior") {
      const anoPrev = m === 1 ? y - 1 : y;
      const mesPrev = m === 1 ? 12 : m - 1;
      const ultimoDia = new Date(anoPrev, mesPrev, 0).getDate();
      estado.dataInicio = `${anoPrev}-${String(mesPrev).padStart(2, "0")}-01`;
      estado.dataFim = `${anoPrev}-${String(mesPrev).padStart(2, "0")}-${String(ultimoDia).padStart(2, "0")}`;
    } else if (tipo === "este-ano" || tipo === "ano-2026") {
      estado.dataInicio = `${y}-01-01`;
      estado.dataFim = `${y}-12-31`;
    } else if (tipo === "ano-anterior" || tipo === "ano-2025") {
      const anoPrev = y - 1;
      estado.dataInicio = `${anoPrev}-01-01`;
      estado.dataFim = `${anoPrev}-12-31`;
    }

    document.getElementById("filtro-data-inicio").value = estado.dataInicio;
    document.getElementById("filtro-data-fim").value = estado.dataFim;
    carregarDadosView();
  });
});

// Alternador de Visão
document.getElementById("btn-visao-resumo").addEventListener("click", () => {
  if (estado.visao === "resumida") return;
  estado.scrollPorVisao.detalhada = window.scrollY;
  estado.visao = "resumida";
  const btnRes = document.getElementById("btn-visao-resumo");
  const btnDet = document.getElementById("btn-visao-detalhada");
  btnRes.classList.add("ativo");
  btnRes.setAttribute("aria-pressed", "true");
  btnDet.classList.remove("ativo");
  btnDet.setAttribute("aria-pressed", "false");
  carregarDadosView({ restaurarScrollY: estado.scrollPorVisao.resumida });
});

document.getElementById("btn-visao-detalhada").addEventListener("click", () => {
  if (estado.visao === "detalhada") return;
  estado.scrollPorVisao.resumida = window.scrollY;
  estado.visao = "detalhada";
  const btnRes = document.getElementById("btn-visao-resumo");
  const btnDet = document.getElementById("btn-visao-detalhada");
  btnDet.classList.add("ativo");
  btnDet.setAttribute("aria-pressed", "true");
  btnRes.classList.remove("ativo");
  btnRes.setAttribute("aria-pressed", "false");
  carregarDadosView({ restaurarScrollY: estado.scrollPorVisao.detalhada });
});

// Busca instantânea na tabela detalhada (com debounce de 150ms, mantém ordenação ativa)
let _timerBuscaTabela = null;
document.getElementById("filtro-busca-tabela").addEventListener("input", () => {
  clearTimeout(_timerBuscaTabela);
  _timerBuscaTabela = setTimeout(() => {
    reaplicarOrdenacaoTabela();
  }, 150);
});

// ── Controles de Ordenação ─────────────────────────────────────────────
document.getElementById("btn-toggle-ordem").addEventListener("click", () => {
  estado.ordenacao.direcao = estado.ordenacao.direcao === "asc" ? "desc" : "asc";
  atualizarControlesOrdenacao();
  if (estado.visao === "detalhada") {
    reaplicarOrdenacaoTabela();
  } else if (estado.dadosResumo && estado.dadosResumo.meses) {
    const { campo, direcao } = estado.ordenacao;
    renderTabelaResumo(ordenarLista(estado.dadosResumo.meses, campo, direcao));
  }
});

document.getElementById("sel-ordenar-campo").addEventListener("change", (e) => {
  estado.ordenacao.campo = e.target.value;
  atualizarControlesOrdenacao();
  if (estado.visao === "detalhada") {
    reaplicarOrdenacaoTabela();
  } else if (estado.dadosResumo && estado.dadosResumo.meses) {
    const { campo, direcao } = estado.ordenacao;
    renderTabelaResumo(ordenarLista(estado.dadosResumo.meses, campo, direcao));
  }
});

// Clique nos cabeçalhos das colunas
document.querySelectorAll("thead th.th-sortable").forEach((th) => {
  th.addEventListener("click", () => {
    const campoCabecalho = th.getAttribute("data-sort");
    if (estado.ordenacao.campo === campoCabecalho) {
      // Mesma coluna: inverte direção
      estado.ordenacao.direcao = estado.ordenacao.direcao === "asc" ? "desc" : "asc";
    } else {
      // Nova coluna: define campo, começa decrescente (exceto mês que começa crescente)
      estado.ordenacao.campo = campoCabecalho;
      estado.ordenacao.direcao = campoCabecalho === "mes_num" ? "asc" : "desc";
    }
    atualizarControlesOrdenacao();
    if (estado.visao === "detalhada") {
      reaplicarOrdenacaoTabela();
    } else if (estado.dadosResumo && estado.dadosResumo.meses) {
      const { campo, direcao } = estado.ordenacao;
      renderTabelaResumo(ordenarLista(estado.dadosResumo.meses, campo, direcao));
    }
  });
});

// ── Exportação de PDF, CSV e Imagem (PNG) ─────────────────────────────
document.getElementById("btn-exportar-pdf").addEventListener("click", () => {
  const url = `/api/exportar-pdf?${montarQueryParams()}&visao=${estado.visao}`;
  avisarSucesso("Gerando arquivo PDF do período selecionado...");
  window.location.href = url;
});

document.getElementById("btn-exportar-csv")?.addEventListener("click", () => {
  const url = `/api/exportar-csv?${montarQueryParams()}`;
  avisarSucesso("Gerando planilha CSV das despesas do período...");
  window.location.href = url;
});

function gerarTimestampArquivo() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
}

async function perguntarOpcaoExportacaoImagem(opcoes) {
  let selecionada = opcoes[0].valor;
  const cardsHtml = opcoes.map((op, idx) => `
    <label class="swal-opcao-img-card" data-valor="${escapeHtml(op.valor)}" style="
      display:flex; align-items:flex-start; gap:.85rem; padding:.95rem 1rem;
      border:2px solid ${idx === 0 ? 'var(--primaria)' : 'var(--cinza-200)'};
      background:${idx === 0 ? 'var(--primaria-light)' : 'var(--branco)'};
      border-radius:10px; cursor:pointer; text-align:left; transition:all .15s ease;
    ">
      <input type="radio" name="swal-modo-imagem" value="${escapeHtml(op.valor)}" ${idx === 0 ? "checked" : ""} style="margin-top:.22rem; accent-color:var(--primaria); transform:scale(1.15); cursor:pointer;" />
      <div style="display:flex; flex-direction:column; gap:.2rem;">
        <span style="font-weight:700; font-size:.92rem; color:var(--cinza-800);">${escapeHtml(op.titulo)}</span>
        <span style="font-size:.78rem; color:var(--cinza-600); line-height:1.35;">${escapeHtml(op.descricao)}</span>
      </div>
    </label>
  `).join("");

  const { isConfirmed, value } = await Swal.fire({
    title: "Exportar Imagem (PNG)",
    html: `
      <div style="text-align:left; font-size:.84rem; color:var(--cinza-600); margin-bottom:.85rem;">
        Escolha qual área você deseja capturar na imagem:
      </div>
      <div id="swal-lista-opcoes-img" style="display:flex; flex-direction:column; gap:.65rem;">
        ${cardsHtml}
      </div>
    `,
    showCancelButton: true,
    confirmButtonText: "Baixar Imagem (PNG)",
    cancelButtonText: "Cancelar",
    confirmButtonColor: "var(--primaria)",
    reverseButtons: true,
    didOpen: () => {
      const cards = document.querySelectorAll(".swal-opcao-img-card");
      cards.forEach((card) => {
        card.addEventListener("click", () => {
          const val = card.getAttribute("data-valor");
          selecionada = val;
          const radio = card.querySelector('input[type="radio"]');
          if (radio) radio.checked = true;
          cards.forEach((c) => {
            const ativo = c === card;
            c.style.borderColor = ativo ? "var(--primaria)" : "var(--cinza-200)";
            c.style.background = ativo ? "var(--primaria-light)" : "var(--branco)";
          });
        });
      });
    },
    preConfirm: () => selecionada
  });

  return isConfirmed ? value : null;
}

async function capturarEBaixarElementoPng(elementoAlvo, nomeArquivo, opcoesExtras = {}) {
  if (typeof html2canvas !== "function") {
    avisarErro("Biblioteca de captura de imagem (html2canvas) não está carregada.");
    return;
  }

  // Aguardar fechamento da animação do modal/menu antes de capturar
  await new Promise((r) => setTimeout(r, 150));

  const restaurarEstilos = [];
  function salvarEstilo(el, prop, novoValor) {
    if (!el) return;
    restaurarEstilos.push({ el, prop, valorAntigo: el.style[prop] });
    el.style[prop] = novoValor;
  }

  try {
    // Expandir containers com scroll para não cortar linhas nem colunas
    elementoAlvo.querySelectorAll(".tabela-scroll, .painel-tabela").forEach((el) => {
      salvarEstilo(el, "overflow", "visible");
      salvarEstilo(el, "overflowX", "visible");
      salvarEstilo(el, "overflowY", "visible");
      salvarEstilo(el, "maxHeight", "none");
    });

    if (opcoesExtras.expandirModal) {
      const modalCard = elementoAlvo.classList.contains("modal-card")
        ? elementoAlvo
        : elementoAlvo.closest(".modal-card");
      const modalBody = modalCard ? modalCard.querySelector(".modal-body") : null;
      if (modalCard) {
        salvarEstilo(modalCard, "maxHeight", "none");
        salvarEstilo(modalCard, "overflow", "visible");
        salvarEstilo(modalCard, "transform", "none");
      }
      if (modalBody) {
        salvarEstilo(modalBody, "maxHeight", "none");
        salvarEstilo(modalBody, "overflow", "visible");
        salvarEstilo(modalBody, "overflowY", "visible");
      }
    }

    const larguraAlvo = Math.max(elementoAlvo.scrollWidth, elementoAlvo.offsetWidth);
    const alturaAlvo = Math.max(elementoAlvo.scrollHeight, elementoAlvo.offsetHeight);

    const canvas = await html2canvas(elementoAlvo, {
      scale: 2,
      useCORS: true,
      backgroundColor: opcoesExtras.backgroundColor || "#f3f4f6",
      width: larguraAlvo,
      height: alturaAlvo,
      windowWidth: Math.max(document.documentElement.clientWidth, larguraAlvo + 48),
      windowHeight: Math.max(document.documentElement.clientHeight, alturaAlvo + 48),
      ignoreElements: (el) => {
        if (!el) return false;
        if (el.classList && el.classList.contains("swal2-container")) return true;
        if (el.id === "painel-menu-sistema" || el.id === "sidebar-backdrop") return true;
        if (opcoesExtras.ignorarSeletor && el.matches && el.matches(opcoesExtras.ignorarSeletor)) return true;
        return false;
      }
    });

    const link = document.createElement("a");
    link.download = nomeArquivo;
    link.href = canvas.toDataURL("image/png");
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    avisarSucesso("Imagem PNG exportada com sucesso!");
  } catch (err) {
    console.error("Erro ao exportar imagem:", err);
    avisarErro("Não foi possível gerar a imagem da tela.");
  } finally {
    for (let i = restaurarEstilos.length - 1; i >= 0; i--) {
      const { el, prop, valorAntigo } = restaurarEstilos[i];
      el.style[prop] = valorAntigo;
    }
  }
}

document.getElementById("btn-exportar-imagem")?.addEventListener("click", async () => {
  const modo = await perguntarOpcaoExportacaoImagem([
    {
      valor: "completo",
      titulo: "Painel Completo (Tela Inteira)",
      descricao: "Inclui cabeçalho superior, barra de filtros ativos, cards de resumo (KPIs) e a tabela completa."
    },
    {
      valor: "dashboard",
      titulo: "Apenas o Dashboard (Cards + Tabela)",
      descricao: "Captura somente os 4 indicadores de resumo e a tabela completa, sem cabeçalho nem barra de filtros."
    }
  ]);

  if (!modo) return;

  const sufixoVisao = estado.visao === "detalhada" ? "Detalhada" : "Resumida";
  const ts = gerarTimestampArquivo();

  if (modo === "dashboard") {
    const mainEl = document.querySelector("main");
    await capturarEBaixarElementoPng(
      mainEl,
      `Dashboard_Despesas_${sufixoVisao}_${ts}.png`,
      { backgroundColor: "#f3f4f6" }
    );
  } else {
    await capturarEBaixarElementoPng(
      document.body,
      `Painel_Completo_Despesas_${sufixoVisao}_${ts}.png`,
      { backgroundColor: "#f3f4f6", ignorarSeletor: ".modal-backdrop" }
    );
  }
});
