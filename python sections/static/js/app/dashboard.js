// ── Carregar Setores, Fornecedores e Categorias (1 única requisição) ──
async function carregarListasAuxiliares() {
  try {
    const res = await fetch("/api/listas-auxiliares");
    const data = await res.json();

    estado.setores = data.setores || [];
    estado.fornecedores = data.fornecedores || [];
    estado.categorias = data.categorias || [];

    // Popular selects da barra superior
    const setoresCompradores = estado.setores.filter((s) => s.realiza_compras !== false);
    popularSelect("filtro-setor", setoresCompradores, "id", "nome", "Todos os Setores", true);
    popularSelect("filtro-setor-destino", estado.setores, "id", "nome", "Todos os Destinos", true);
    popularSelect("filtro-fornecedor", estado.fornecedores, "id", "nome", "Todos os Fornecedores", true);
    popularSelect("filtro-categoria", estado.categorias, "id", "nome", "Todas as Categorias", true);

    // Popular selects do formulário de despesa (Setor Responsável = apenas os que realizam compras; Setor de Destino = todos)
    popularSelect("desp-setor", setoresCompradores, "id", "nome", "Selecione o setor...");
    popularSelect("desp-setor-destino", estado.setores, "id", "nome", "Selecione o setor...");
    popularSelect("desp-fornecedor", estado.fornecedores, "id", "nome", "Selecione o fornecedor...");
    popularSelect("desp-categoria", estado.categorias, "id", "nome", "Selecione a categoria...");
  } catch (e) {
    console.error("Erro ao carregar listas auxiliares:", e);
  }
}

function popularSelect(id, itens, valKey, textKey, placeholder, manterPrimeiraOpcaoZero = false) {
  const sel = document.getElementById(id);
  const valorAtual = sel.value;
  sel.innerHTML = manterPrimeiraOpcaoZero
    ? `<option value="0">${placeholder}</option>`
    : `<option value="">${placeholder}</option>`;

  itens.forEach((item) => {
    const opt = document.createElement("option");
    opt.value = item[valKey];
    opt.textContent = item[textKey];
    sel.appendChild(opt);
  });

  if (valorAtual) sel.value = valorAtual;
}

// ── Orquestrador de Visualização ───────────────────────────────────────
async function carregarDadosView(opcoes = {}) {
  const { preservarScroll = false, silencioso = false, restaurarScrollY = null, destacarId = null } = opcoes;
  const scrollAnterior = preservarScroll ? window.scrollY : restaurarScrollY;

  if (!silencioso) {
    mostrarLoading();
  }

  const badgePeriodo = document.getElementById("badge-periodo");
  if (badgePeriodo) {
    badgePeriodo.textContent = `${fmtDataBR(estado.dataInicio)} a ${fmtDataBR(estado.dataFim)}`;
  }

  if (estado.visao === "resumida") {
    await carregarVisaoResumida();
  } else {
    await carregarVisaoDetalhada({ manterBusca: preservarScroll });
  }

  if (scrollAnterior !== null && Number.isFinite(scrollAnterior)) {
    requestAnimationFrame(() => {
      window.scrollTo({ top: scrollAnterior, behavior: "auto" });
    });
  }

  if (destacarId !== null && destacarId !== undefined) {
    requestAnimationFrame(() => {
      const tr = document.querySelector(`#tbody-detalhada tr[data-despesa-id="${Number(destacarId)}"]`);
      if (tr) {
        tr.classList.add("linha-destacada-retorno");
        tr.addEventListener("animationend", () => tr.classList.remove("linha-destacada-retorno"), { once: true });
      }
    });
  }
}

function montarQueryParams() {
  let params = `data_inicio=${estado.dataInicio}&data_fim=${estado.dataFim}`;
  if (estado.setorId) params += `&setor_id=${estado.setorId}`;
  if (estado.setorDestinoId) params += `&setor_destino_id=${estado.setorDestinoId}`;
  if (estado.fornecedorId) params += `&fornecedor_id=${estado.fornecedorId}`;
  if (estado.categoriaId) params += `&categoria_id=${estado.categoriaId}`;
  return params;
}

// ── 1. Visão Resumida ──────────────────────────────────────────────────
async function carregarVisaoResumida() {
  document.getElementById("tabela-titulo").textContent = "Visão Resumida por Mês";
  document.getElementById("tabela-subtitulo").textContent = "Consolidado de orçamentos e gastos no intervalo selecionado";
  const wrapBusca = document.getElementById("wrap-busca-tabela");
  if (wrapBusca) wrapBusca.style.display = "none";

  configurarSelectOrdenacao(OPCOES_RESUMIDA, "mes_num", "asc");

  const url = `/api/dados?${montarQueryParams()}`;

  try {
    const res = await fetch(url);
    const data = await res.json();

    if (data.erro) {
      mostrarErro(data.erro);
      return;
    }

    estado.dadosResumo = data;

    if (!data.meses || data.meses.length === 0) {
      mostrarVazio();
      renderCardsResumoVazio();
      return;
    }

    renderCardsResumo(data);
    const { campo, direcao } = estado.ordenacao;
    renderTabelaResumo(ordenarLista(data.meses, campo, direcao));
  } catch (e) {
    mostrarErro("Falha ao comunicar com o servidor: " + e.message);
  }
}


function renderCardsResumo(d) {
  document.getElementById("card1-label").textContent = "Total Orçado";
  document.getElementById("card1-valor").textContent = fmtMoeda(d.total_orcado);
  document.getElementById("card1-sub").textContent = `Previsão no intervalo (${d.meses.length} mês/meses)`;
  const c1Icon = document.getElementById("card1-icon");
  if (c1Icon) {
    c1Icon.className = "card-icone ic-laranja";
    c1Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>`;
  }

  document.getElementById("card2-valor").textContent = fmtMoeda(d.total_gasto);
  document.getElementById("card2-sub").textContent = "Total de despesas executadas";

  document.getElementById("card3-label").textContent = "Saldo Restante";
  const saldo = d.saldo;
  const card3Val = document.getElementById("card3-valor");
  card3Val.textContent = fmtMoeda(saldo);
  card3Val.style.color = saldo < 0 ? "var(--vermelho)" : "var(--verde-hover)";
  card3Val.style.fontSize = "1.45rem";
  card3Val.removeAttribute("title");
  document.getElementById("card3-sub").textContent = saldo < 0 ? "Orçamento Ultrapassado!" : "Dentro do previsto";
  const c3Icon = document.getElementById("card3-icon");
  if (c3Icon) {
    c3Icon.className = "card-icone ic-verde";
    c3Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`;
  }

  document.getElementById("card4-label").textContent = "% Utilização";
  document.getElementById("card4-valor").textContent = fmtPct(d.pct_geral);
  document.getElementById("card4-prog-box").style.display = "block";
  document.getElementById("card4-sub").style.display = "none";

  const limiteAlerta = d.meses[0]?.pct_alerta || 80;
  document.getElementById("card4-prog-label").textContent = `Limite de Alerta: ${limiteAlerta}%`;

  const fill = document.getElementById("card4-prog-fill");
  fill.style.width = Math.min(d.pct_geral, 100) + "%";
  if (d.pct_geral >= 100) {
    fill.className = "prog-fill prog-alerta";
  } else if (d.pct_geral >= 80) {
    fill.className = "prog-fill prog-perto";
  } else {
    fill.className = "prog-fill prog-ok";
  }
}

function renderCardsResumoVazio() {
  document.getElementById("card1-valor").textContent = "R$ 0,00";
  document.getElementById("card2-valor").textContent = "R$ 0,00";
  document.getElementById("card3-valor").textContent = "R$ 0,00";
  document.getElementById("card4-valor").textContent = "0,00%";
  document.getElementById("card4-prog-fill").style.width = "0%";
}

function renderTabelaResumo(meses) {
  const tbody = document.getElementById("tbody-resumo");
  tbody.innerHTML = "";
  const frag = document.createDocumentFragment();

  meses.forEach((m) => {
    const st = obterStatusOrcamento(m.percentual, m.orcado, m.gasto);
    const pctCap = Math.min(m.percentual, 100);

    const tr = document.createElement("tr");
    if (st.classeLinha) tr.classList.add(st.classeLinha);

    tr.innerHTML = `
      <td class="td-destaque td-mes-periodo"></td>
      <td class="td-num">${m.orcado_fmt}</td>
      <td class="td-num">${m.gasto_fmt}</td>
      <td class="td-num" style="color: ${m.saldo < 0 ? 'var(--vermelho)' : 'var(--cinza-800)'}">${m.saldo_fmt}</td>
      <td>
        <div class="prog-inline">
          <div class="prog-bar">
            <div class="prog-fill ${st.classeProg}" style="width: ${pctCap}%"></div>
          </div>
          <span class="prog-pct">${m.percentual_fmt}</span>
        </div>
      </td>
      <td>
        <span class="badge ${st.classeBadge}">
          <span class="dot ${st.classeDot}"></span>
          ${st.texto}
        </span>
      </td>
    `;

    const btnDetalharMes = document.createElement("button");
    btnDetalharMes.type = "button";
    btnDetalharMes.className = "link-mes-detalhe";
    btnDetalharMes.textContent = m.mes;
    btnDetalharMes.title = `Abrir despesas de ${m.mes}`;
    btnDetalharMes.setAttribute("aria-label", `Ver despesas detalhadas de ${m.mes}`);
    btnDetalharMes.addEventListener("click", () => abrirDetalhamentoMes(m.ano, m.mes_num));
    tr.querySelector(".td-mes-periodo").appendChild(btnDetalharMes);
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);

  document.getElementById("estado-loading").style.display = "none";
  document.getElementById("estado-erro").style.display = "none";
  document.getElementById("estado-vazio").style.display = "none";
  document.getElementById("wrap-tabela-detalhada").style.display = "none";
  document.getElementById("wrap-tabela-resumo").style.display = "";
}

async function abrirDetalhamentoMes(ano, mes) {
  estado.scrollPorVisao.resumida = window.scrollY;
  const ultimoDia = new Date(ano, mes, 0).getDate();
  estado.dataInicio = `${ano}-${String(mes).padStart(2, "0")}-01`;
  estado.dataFim = `${ano}-${String(mes).padStart(2, "0")}-${String(ultimoDia).padStart(2, "0")}`;
  estado.visao = "detalhada";

  document.getElementById("filtro-data-inicio").value = estado.dataInicio;
  document.getElementById("filtro-data-fim").value = estado.dataFim;
  const btnDet = document.getElementById("btn-visao-detalhada");
  const btnRes = document.getElementById("btn-visao-resumo");
  btnDet.classList.add("ativo");
  btnDet.setAttribute("aria-pressed", "true");
  btnRes.classList.remove("ativo");
  btnRes.setAttribute("aria-pressed", "false");
  desmarcarPresets();

  await carregarDadosView();
  document.querySelector(".painel-tabela")?.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ── 2. Visão Detalhada ─────────────────────────────────────────────────
async function carregarVisaoDetalhada(opcoes = {}) {
  const { manterBusca = false } = opcoes;
  document.getElementById("tabela-titulo").textContent = "Despesas Detalhadas";
  document.getElementById("tabela-subtitulo").textContent = "Lançamentos individuais discriminando Setor, Fornecedor, Categoria e Destino";
  const wrapBusca = document.getElementById("wrap-busca-tabela");
  if (wrapBusca) wrapBusca.style.display = "";

  if (!manterBusca) {
    configurarSelectOrdenacao(OPCOES_DETALHADA, "data", "desc");
  }

  const url = `/api/despesas?${montarQueryParams()}`;

  try {
    const res = await fetch(url);
    const data = await res.json();

    if (data.erro) {
      mostrarErro(data.erro);
      return;
    }

    estado.despesasLista = data.despesas || [];

    if (estado.despesasLista.length === 0) {
      mostrarVazio();
      renderCardsDetalheVazio();
      return;
    }

    const termoBusca = (document.getElementById("filtro-busca-tabela")?.value || "").trim();
    if (manterBusca && termoBusca) {
      reaplicarOrdenacaoTabela();
    } else {
      renderCardsDetalhe(data);
      const { campo, direcao } = estado.ordenacao;
      renderTabelaDetalhada(ordenarLista(estado.despesasLista, campo, direcao));
    }
  } catch (e) {
    mostrarErro("Falha ao comunicar com o servidor: " + e.message);
  }
}


function renderCardsDetalhe(d) {
  const qtd = d.quantidade || 0;
  const total = d.total_gasto || 0;

  // Identificar o Maior Lançamento (valor + descrição) e a Categoria Mais Custosa
  let maiorDespesa = null;
  const gastosPorCategoria = {};
  (d.despesas || []).forEach((item) => {
    const valorNum = Number(item.valor || 0);
    if (!maiorDespesa || valorNum > Number(maiorDespesa.valor || 0)) {
      maiorDespesa = item;
    }
    const cat = item.categoria || "Sem Categoria";
    gastosPorCategoria[cat] = (gastosPorCategoria[cat] || 0) + valorNum;
  });
  const maior = maiorDespesa ? Number(maiorDespesa.valor || 0) : 0;
  const maiorDescricao = maiorDespesa && maiorDespesa.descricao
    ? maiorDespesa.descricao
    : "Maior despesa no filtro";

  let catMaisCustosa = "Nenhuma";
  let maiorCustoCat = 0;
  for (const [cat, val] of Object.entries(gastosPorCategoria)) {
    if (val > maiorCustoCat) {
      maiorCustoCat = val;
      catMaisCustosa = cat;
    }
  }

  document.getElementById("card1-label").textContent = "Lançamentos";
  document.getElementById("card1-valor").textContent = qtd + " despesas";
  document.getElementById("card1-sub").textContent = "Registros no filtro ativo";
  const c1Icon = document.getElementById("card1-icon");
  if (c1Icon) {
    c1Icon.className = "card-icone ic-azul";
    c1Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>`;
  }

  document.getElementById("card2-valor").textContent = fmtMoeda(total);
  document.getElementById("card2-sub").textContent = "Soma total dos gastos";

  document.getElementById("card3-label").textContent = "Categoria Mais Custosa";
  const card3Val = document.getElementById("card3-valor");
  card3Val.textContent = catMaisCustosa;
  card3Val.title = catMaisCustosa;
  card3Val.style.color = "var(--cinza-800)";
  card3Val.style.fontSize = catMaisCustosa.length > 16 ? "1.15rem" : "1.45rem";
  document.getElementById("card3-sub").textContent = maiorCustoCat > 0
    ? `${fmtMoeda(maiorCustoCat)} no período`
    : "Nenhum custo no período";
  const c3Icon = document.getElementById("card3-icon");
  if (c3Icon) {
    c3Icon.className = "card-icone ic-roxo";
    c3Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/></svg>`;
  }

  document.getElementById("card4-label").textContent = "Maior Lançamento";
  document.getElementById("card4-valor").textContent = fmtMoeda(maior);
  document.getElementById("card4-prog-box").style.display = "none";
  const card4Sub = document.getElementById("card4-sub");
  card4Sub.style.display = "block";
  card4Sub.style.overflow = "hidden";
  card4Sub.style.textOverflow = "ellipsis";
  card4Sub.style.whiteSpace = "nowrap";
  card4Sub.textContent = maiorDescricao;
  card4Sub.title = maiorDescricao;
}

function renderCardsDetalheVazio() {
  document.getElementById("card1-label").textContent = "Lançamentos";
  document.getElementById("card1-valor").textContent = "0";
  document.getElementById("card1-sub").textContent = "Registros no filtro ativo";
  const c1Icon = document.getElementById("card1-icon");
  if (c1Icon) {
    c1Icon.className = "card-icone ic-azul";
    c1Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>`;
  }

  document.getElementById("card2-valor").textContent = "R$ 0,00";
  document.getElementById("card2-sub").textContent = "Soma total dos gastos";

  document.getElementById("card3-label").textContent = "Categoria Mais Custosa";
  const card3Val = document.getElementById("card3-valor");
  card3Val.textContent = "—";
  card3Val.style.fontSize = "1.45rem";
  document.getElementById("card3-sub").textContent = "Sem despesas no período";
  const c3Icon = document.getElementById("card3-icon");
  if (c3Icon) {
    c3Icon.className = "card-icone ic-roxo";
    c3Icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/></svg>`;
  }

  document.getElementById("card4-label").textContent = "Maior Lançamento";
  document.getElementById("card4-valor").textContent = "R$ 0,00";
  document.getElementById("card4-prog-box").style.display = "none";
  const card4Sub = document.getElementById("card4-sub");
  card4Sub.style.display = "block";
  card4Sub.textContent = "Sem despesas no período";
  card4Sub.removeAttribute("title");
}

function renderTabelaDetalhada(despesas) {
  const tbody = document.getElementById("tbody-detalhada");
  tbody.innerHTML = "";

  if (!despesas || despesas.length === 0) {
    const termo = (document.getElementById("filtro-busca-tabela")?.value || "").trim();
    tbody.innerHTML = `
      <tr>
        <td colspan="9" style="padding: 1.5rem 1rem; white-space: normal;">
          <div class="empty-state-card">
            <h3 class="empty-state-titulo">Nenhuma despesa corresponde à busca${termo ? ` "${escapeHtml(termo)}"` : ""}</h3>
            <p class="empty-state-desc">Tente outro termo (descrição, setor, fornecedor ou categoria) ou limpe o campo de busca para ver todas as despesas do período.</p>
            <div class="empty-state-acoes">
              <button type="button" class="btn btn-outline" data-action="limpar-busca-tabela">Limpar busca</button>
            </div>
          </div>
        </td>
      </tr>`;
    return;
  }

  const podeEditarDesp = temPermissao("despesas_editar");
  const podeExcluirDesp = temPermissao("despesas_excluir");
  const frag = document.createDocumentFragment();
  despesas.forEach((d) => {
    const tr = document.createElement("tr");
    tr.dataset.despesaId = Number(d.id);
    const rotinaHtml = podeEditarDesp
      ? `<span class="acoes-tabela-rotina">
          <button type="button" class="btn-icone btn-icone-edit" title="Editar lançamento" data-action="editar-despesa" data-id="${Number(d.id)}">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
          </button>
        </span>`
      : "";
    const perigoHtml = podeExcluirDesp
      ? `<span class="${podeEditarDesp ? "acoes-tabela-perigo" : "acoes-tabela-rotina"}">
          <button type="button" class="btn-icone btn-icone-del" title="Excluir despesa" data-action="excluir-despesa" data-id="${Number(d.id)}" data-descricao="${escapeHtml(d.descricao)}" data-valor-fmt="${escapeHtml(d.valor_fmt)}">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="3 6 5 6 21 6"/>
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>
            </svg>
          </button>
        </span>`
      : "";
    const conteudoAcoes = (rotinaHtml || perigoHtml)
      ? `<div class="acoes-tabela">${rotinaHtml}${perigoHtml}</div>`
      : `<span style="color:var(--cinza-400); font-size:0.75rem;" title="Você não possui permissão de edição/exclusão">Somente leitura</span>`;

    tr.innerHTML = `
      <td class="td-num">${escapeHtml(d.data)}</td>
      <td class="td-destaque">${escapeHtml(d.descricao)}</td>
      <td><span class="badge-tag badge-setor">${escapeHtml(d.setor)}</span></td>
      <td><span class="badge-tag badge-setor">${escapeHtml(d.setor_destino || d.setor)}</span></td>
      <td><span class="badge-tag badge-fornecedor">${escapeHtml(d.fornecedor)}</span></td>
      <td><span class="badge-tag badge-categoria">${escapeHtml(d.categoria)}</span></td>
      <td style="color: var(--cinza-600); max-width: 240px; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(d.destino || "")}">${escapeHtml(d.destino || "—")}</td>
      <td class="td-num td-destaque" style="color: var(--cinza-800)">${escapeHtml(d.valor_fmt)}</td>
      <td style="text-align:center; white-space: nowrap;">${conteudoAcoes}</td>
    `;
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);

  document.getElementById("estado-loading").style.display = "none";
  document.getElementById("estado-erro").style.display = "none";
  document.getElementById("estado-vazio").style.display = "none";
  document.getElementById("wrap-tabela-resumo").style.display = "none";
  document.getElementById("wrap-tabela-detalhada").style.display = "";
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function escapeJsAttr(text) {
  return String(text ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/'/g, "\\'")
    .replace(/\r/g, "\\r")
    .replace(/\n/g, "\\n")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ── Excluir Despesa Individual com SweetAlert2 ─────────────────────────
async function confirmarExcluirDespesa(id, descricao, valorFmt) {
  const result = await Swal.fire({
    title: 'Excluir despesa?',
    html: `Deseja realmente excluir o lançamento <b>"${escapeHtml(descricao)}"</b> no valor de <b>${escapeHtml(valorFmt)}</b>?<br><small style="color:#6b7280;">Esta ação não pode ser desfeita.</small>`,
    icon: 'warning',
    showCancelButton: true,
    confirmButtonColor: '#dc2626',
    cancelButtonColor: '#6b7280',
    confirmButtonText: 'Sim, excluir',
    cancelButtonText: 'Cancelar',
    reverseButtons: true,
  });

  if (!result.isConfirmed) return;

  try {
    const res = await fetch(`/api/despesas/${id}`, { method: 'DELETE' });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      avisarSucesso('Despesa excluída com sucesso!');
      await carregarListasAuxiliares();
      await sincronizarPeriodoTodoSeAtivo();
      await carregarDadosView({ preservarScroll: true, silencioso: true });
    } else {
      Swal.fire({ icon: 'error', title: 'Erro ao excluir', text: data.erro || 'Não foi possível excluir a despesa.' });
    }
  } catch (err) {
    Swal.fire({ icon: 'error', title: 'Erro', text: err.message });
  }
}

// ── Limpar TODAS as Despesas com SweetAlert2 ────────────────────────────
document.getElementById("btn-limpar-todas-despesas")?.addEventListener("click", async () => {
  const result = await Swal.fire({
    title: 'LIMPAR TODAS AS DESPESAS?',
    html: `<p style="color:#b91c1c; font-weight:bold; margin-bottom:8px;">ATENÇÃO: AÇÃO IRREVERSÍVEL!</p>` +
          `<p>Você está prestes a <b>apagar definitivamente todas as despesas</b> cadastradas no sistema.</p>` +
          `<small style="color:#6b7280;">Os orçamentos, setores e fornecedores serão preservados.</small>`,
    icon: 'warning',
    showCancelButton: true,
    confirmButtonColor: '#dc2626',
    cancelButtonColor: '#6b7280',
    confirmButtonText: 'Sim, apagar tudo!',
    cancelButtonText: 'Cancelar',
    reverseButtons: true,
  });

  if (!result.isConfirmed) return;

  try {
    const res = await fetch('/api/despesas/limpar-todas', { method: 'DELETE' });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      Swal.fire({
        icon: 'success',
        title: 'Despesas Limpas!',
        text: data.mensagem,
        confirmButtonColor: '#DB7E04',
      });
      await carregarListasAuxiliares();
      await sincronizarPeriodoTodoSeAtivo();
      await carregarDadosView();
    } else {
      Swal.fire({ icon: 'error', title: 'Erro ao limpar despesas', text: data.erro || 'Erro desconhecido.' });
    }
  } catch (err) {
    Swal.fire({ icon: 'error', title: 'Erro de conexão', text: err.message });
  }
});
