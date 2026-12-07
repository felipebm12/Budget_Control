// ── Orçamento por Setor ────────────────────────────────────────────────

function atualizarStepperOrcamento(etapa) {
  const meta = document.getElementById("orc-stepper-meta");
  if (meta) meta.textContent = `Etapa ${etapa} de 3`;
  document.querySelectorAll("#orc-stepper .orc-step").forEach((li) => {
    const num = Number(li.getAttribute("data-step"));
    const numEl = li.querySelector(".orc-step-num");
    li.classList.remove("ativa", "concluida");
    li.removeAttribute("aria-current");
    if (num < etapa) {
      li.classList.add("concluida");
      if (numEl) numEl.textContent = "✓";
    } else if (num === etapa) {
      li.classList.add("ativa");
      li.setAttribute("aria-current", "step");
      if (numEl) numEl.textContent = String(num);
    } else {
      if (numEl) numEl.textContent = String(num);
    }
  });
}

// Tabs do modal de orçamento
document.querySelectorAll(".orc-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.getAttribute("data-tab");
    document.querySelectorAll(".orc-tab-btn").forEach((b) => {
      b.classList.remove("ativo");
      b.setAttribute("aria-selected", "false");
    });
    document.querySelectorAll(".orc-tab-painel").forEach((p) => p.classList.remove("ativo"));
    btn.classList.add("ativo");
    btn.setAttribute("aria-selected", "true");
    document.getElementById(`orc-tab-${tab}`).classList.add("ativo");
    if (tab === "resumo") {
      atualizarStepperOrcamento(3);
    } else {
      atualizarStepperOrcamento(estado.mesesOrcamentoAtual && estado.mesesOrcamentoAtual.length > 0 ? 2 : 1);
    }
  });
});

function atualizarEstadoBotaoCarregarOrcamento() {
  const sel = document.getElementById("orc-sel-setor");
  const btn = document.getElementById("btn-carregar-orcamentos");
  const dica = document.getElementById("orc-dica-carregar");
  if (!sel || !btn) return;
  const temSetor = Boolean(sel.value);
  btn.disabled = !temSetor;
  btn.setAttribute("aria-disabled", temSetor ? "false" : "true");
  if (dica) dica.style.display = temSetor ? "none" : "block";
}

document.getElementById("orc-sel-setor")?.addEventListener("change", atualizarEstadoBotaoCarregarOrcamento);

function popularSelectOrcamento() {
  const sel = document.getElementById("orc-sel-setor");
  const valorAtual = sel.value;
  sel.innerHTML = '<option value="">Selecione um setor...</option>';
  estado.setores
    .filter((s) => s.realiza_compras !== false)
    .forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.id;
      opt.textContent = s.nome;
      sel.appendChild(opt);
    });
  if (valorAtual) sel.value = valorAtual;
  atualizarEstadoBotaoCarregarOrcamento();
}

vincularLimpezaErroAoEditar(document.getElementById("modal-orcamento-setor"));

function abrirModalOrcamentoSetor() {
  limparErrosFormulario(document.getElementById("modal-orcamento-setor"));
  // Inicializar campos
  const anoAtual = new Date().getFullYear();
  document.getElementById("orc-sel-ano").value = anoAtual;
  document.getElementById("orc-resumo-ano").value = anoAtual;
  popularSelectOrcamento();

  // Garantir que a aba de definição esteja ativa ao abrir
  document.querySelectorAll(".orc-tab-btn").forEach((b) => {
    b.classList.remove("ativo");
    b.setAttribute("aria-selected", "false");
  });
  document.querySelectorAll(".orc-tab-painel").forEach((p) => p.classList.remove("ativo"));
  const tabMensal = document.querySelector('.orc-tab-btn[data-tab="mensal"]');
  if (tabMensal) {
    tabMensal.classList.add("ativo");
    tabMensal.setAttribute("aria-selected", "true");
  }
  document.getElementById("orc-tab-mensal").classList.add("ativo");
  atualizarStepperOrcamento(1);

  document.getElementById("modal-orcamento-setor").classList.add("aberto");
}

async function carregarOrcamentosMensal() {
  const setorId = document.getElementById("orc-sel-setor").value;
  const ano = parseInt(document.getElementById("orc-sel-ano").value, 10);

  limparErroCampo("orc-sel-setor");
  limparErroCampo("orc-sel-ano");

  let temErro = false;
  if (!setorId) {
    mostrarErroCampo("orc-sel-setor", "Selecione um setor para carregar os orçamentos.", true);
    temErro = true;
  }
  if (!ano || ano < 2020 || ano > 2035) {
    mostrarErroCampo("orc-sel-ano", "Informe um ano entre 2020 e 2035.", !temErro);
    temErro = true;
  }
  if (temErro) return;

  const grade = document.getElementById("orc-grade-meses");
  grade.innerHTML = '<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--cinza-600);"><div class="spinner" style="margin:0 auto .5rem;"></div>Carregando orçamentos...</div>';

  try {
    const res = await fetch(`/api/orcamentos-setor?setor_id=${setorId}&ano=${ano}`);
    const data = await res.json();

    if (data.erro) {
      grade.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--vermelho);">${escapeHtml(data.erro)}</div>`;
      return;
    }

    document.getElementById("orc-barra-opcoes").style.display = "flex";
    estado.mesesOrcamentoAtual = data.meses || [];
    atualizarStepperOrcamento(2);
    renderGradeOrcamentos(data.meses, parseInt(setorId), ano);
  } catch (e) {
    grade.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--vermelho);">Erro ao conectar ao servidor.</div>`;
  }
}

function replicarOrcamentoSeMarcado(inputOrigem) {
  const chk = document.getElementById("chk-orc-aplicar-todos");
  if (chk && chk.checked) {
    const valFormatado = inputOrigem.value;
    document.querySelectorAll(".orc-mes-valor-input").forEach((outro) => {
      if (outro !== inputOrigem) outro.value = valFormatado;
    });
  }
}

function renderGradeOrcamentos(meses, setorId, ano) {
  const grade = document.getElementById("orc-grade-meses");
  grade.innerHTML = "";
  const podeEditarOrc = temPermissao("orcamentos_editar");
  const instrucaoEl = document.getElementById("orc-instrucao");
  const chkTodosEl = document.getElementById("chk-orc-aplicar-todos");
  if (instrucaoEl) {
    instrucaoEl.innerHTML = podeEditarOrc
      ? `Digite o valor desejado (a pontuação de milhar e centavos é automática) e clique <strong>fora do campo</strong> para salvar.`
      : `Modo <strong>somente leitura</strong>: você pode consultar os valores orçados e realizados de cada mês.`;
  }
  if (chkTodosEl && chkTodosEl.parentElement) {
    chkTodosEl.parentElement.style.display = podeEditarOrc ? "inline-flex" : "none";
  }

  meses.forEach((m) => {
    const st = obterStatusOrcamento(m.percentual, m.valor_orcado, m.gasto_real);
    const pct = Math.min(m.percentual, 100);
    const corBarra = st.tipo === "acima" ? "var(--vermelho)" : (st.tipo === "perto" ? "#f59e0b" : "var(--verde-hover)");

    const mesNum = Number(m.mes);
    const setorNum = Number(setorId);
    const anoNum = Number(ano);
    const card = document.createElement("div");
    card.className = "orc-mes-card";
    card.id = `orc-card-mes-${mesNum}`;
    card.innerHTML = `
      <div class="orc-mes-nome">${escapeHtml(m.mes_nome)}</div>
      <div class="orc-mes-input-row">
        <span>R$</span>
        <input
          type="text"
          inputmode="numeric"
          autocomplete="off"
          class="orc-mes-valor-input"
          id="orc-input-mes-${mesNum}"
          value="${escapeHtml(fmtValorMoedaInput(m.valor_orcado))}"
          placeholder="0,00"
          data-mes="${mesNum}"
          data-setor-id="${setorNum}"
          data-ano="${anoNum}"
          ${podeEditarOrc ? "" : "disabled title='Somente leitura'"}
        />
      </div>
      <div class="orc-mes-gasto">
        <span>Gasto: <strong>${escapeHtml(m.gasto_real_fmt)}</strong></span>
        <span id="orc-pct-mes-${mesNum}">${escapeHtml(m.percentual_fmt)}</span>
      </div>
      <div class="orc-mes-prog">
        <div class="orc-mes-prog-fill" id="orc-prog-mes-${mesNum}" style="width:${Number(pct)}%; background:${corBarra};"></div>
      </div>
      <div class="orc-mes-salvo" id="orc-salvo-mes-${mesNum}">Salvo</div>
    `;
    grade.appendChild(card);

    if (!podeEditarOrc) return;

    const input = card.querySelector(`#orc-input-mes-${m.mes}`);
    vincularMascaraMoeda(input, {
      blurNoEnter: true,
      aoAlterar: (inp) => replicarOrcamentoSeMarcado(inp),
      aoCancelar: (inp) => {
        inp.value = fmtValorMoedaInput(m.valor_orcado);
        inp.blur();
      },
      aoSair: async (inp) => {
        const chk = document.getElementById("chk-orc-aplicar-todos");
        if (chk && chk.checked) {
          await salvarOrcamentoTodosMeses(inp, estado.mesesOrcamentoAtual || meses);
        } else {
          await salvarOrcamentoMes(inp, m);
        }
      },
    });
  });
}

async function salvarOrcamentoMes(input, mesObj) {
  const mes = parseInt(input.dataset.mes, 10);
  const setorId = parseInt(input.dataset.setorId, 10);
  const ano = parseInt(input.dataset.ano, 10);
  const valor = parseValorMoedaInput(input.value);
  input.value = fmtValorMoedaInput(valor);

  try {
    const res = await fetch("/api/orcamentos-setor", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ setor_id: setorId, ano, mes, valor }),
    });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      // Atualizar barra de progresso do mês
      if (mesObj) {
        mesObj.valor_orcado = valor;
        const pct = valor > 0 ? (mesObj.gasto_real / valor) * 100 : 0;
        const isAlerta = pct >= 80;
        const pctCap = Math.min(pct, 100);
        const corBarra = isAlerta ? "var(--vermelho)" : (pctCap > 50 ? "var(--ambar)" : "var(--verde-hover)");

        const pctSpan = document.getElementById(`orc-pct-mes-${mes}`);
        if (pctSpan) pctSpan.textContent = fmtPct(pct);
        const prog = document.getElementById(`orc-prog-mes-${mes}`);
        if (prog) {
          prog.style.width = pctCap + "%";
          prog.style.background = corBarra;
        }
      }

      // Mostrar indicador de salvo
      const label = document.getElementById(`orc-salvo-mes-${mes}`);
      if (label) {
        label.classList.add("visivel");
        setTimeout(() => label.classList.remove("visivel"), 2000);
      }

      // Sincronizar visão resumida da tela principal automaticamente
      carregarDadosView();
    } else {
      avisarErro(data.erro || "Erro ao salvar orçamento.");
    }
  } catch (e) {
    avisarErro("Falha ao comunicar com o servidor.");
  }
}

async function salvarOrcamentoTodosMeses(input, meses) {
  const setorId = parseInt(input.dataset.setorId, 10);
  const ano = parseInt(input.dataset.ano, 10);
  const valor = parseValorMoedaInput(input.value);

  try {
    const res = await fetch("/api/orcamentos-setor", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ setor_id: setorId, ano, mes: "todos", aplicar_todos: true, valor: valor }),
    });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      // Atualizar todos os cards visualmente
      (meses || []).forEach((m) => {
        m.valor_orcado = valor;
        const pct = valor > 0 ? (m.gasto_real / valor) * 100 : 0;
        const isAlerta = pct >= 80;
        const pctCap = Math.min(pct, 100);
        const corBarra = isAlerta ? "var(--vermelho)" : (pctCap > 50 ? "var(--ambar)" : "var(--verde-hover)");

        const inp = document.getElementById(`orc-input-mes-${m.mes}`);
        if (inp) inp.value = fmtValorMoedaInput(valor);

        const pctSpan = document.getElementById(`orc-pct-mes-${m.mes}`);
        if (pctSpan) pctSpan.textContent = fmtPct(pct);

        const prog = document.getElementById(`orc-prog-mes-${m.mes}`);
        if (prog) {
          prog.style.width = pctCap + "%";
          prog.style.background = corBarra;
        }

        const label = document.getElementById(`orc-salvo-mes-${m.mes}`);
        if (label) {
          label.classList.add("visivel");
          setTimeout(() => label.classList.remove("visivel"), 2200);
        }
      });

      avisarSucesso(`Orçamento de ${fmtMoeda(valor)} aplicado a todos os meses!`);

      // Sincronizar visão resumida da tela principal automaticamente
      carregarDadosView();
    } else {
      avisarErro(data.erro || "Erro ao aplicar orçamento para todos os meses.");
    }
  } catch (e) {
    avisarErro("Falha ao comunicar com o servidor.");
  }
}

// Listener para quando o usuário marcar/desmarcar a checkbox diretamente
document.addEventListener("DOMContentLoaded", () => {
  const chk = document.getElementById("chk-orc-aplicar-todos");
  if (chk) {
    chk.addEventListener("change", (e) => {
      if (e.target.checked) {
        const inputs = Array.from(document.querySelectorAll(".orc-mes-valor-input"));
        if (inputs.length > 0) {
          // Localiza o primeiro input que tiver valor preenchido > 0, ou o primeiro input
          const inputComValor = inputs.find((inp) => parseValorMoedaInput(inp.value) > 0) || inputs[0];
          const val = inputComValor ? parseValorMoedaInput(inputComValor.value) : 0;
          if (val > 0) {
            const valFmt = fmtValorMoedaInput(val);
            inputs.forEach((inp) => {
              inp.value = valFmt;
            });
            salvarOrcamentoTodosMeses(inputComValor, estado.mesesOrcamentoAtual || []);
          }
        }
      }
    });
  }
});

async function carregarResumoOrcamentos() {
  limparErroCampo("orc-resumo-ano");
  const ano = parseInt(document.getElementById("orc-resumo-ano").value, 10);
  if (!ano || ano < 2020 || ano > 2035) {
    mostrarErroCampo("orc-resumo-ano", "Informe um ano entre 2020 e 2035.", true);
    return;
  }

  const grid = document.getElementById("orc-resumo-grid");
  grid.innerHTML = '<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--cinza-600);"><div class="spinner" style="margin:0 auto .5rem;"></div>Carregando resumo...</div>';

  try {
    const res = await fetch(`/api/orcamentos-setor/resumo?ano=${ano}`);
    const data = await res.json();

    if (data.erro) {
      grid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--vermelho);">${escapeHtml(data.erro)}</div>`;
      return;
    }

    renderResumoOrcamentos(data.setores, ano);
  } catch (e) {
    grid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--vermelho);">Erro ao conectar ao servidor.</div>`;
  }
}

function renderResumoOrcamentos(setores, ano) {
  const grid = document.getElementById("orc-resumo-grid");
  grid.innerHTML = "";

  if (!setores || setores.length === 0) {
    grid.innerHTML = '<div style="grid-column:1/-1; text-align:center; padding:2rem; color:var(--cinza-600);">Nenhum setor cadastrado.</div>';
    return;
  }

  const frag = document.createDocumentFragment();
  setores.forEach((s) => {
    const st = obterStatusOrcamento(s.percentual, s.total_orcado, s.total_gasto);
    const pct = Math.min(s.percentual, 100);
    const corBarra = st.tipo === "acima" ? "var(--vermelho)" : (st.tipo === "perto" ? "#f59e0b" : "var(--verde-hover)");
    const semOrcamento = s.total_orcado === 0 && s.total_gasto === 0;

    const card = document.createElement("div");
    card.className = "orc-resumo-card";
    card.innerHTML = `
      <div class="orc-resumo-card-header">
        <span class="orc-resumo-card-nome">${escapeHtml(s.setor_nome)}</span>
        ${semOrcamento
          ? `<span class="badge" style="background:var(--cinza-100); color:var(--cinza-600); font-size:.72rem; padding:.2rem .55rem; border-radius:99px;">Sem orçamento</span>`
          : `<span class="badge ${st.classeBadge}" style="font-size:.72rem;">
               <span class="dot ${st.classeDot}"></span>
               ${st.texto}
             </span>`
        }
      </div>
      <div class="orc-resumo-valores">
        <span>Orçado: <strong>${escapeHtml(s.total_orcado_fmt)}</strong></span>
        <span>Gasto: <strong>${escapeHtml(s.total_gasto_fmt)}</strong></span>
      </div>
      <div class="orc-mes-prog">
        <div class="orc-mes-prog-fill" style="width:${pct}%; background:${corBarra};"></div>
      </div>
      <div style="display:flex; justify-content:space-between; font-size:.75rem; color:var(--cinza-600);">
        <span>Saldo: <strong style="color:${s.saldo < 0 ? 'var(--vermelho)' : 'var(--verde-hover)'}">${escapeHtml(s.saldo_fmt)}</strong></span>
        <span>${escapeHtml(s.percentual_fmt)} utilizado</span>
      </div>
      <button type="button" class="btn btn-outline" style="font-size:.78rem; padding:.3rem .7rem; margin-top:.25rem;"
        data-action="abrir-orcamento-setor" data-setor-id="${Number(s.setor_id)}" data-setor-nome="${escapeHtml(s.setor_nome)}" data-ano="${Number(ano)}">
        ${temPermissao("orcamentos_editar") ? "Definir Orçamento" : "Ver Orçamento Mensal"}
      </button>
    `;
    frag.appendChild(card);
  });
  grid.appendChild(frag);
}

// Atalho: clicar em "Definir Orçamento" no card do resumo abre a aba mensal com o setor pré-selecionado
function abrirOrcamentoSetor(setorId, nomeSetor, ano) {
  // Trocar para aba mensal
  document.querySelectorAll(".orc-tab-btn").forEach((b) => b.classList.remove("ativo"));
  document.querySelectorAll(".orc-tab-painel").forEach((p) => p.classList.remove("ativo"));
  document.querySelector('.orc-tab-btn[data-tab="mensal"]').classList.add("ativo");
  document.getElementById("orc-tab-mensal").classList.add("ativo");

  // Pré-selecionar setor e ano
  document.getElementById("orc-sel-setor").value = setorId;
  document.getElementById("orc-sel-ano").value = ano;

  // Carregar automaticamente
  carregarOrcamentosMensal();
}

// Event listeners do modal de orçamento
document.getElementById("btn-carregar-orcamentos").addEventListener("click", carregarOrcamentosMensal);
document.getElementById("btn-carregar-resumo-orcamentos").addEventListener("click", carregarResumoOrcamentos);

document.getElementById("btn-exportar-resumo-setor-pdf")?.addEventListener("click", () => {
  const ano = parseInt(document.getElementById("orc-resumo-ano").value, 10) || new Date().getFullYear();
  if (ano < 2020 || ano > 2035) {
    avisarErro("Informe um ano válido (2020–2035).");
    return;
  }
  window.location.href = `/api/orcamentos-setor/resumo/exportar-pdf?ano=${ano}`;
});

document.getElementById("btn-exportar-resumo-setor-csv")?.addEventListener("click", () => {
  const ano = parseInt(document.getElementById("orc-resumo-ano").value, 10) || new Date().getFullYear();
  if (ano < 2020 || ano > 2035) {
    avisarErro("Informe um ano válido (2020–2035).");
    return;
  }
  window.location.href = `/api/orcamentos-setor/resumo/exportar-csv?ano=${ano}`;
});

document.getElementById("btn-exportar-resumo-setor-imagem")?.addEventListener("click", async () => {
  const ano = parseInt(document.getElementById("orc-resumo-ano").value, 10) || new Date().getFullYear();
  const modo = await perguntarOpcaoExportacaoImagem([
    {
      valor: "modal_completo",
      titulo: "Painel Completo do Resumo por Setor",
      descricao: "Inclui cabeçalho do modal, ano de referência e todos os cards de orçamento por setor."
    },
    {
      valor: "apenas_cards",
      titulo: "Apenas os Cards de Setores",
      descricao: "Captura somente a grade com os cards de status e saldo de cada setor."
    }
  ]);

  if (!modo) return;

  const ts = gerarTimestampArquivo();
  if (modo === "apenas_cards") {
    const gridEl = document.getElementById("orc-resumo-grid");
    await capturarEBaixarElementoPng(
      gridEl,
      `Cards_Orcamento_Setores_${ano}_${ts}.png`,
      { backgroundColor: "#ffffff", expandirModal: true }
    );
  } else {
    const modalCardEl = document.querySelector("#modal-orcamento-setor .modal-card");
    await capturarEBaixarElementoPng(
      modalCardEl,
      `Resumo_Orcamento_Setores_${ano}_${ts}.png`,
      { backgroundColor: "#ffffff", expandirModal: true, ignorarSeletor: "#box-exportar-resumo-setor, .modal-footer, .btn-fechar" }
    );
  }
});

// Carregamento automático ao selecionar setor ou trocar ano no modal
document.getElementById("orc-sel-setor").addEventListener("change", () => {
  if (document.getElementById("orc-sel-setor").value) {
    carregarOrcamentosMensal();
  }
});

document.getElementById("orc-sel-ano").addEventListener("change", () => {
  if (document.getElementById("orc-sel-setor").value) {
    carregarOrcamentosMensal();
  }
});

document.getElementById("btn-abrir-modal-orcamento-setor").addEventListener("click", () => {
  abrirModalOrcamentoSetor();
});
