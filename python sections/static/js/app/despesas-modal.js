// ── Controle de Modais ─────────────────────────────────────────────────
function abrirModal(id) {
  document.getElementById(id).classList.add("aberto");
}

function fecharModal(id) {
  document.getElementById(id).classList.remove("aberto");
}

document.querySelectorAll("[data-fechar]").forEach((btn) => {
  btn.addEventListener("click", () => {
    fecharModal(btn.getAttribute("data-fechar"));
  });
});

document.querySelectorAll(".modal-backdrop").forEach((bd) => {
  bd.addEventListener("click", (e) => {
    if (e.target === bd) fecharModal(bd.id);
  });
});

// ── Abrir Modal Nova Despesa com Campos Totalmente Limpos ─────────────
vincularMascaraMoeda(document.getElementById("desp-valor"));
vincularMascaraMoeda(document.getElementById("edit-desp-valor"));

function atualizarContadorCaracteres(inputId, contadorId, max = 500) {
  const el = document.getElementById(inputId);
  const cont = document.getElementById(contadorId);
  if (!el || !cont) return;
  const len = (el.value || "").length;
  cont.textContent = `${len}/${max}`;
  cont.style.color = len >= max ? "var(--vermelho)" : "var(--cinza-400)";
}

document.getElementById("desp-destino")?.addEventListener("input", () => {
  atualizarContadorCaracteres("desp-destino", "desp-destino-contador", 500);
});
document.getElementById("edit-desp-destino")?.addEventListener("input", () => {
  atualizarContadorCaracteres("edit-desp-destino", "edit-desp-destino-contador", 500);
});

vincularLimpezaErroAoEditar(document.getElementById("form-despesa"));
vincularLimpezaErroAoEditar(document.getElementById("form-editar-despesa"));

function validarFormularioDespesa(prefixo) {
  const form = document.getElementById(prefixo === "desp" ? "form-despesa" : "form-editar-despesa");
  limparErrosFormulario(form);

  const regras = [
    {
      id: `${prefixo}-descricao`,
      valido: () => (document.getElementById(`${prefixo}-descricao`)?.value || "").trim().length > 0,
      msg: "Informe uma descrição para identificar a despesa.",
    },
    {
      id: `${prefixo}-valor`,
      valido: () => parseValorMoedaInput(document.getElementById(`${prefixo}-valor`)?.value) > 0,
      msg: "Informe um valor maior que R$ 0,00.",
    },
    {
      id: `${prefixo}-data`,
      valido: () => Boolean(document.getElementById(`${prefixo}-data`)?.value),
      msg: "Selecione a data da compra.",
    },
    {
      id: `${prefixo}-setor`,
      valido: () => Boolean(document.getElementById(`${prefixo}-setor`)?.value),
      msg: "Selecione o setor responsável pela compra.",
    },
    {
      id: `${prefixo}-setor-destino`,
      valido: () => Boolean(document.getElementById(`${prefixo}-setor-destino`)?.value),
      msg: "Selecione o setor de destino da despesa.",
    },
    {
      id: `${prefixo}-fornecedor`,
      valido: () => Boolean(document.getElementById(`${prefixo}-fornecedor`)?.value),
      msg: "Selecione o fornecedor.",
    },
    {
      id: `${prefixo}-categoria`,
      valido: () => Boolean(document.getElementById(`${prefixo}-categoria`)?.value),
      msg: "Selecione a categoria da despesa.",
    },
  ];

  let primeiroInvalido = null;
  regras.forEach((r) => {
    if (!r.valido()) {
      mostrarErroCampo(r.id, r.msg, false);
      if (!primeiroInvalido) primeiroInvalido = document.getElementById(r.id);
    }
  });

  if (primeiroInvalido) {
    primeiroInvalido.focus();
    return false;
  }
  return true;
}

function abrirModalNovaDespesa() {
  const form = document.getElementById("form-despesa");
  if (form) {
    form.reset();
    limparErrosFormulario(form);
  }

  // Limpeza explícita dos campos de texto e valor com máscara padrão 0,00
  ["desp-descricao", "desp-destino"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = "";
  });
  atualizarContadorCaracteres("desp-destino", "desp-destino-contador", 500);
  const elValor = document.getElementById("desp-valor");
  if (elValor) {
    elValor.value = "0,00";
    elValor.dataset.sobreporAoDigitar = "1";
  }

  // Reset dos selects dinâmicos para a opção padrão ("")
  ["desp-setor", "desp-setor-destino", "desp-fornecedor", "desp-categoria"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = "";
  });

  // Data de compra definida para hoje
  const dtEl = document.getElementById("desp-data");
  if (dtEl) {
    dtEl.value = new Date().toISOString().split("T")[0];
  }

  abrirModal("modal-despesa");
}

["btn-abrir-modal-despesa", "btn-atalho-nova-despesa"].forEach((id) => {
  document.getElementById(id)?.addEventListener("click", () => {
    abrirModalNovaDespesa();
  });
});

document.getElementById("btn-abrir-modal-gerir-setores").addEventListener("click", () => {
  abrirModalGerirSetores();
});

document.getElementById("btn-abrir-modal-gerir-fornecedores").addEventListener("click", () => {
  abrirModalGerirFornecedores();
});

document.getElementById("btn-abrir-modal-gerir-categorias")?.addEventListener("click", () => {
  abrirModalGerirCategorias();
});

// ── Submit: Cadastrar Despesa ──────────────────────────────────────────
document.getElementById("form-despesa").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!validarFormularioDespesa("desp")) return;

  const valorNumerico = parseValorMoedaInput(document.getElementById("desp-valor").value);

  const btn = document.getElementById("btn-salvar-despesa");
  btn.disabled = true;
  btn.textContent = "Gravando despesa...";

  const payload = {
    descricao: document.getElementById("desp-descricao").value.trim(),
    valor: valorNumerico,
    data_compra: document.getElementById("desp-data").value,
    setor_id: document.getElementById("desp-setor").value,
    setor_destino_id: document.getElementById("desp-setor-destino").value,
    fornecedor_id: document.getElementById("desp-fornecedor").value,
    categoria_id: document.getElementById("desp-categoria").value,
    destino: document.getElementById("desp-destino").value.trim(),
  };

  try {
    const res = await fetch("/api/despesas", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    if (!res.ok || data.erro) {
      throw new Error(data.erro || "Falha ao registrar despesa.");
    }

    avisarSucesso("Despesa cadastrada com sucesso!");
    document.getElementById("form-despesa").reset();
    ["desp-descricao", "desp-destino", "desp-setor", "desp-setor-destino", "desp-fornecedor", "desp-categoria"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.value = "";
    });
    const elValor = document.getElementById("desp-valor");
    if (elValor) elValor.value = "0,00";
    document.getElementById("desp-data").value = new Date().toISOString().split("T")[0];
    fecharModal("modal-despesa");

    await carregarListasAuxiliares();
    await sincronizarPeriodoTodoSeAtivo();
    await carregarDadosView();
  } catch (err) {
    avisarErro(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Gravar Despesa";
  }
});

// ── Edição de Despesas ─────────────────────────────────────────────────
function abrirModalEditarDespesa(id) {
  const d = estado.despesasLista.find((x) => x.id === id);
  if (!d) {
    avisarErro("Lançamento não encontrado.");
    return;
  }

  limparErrosFormulario(document.getElementById("form-editar-despesa"));

  // Popular selects do modal de edição com as listas atuais
  const setoresCompradoresEdit = estado.setores.filter((s) => s.realiza_compras !== false || s.id === d.setor_id);
  popularSelect("edit-desp-setor", setoresCompradoresEdit, "id", "nome", "Selecione o setor...");
  popularSelect("edit-desp-setor-destino", estado.setores, "id", "nome", "Selecione o setor...");
  popularSelect("edit-desp-fornecedor", estado.fornecedores, "id", "nome", "Selecione o fornecedor...");
  popularSelect("edit-desp-categoria", estado.categorias, "id", "nome", "Selecione a categoria...");

  // Preencher campos
  document.getElementById("edit-desp-id").value = d.id;
  document.getElementById("edit-desp-descricao").value = d.descricao;
  const editValEl = document.getElementById("edit-desp-valor");
  editValEl.value = fmtValorMoedaInput(d.valor);
  editValEl.dataset.sobreporAoDigitar = "1";
  document.getElementById("edit-desp-data").value = d.data_raw;
  document.getElementById("edit-desp-setor").value = d.setor_id || "";
  document.getElementById("edit-desp-setor-destino").value = d.setor_destino_id || d.setor_id || "";
  document.getElementById("edit-desp-fornecedor").value = d.fornecedor_id || "";
  document.getElementById("edit-desp-categoria").value = d.categoria_id || "";
  document.getElementById("edit-desp-destino").value = d.destino && d.destino !== "Geral" && d.destino !== "Sede / Uso Geral" ? d.destino : "";
  atualizarContadorCaracteres("edit-desp-destino", "edit-desp-destino-contador", 500);

  abrirModal("modal-editar-despesa");
}

document.getElementById("form-editar-despesa").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!validarFormularioDespesa("edit-desp")) return;

  const valorNumerico = parseValorMoedaInput(document.getElementById("edit-desp-valor").value);

  const id = document.getElementById("edit-desp-id").value;
  const btn = document.getElementById("btn-salvar-edicao-despesa");
  btn.disabled = true;
  btn.textContent = "Salvando alterações...";

  const payload = {
    descricao: document.getElementById("edit-desp-descricao").value.trim(),
    valor: valorNumerico,
    data_compra: document.getElementById("edit-desp-data").value,
    setor_id: document.getElementById("edit-desp-setor").value,
    setor_destino_id: document.getElementById("edit-desp-setor-destino").value,
    fornecedor_id: document.getElementById("edit-desp-fornecedor").value,
    categoria_id: document.getElementById("edit-desp-categoria").value,
    destino: document.getElementById("edit-desp-destino").value.trim(),
  };

  try {
    const res = await fetch(`/api/despesas/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    if (!res.ok || data.erro) {
      throw new Error(data.erro || "Falha ao atualizar despesa.");
    }

    avisarSucesso("Lançamento atualizado com sucesso!");
    fecharModal("modal-editar-despesa");

    await carregarListasAuxiliares();
    await sincronizarPeriodoTodoSeAtivo();
    await carregarDadosView({ preservarScroll: true, silencioso: true, destacarId: Number(id) });
  } catch (err) {
    avisarErro(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Salvar Alterações";
  }
});
