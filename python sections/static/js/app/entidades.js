// ── Helper: Preservar posição de scroll e busca nos modais de gestão ──
function atualizarTabelaEntidadePreservandoContexto(modalId, buscaInputId, listaCompleta, renderFn) {
  const scrollWrap = document.querySelector(`#${modalId} .tabela-gestao-scroll`);
  const scrollTopAnterior = scrollWrap ? scrollWrap.scrollTop : 0;
  const termo = (document.getElementById(buscaInputId)?.value || "").toLowerCase().trim();
  const filtrada = termo
    ? (listaCompleta || []).filter(
        (item) =>
          (item.nome || "").toLowerCase().includes(termo) ||
          (item.descricao && item.descricao.toLowerCase().includes(termo))
      )
    : (listaCompleta || []);
  renderFn(filtrada);
  if (scrollWrap) {
    requestAnimationFrame(() => { scrollWrap.scrollTop = scrollTopAnterior; });
  }
}

// ── Gestão de Setores ──────────────────────────────────────────────────
function abrirModalGerirSetores() {
  atualizarTabelaEntidadePreservandoContexto("modal-gerir-setores", "busca-setor-modal", estado.setores, renderTabelaSetoresGestao);
  document.getElementById("modal-gerir-setores").classList.add("aberto");
}

function renderTabelaSetoresGestao(setores) {
  const tbody = document.getElementById("tbody-setores-gestao");
  tbody.innerHTML = "";

  if (!setores || setores.length === 0) {
    const termo = (document.getElementById("busca-setor-modal")?.value || "").trim();
    const acaoHtml = termo
      ? `<button type="button" class="btn btn-outline" onclick="const i=document.getElementById('busca-setor-modal'); if(i){i.value=''; renderTabelaSetoresGestao(estado.setores); i.focus();}">Limpar busca</button>`
      : (temPermissao("setores_gerenciar")
          ? `<button type="button" class="btn btn-primario" onclick="document.getElementById('btn-abrir-novo-setor-inline')?.click()">+ Novo Setor</button>`
          : "");
    tbody.innerHTML = `
      <tr>
        <td colspan="6" style="padding: 1.5rem 1rem; white-space: normal;">
          <div class="empty-state-card">
            <h3 class="empty-state-titulo">${termo ? `Nenhum setor encontrado para "${escapeHtml(termo)}"` : "Nenhum setor cadastrado ainda"}</h3>
            <p class="empty-state-desc">${termo ? "Verifique o termo digitado ou limpe a busca para listar todos os setores." : "Cadastre departamentos ou centros de custo para organizar suas despesas e orçamentos."}</p>
            ${acaoHtml ? `<div class="empty-state-acoes">${acaoHtml}</div>` : ""}
          </div>
        </td>
      </tr>`;
    return;
  }

  const podeGerirSetores = temPermissao("setores_gerenciar");
  const frag = document.createDocumentFragment();
  setores.forEach((s) => {
    const tr = document.createElement("tr");
    const realizaCompras = s.realiza_compras !== false;
    const qtdDesp = Number(s.total_despesas || 0);
    const badgeCompras = realizaCompras
      ? `<span class="badge badge-ok" title="Habilitado para realizar compras (aparece em Setor Responsável e Setor de Destino)">Sim</span>`
      : `<span class="badge" style="background:var(--cinza-100); color:var(--cinza-600);" title="Apenas recebe compras (aparece somente em Setor de Destino)">Não</span>`;

    const btnDelAttrs = qtdDesp > 0
      ? `class="btn-icone btn-icone-bloqueado" aria-disabled="true" data-motivo-bloqueio="Possui ${qtdDesp} despesa(s) vinculada(s). Remova ou reatribua para liberar a exclusão."`
      : `class="btn-icone btn-icone-del" title="Excluir setor"`;

    const acoesHtml = podeGerirSetores
      ? `<div class="acoes-tabela">
           <span class="acoes-tabela-rotina">
             <button type="button" class="btn-icone btn-icone-edit" title="Editar setor" onclick="editarSetor(${Number(s.id)}, '${escapeJsAttr(s.nome)}', '${escapeJsAttr(s.descricao)}', ${realizaCompras})">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
             </button>
           </span>
           <span class="acoes-tabela-perigo">
             <button type="button" ${btnDelAttrs} onclick="confirmarExcluirSetor(${Number(s.id)}, '${escapeJsAttr(s.nome)}', ${qtdDesp})">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
             </button>
           </span>
         </div>`
      : `<span style="color:var(--cinza-400); font-size:0.75rem;">Somente leitura</span>`;

    tr.innerHTML = `
      <td class="td-destaque">${escapeHtml(s.nome)}</td>
      <td style="color: var(--cinza-600); max-width: 220px; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(s.descricao || "—")}</td>
      <td style="text-align:center;">${badgeCompras}</td>
      <td style="text-align:center;">
        <span class="badge ${s.total_despesas > 0 ? 'badge-setor' : 'badge-ok'}">${Number(s.total_despesas || 0)}</span>
      </td>
      <td class="td-num">${escapeHtml(s.total_gasto_fmt)}</td>
      <td style="text-align:center; white-space: nowrap;">${acoesHtml}</td>
    `;
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);
}

document.getElementById("busca-setor-modal").addEventListener("input", (e) => {
  const termo = e.target.value.toLowerCase().trim();
  const filtrados = estado.setores.filter(
    (s) => s.nome.toLowerCase().includes(termo) || (s.descricao && s.descricao.toLowerCase().includes(termo))
  );
  renderTabelaSetoresGestao(filtrados);
});

document.getElementById("btn-abrir-novo-setor-inline").addEventListener("click", async () => {
  const { value: formValues } = await Swal.fire({
    title: 'Novo Setor / Departamento',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome do Setor *</label>` +
      `<input id="swal-novo-setor-nome" class="swal2-input" placeholder="Ex: Financeiro, TI, RH, Comercial..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição / Centro de Custo (opcional)</label>` +
      `<input id="swal-novo-setor-desc" class="swal2-input" placeholder="Ex: Centro de Custo 101, Unidade SP..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="display:flex; align-items:center; gap:8px; margin-top:10px; padding:10px 12px; background:#f9fafb; border:1px solid #e5e7eb; border-radius:8px; cursor:pointer; user-select:none;">` +
      `<input type="checkbox" id="swal-novo-setor-compras" checked style="width:17px; height:17px; accent-color:#DB7E04; cursor:pointer;">` +
      `<span style="font-size:0.84rem; font-weight:600; color:#1f2937;">Realiza compras (habilitado como Setor Responsável)</span>` +
      `</label>` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Cadastrar Setor',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-novo-setor-nome').value.trim();
      const desc = document.getElementById('swal-novo-setor-desc').value.trim();
      const realiza_compras = document.getElementById('swal-novo-setor-compras').checked;
      if (!nome) {
        mostrarErroCampo('swal-novo-setor-nome', 'Informe o nome do setor.', true);
        return false;
      }
      return { nome, descricao: desc, realiza_compras };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch('/api/setores', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(`Setor "${formValues.nome}" cadastrado com sucesso!`);
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-setores", "busca-setor-modal", estado.setores, renderTabelaSetoresGestao);
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao cadastrar setor.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
});

async function editarSetor(id, nomeAtual, descAtual, realizaComprasAtual = true) {
  const { value: formValues } = await Swal.fire({
    title: 'Editar Setor',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome do Setor *</label>` +
      `<input id="swal-edit-setor-nome" class="swal2-input" value="${escapeHtml(nomeAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição</label>` +
      `<input id="swal-edit-setor-desc" class="swal2-input" value="${escapeHtml(descAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="display:flex; align-items:center; gap:8px; margin-top:10px; padding:10px 12px; background:#f9fafb; border:1px solid #e5e7eb; border-radius:8px; cursor:pointer; user-select:none;">` +
      `<input type="checkbox" id="swal-edit-setor-compras" ${realizaComprasAtual ? 'checked' : ''} style="width:17px; height:17px; accent-color:#DB7E04; cursor:pointer;">` +
      `<span style="font-size:0.84rem; font-weight:600; color:#1f2937;">Realiza compras (habilitado como Setor Responsável)</span>` +
      `</label>` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Salvar Alterações',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-edit-setor-nome').value.trim();
      const desc = document.getElementById('swal-edit-setor-desc').value.trim();
      const realiza_compras = document.getElementById('swal-edit-setor-compras').checked;
      if (!nome) {
        mostrarErroCampo('swal-edit-setor-nome', 'Informe o nome do setor.', true);
        return false;
      }
      return { nome, descricao: desc, realiza_compras };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch(`/api/setores/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso('Setor atualizado com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-setores", "busca-setor-modal", estado.setores, renderTabelaSetoresGestao);
      carregarDadosView();
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao atualizar.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
}

async function confirmarExcluirSetor(id, nome, qtdDespesas) {
  if (qtdDespesas > 0) {
    Swal.fire({
      icon: 'error',
      title: 'Exclusão Bloqueada',
      html: `O setor <b>"${escapeHtml(nome)}"</b> possui <b>${Number(qtdDespesas)}</b> despesa(s) vinculada(s).<br><br>Para excluí-lo, remova ou reatribua essas despesas primeiro.`,
      confirmButtonColor: '#DB7E04'
    });
    return;
  }

  const result = await Swal.fire({
    title: 'Excluir Setor?',
    html: `Deseja realmente remover o setor <b>"${escapeHtml(nome)}"</b>?<br><small style="color:#6b7280;">Esta ação não pode ser desfeita.</small>`,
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
    const res = await fetch(`/api/setores/${id}`, { method: 'DELETE' });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || 'Setor excluído com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-setores", "busca-setor-modal", estado.setores, renderTabelaSetoresGestao);
      carregarDadosView();
    } else {
      Swal.fire({ icon: 'error', title: 'Não foi possível excluir', text: data.erro || 'Erro desconhecido.' });
    }
  } catch (err) {
    Swal.fire({ icon: 'error', title: 'Erro', text: err.message });
  }
}

// ── Gestão de Fornecedores ─────────────────────────────────────────────
function abrirModalGerirFornecedores() {
  atualizarTabelaEntidadePreservandoContexto("modal-gerir-fornecedores", "busca-fornecedor-modal", estado.fornecedores, renderTabelaFornecedoresGestao);
  document.getElementById("modal-gerir-fornecedores").classList.add("aberto");
}

function renderTabelaFornecedoresGestao(fornecedores) {
  const tbody = document.getElementById("tbody-fornecedores-gestao");
  tbody.innerHTML = "";

  if (!fornecedores || fornecedores.length === 0) {
    const termo = (document.getElementById("busca-fornecedor-modal")?.value || "").trim();
    const acaoHtml = termo
      ? `<button type="button" class="btn btn-outline" onclick="const i=document.getElementById('busca-fornecedor-modal'); if(i){i.value=''; renderTabelaFornecedoresGestao(estado.fornecedores); i.focus();}">Limpar busca</button>`
      : (temPermissao("fornecedores_gerenciar")
          ? `<button type="button" class="btn btn-primario" onclick="document.getElementById('btn-abrir-novo-fornecedor-inline')?.click()">+ Novo Fornecedor</button>`
          : "");
    tbody.innerHTML = `
      <tr>
        <td colspan="5" style="padding: 1.5rem 1rem; white-space: normal;">
          <div class="empty-state-card">
            <h3 class="empty-state-titulo">${termo ? `Nenhum fornecedor encontrado para "${escapeHtml(termo)}"` : "Nenhum fornecedor cadastrado ainda"}</h3>
            <p class="empty-state-desc">${termo ? "Verifique o termo digitado ou limpe a busca para listar todos os fornecedores." : "Cadastre parceiros comerciais e fornecedores para vinculá-los aos lançamentos de despesas."}</p>
            ${acaoHtml ? `<div class="empty-state-acoes">${acaoHtml}</div>` : ""}
          </div>
        </td>
      </tr>`;
    return;
  }

  const podeGerirFornecedores = temPermissao("fornecedores_gerenciar");
  const frag = document.createDocumentFragment();
  fornecedores.forEach((f) => {
    const tr = document.createElement("tr");
    const qtdDesp = Number(f.total_despesas || 0);
    const btnDelAttrs = qtdDesp > 0
      ? `class="btn-icone btn-icone-bloqueado" aria-disabled="true" data-motivo-bloqueio="Possui ${qtdDesp} despesa(s) vinculada(s). Remova ou reatribua para liberar a exclusão."`
      : `class="btn-icone btn-icone-del" title="Excluir fornecedor"`;

    const acoesHtml = podeGerirFornecedores
      ? `<div class="acoes-tabela">
           <span class="acoes-tabela-rotina">
             <button type="button" class="btn-icone btn-icone-edit" title="Editar fornecedor" onclick="editarFornecedor(${Number(f.id)}, '${escapeJsAttr(f.nome)}', '${escapeJsAttr(f.descricao)}')">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
             </button>
           </span>
           <span class="acoes-tabela-perigo">
             <button type="button" ${btnDelAttrs} onclick="confirmarExcluirFornecedor(${Number(f.id)}, '${escapeJsAttr(f.nome)}', ${qtdDesp})">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
             </button>
           </span>
         </div>`
      : `<span style="color:var(--cinza-400); font-size:0.75rem;">Somente leitura</span>`;

    tr.innerHTML = `
      <td class="td-destaque">${escapeHtml(f.nome)}</td>
      <td style="color: var(--cinza-600); max-width: 250px; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(f.descricao || "—")}</td>
      <td style="text-align:center;">
        <span class="badge ${f.total_despesas > 0 ? 'badge-fornecedor' : 'badge-ok'}">${Number(f.total_despesas || 0)}</span>
      </td>
      <td class="td-num">${escapeHtml(f.total_gasto_fmt)}</td>
      <td style="text-align:center; white-space: nowrap;">${acoesHtml}</td>
    `;
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);
}

document.getElementById("busca-fornecedor-modal").addEventListener("input", (e) => {
  const termo = e.target.value.toLowerCase().trim();
  const filtrados = estado.fornecedores.filter(
    (f) => f.nome.toLowerCase().includes(termo) || (f.descricao && f.descricao.toLowerCase().includes(termo))
  );
  renderTabelaFornecedoresGestao(filtrados);
});

document.getElementById("btn-abrir-novo-fornecedor-inline").addEventListener("click", async () => {
  const { value: formValues } = await Swal.fire({
    title: 'Novo Fornecedor',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome do Fornecedor *</label>` +
      `<input id="swal-novo-forn-nome" class="swal2-input" placeholder="Ex: Dell, Amazon, Kalunga..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição / Contato (opcional)</label>` +
      `<input id="swal-novo-forn-desc" class="swal2-input" placeholder="Ex: CNPJ, telefone, serviços..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Cadastrar',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-novo-forn-nome').value.trim();
      const desc = document.getElementById('swal-novo-forn-desc').value.trim();
      if (!nome) {
        mostrarErroCampo('swal-novo-forn-nome', 'Informe o nome do fornecedor.', true);
        return false;
      }
      return { nome, descricao: desc };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch('/api/fornecedores', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(`Fornecedor "${formValues.nome}" cadastrado com sucesso!`);
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-fornecedores", "busca-fornecedor-modal", estado.fornecedores, renderTabelaFornecedoresGestao);
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao cadastrar.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
});

async function editarFornecedor(id, nomeAtual, descAtual) {
  const { value: formValues } = await Swal.fire({
    title: 'Editar Fornecedor',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome do Fornecedor *</label>` +
      `<input id="swal-edit-forn-nome" class="swal2-input" value="${escapeHtml(nomeAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição / Contato</label>` +
      `<input id="swal-edit-forn-desc" class="swal2-input" value="${escapeHtml(descAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Salvar Alterações',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-edit-forn-nome').value.trim();
      const desc = document.getElementById('swal-edit-forn-desc').value.trim();
      if (!nome) {
        mostrarErroCampo('swal-edit-forn-nome', 'Informe o nome do fornecedor.', true);
        return false;
      }
      return { nome, descricao: desc };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch(`/api/fornecedores/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso('Fornecedor atualizado com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-fornecedores", "busca-fornecedor-modal", estado.fornecedores, renderTabelaFornecedoresGestao);
      carregarDadosView();
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao atualizar.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
}

async function confirmarExcluirFornecedor(id, nome, qtdDespesas) {
  if (qtdDespesas > 0) {
    Swal.fire({
      icon: 'error',
      title: 'Exclusão Bloqueada',
      html: `O fornecedor <b>"${escapeHtml(nome)}"</b> possui <b>${Number(qtdDespesas)}</b> despesa(s) vinculada(s).<br><br>Para excluí-lo, remova ou reatribua essas despesas primeiro.`,
      confirmButtonColor: '#DB7E04'
    });
    return;
  }

  const result = await Swal.fire({
    title: 'Excluir Fornecedor?',
    html: `Deseja realmente remover o fornecedor <b>"${escapeHtml(nome)}"</b>?<br><small style="color:#6b7280;">Esta ação não pode ser desfeita.</small>`,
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
    const res = await fetch(`/api/fornecedores/${id}`, { method: 'DELETE' });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || 'Fornecedor excluído com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-fornecedores", "busca-fornecedor-modal", estado.fornecedores, renderTabelaFornecedoresGestao);
      carregarDadosView();
    } else {
      Swal.fire({ icon: 'error', title: 'Não foi possível excluir', text: data.erro || 'Erro desconhecido.' });
    }
  } catch (err) {
    Swal.fire({ icon: 'error', title: 'Erro', text: err.message });
  }
}

// ── Gestão de Categorias (Rubricas) ────────────────────────────────────
function abrirModalGerirCategorias() {
  renderTabelaCategoriasGestao(estado.categorias);
  document.getElementById("modal-gerir-categorias").classList.add("aberto");
}

function renderTabelaCategoriasGestao(categorias) {
  const tbody = document.getElementById("tbody-categorias-gestao");
  tbody.innerHTML = "";

  if (!categorias || categorias.length === 0) {
    const termo = (document.getElementById("busca-categoria-modal")?.value || "").trim();
    const acaoHtml = termo
      ? `<button type="button" class="btn btn-outline" onclick="const i=document.getElementById('busca-categoria-modal'); if(i){i.value=''; renderTabelaCategoriasGestao(estado.categorias); i.focus();}">Limpar busca</button>`
      : (temPermissao("categorias_gerenciar")
          ? `<button type="button" class="btn btn-primario" onclick="document.getElementById('btn-abrir-nova-categoria-inline')?.click()">+ Nova Categoria</button>`
          : "");
    tbody.innerHTML = `
      <tr>
        <td colspan="5" style="padding: 1.5rem 1rem; white-space: normal;">
          <div class="empty-state-card">
            <h3 class="empty-state-titulo">${termo ? `Nenhuma categoria encontrada para "${escapeHtml(termo)}"` : "Nenhuma categoria cadastrada ainda"}</h3>
            <p class="empty-state-desc">${termo ? "Verifique o termo digitado ou limpe a busca para listar todas as categorias." : "Cadastre rubricas e classificações para categorizar os gastos da empresa."}</p>
            ${acaoHtml ? `<div class="empty-state-acoes">${acaoHtml}</div>` : ""}
          </div>
        </td>
      </tr>`;
    return;
  }

  const podeGerirCategorias = temPermissao("categorias_gerenciar");
  const frag = document.createDocumentFragment();
  categorias.forEach((c) => {
    const tr = document.createElement("tr");
    const qtdDesp = Number(c.total_despesas || 0);
    const btnDelAttrs = qtdDesp > 0
      ? `class="btn-icone btn-icone-bloqueado" aria-disabled="true" data-motivo-bloqueio="Possui ${qtdDesp} despesa(s) vinculada(s). Remova ou reatribua para liberar a exclusão."`
      : `class="btn-icone btn-icone-del" title="Excluir categoria"`;

    const acoesHtml = podeGerirCategorias
      ? `<div class="acoes-tabela">
           <span class="acoes-tabela-rotina">
             <button type="button" class="btn-icone btn-icone-edit" title="Editar categoria" onclick="editarCategoria(${Number(c.id)}, '${escapeJsAttr(c.nome)}', '${escapeJsAttr(c.descricao)}')">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
             </button>
           </span>
           <span class="acoes-tabela-perigo">
             <button type="button" ${btnDelAttrs} onclick="confirmarExcluirCategoria(${Number(c.id)}, '${escapeJsAttr(c.nome)}', ${qtdDesp})">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
             </button>
           </span>
         </div>`
      : `<span style="color:var(--cinza-400); font-size:0.75rem;">Somente leitura</span>`;

    tr.innerHTML = `
      <td class="td-destaque">${escapeHtml(c.nome)}</td>
      <td style="color: var(--cinza-600); max-width: 250px; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(c.descricao || "—")}</td>
      <td style="text-align:center;">
        <span class="badge ${c.total_despesas > 0 ? 'badge-categoria' : 'badge-ok'}">${Number(c.total_despesas || 0)}</span>
      </td>
      <td class="td-num">${escapeHtml(c.total_gasto_fmt || fmtMoeda(c.total_gasto || 0))}</td>
      <td style="text-align:center; white-space: nowrap;">${acoesHtml}</td>
    `;
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);
}

document.getElementById("busca-categoria-modal").addEventListener("input", (e) => {
  const termo = e.target.value.toLowerCase().trim();
  const filtradas = estado.categorias.filter(
    (c) => c.nome.toLowerCase().includes(termo) || (c.descricao && c.descricao.toLowerCase().includes(termo))
  );
  renderTabelaCategoriasGestao(filtradas);
});

document.getElementById("btn-abrir-nova-categoria-inline").addEventListener("click", async () => {
  const { value: formValues } = await Swal.fire({
    title: 'Nova Categoria / Rubrica',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome da Categoria *</label>` +
      `<input id="swal-nova-cat-nome" class="swal2-input" placeholder="Ex: Assinaturas SaaS, Material de Escritório, Treinamento..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição / Classificação (opcional)</label>` +
      `<input id="swal-nova-cat-desc" class="swal2-input" placeholder="Ex: Despesas recorrentes com softwares, infraestrutura..." style="margin:0; width:100%; box-sizing:border-box;">` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Cadastrar Categoria',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-nova-cat-nome').value.trim();
      const desc = document.getElementById('swal-nova-cat-desc').value.trim();
      if (!nome) {
        mostrarErroCampo('swal-nova-cat-nome', 'Informe o nome da categoria.', true);
        return false;
      }
      return { nome, descricao: desc };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch('/api/categorias', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(`Categoria "${formValues.nome}" cadastrada com sucesso!`);
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-categorias", "busca-categoria-modal", estado.categorias, renderTabelaCategoriasGestao);
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao cadastrar categoria.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
});

async function editarCategoria(id, nomeAtual, descAtual) {
  const { value: formValues } = await Swal.fire({
    title: 'Editar Categoria',
    html:
      `<div style="text-align:left; display:flex; flex-direction:column; gap:8px;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151;">Nome da Categoria *</label>` +
      `<input id="swal-edit-cat-nome" class="swal2-input" value="${escapeHtml(nomeAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `<label style="font-size:0.8rem; font-weight:bold; color:#374151; margin-top:8px;">Descrição</label>` +
      `<input id="swal-edit-cat-desc" class="swal2-input" value="${escapeHtml(descAtual)}" style="margin:0; width:100%; box-sizing:border-box;">` +
      `</div>`,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: 'Salvar Alterações',
    cancelButtonText: 'Cancelar',
    confirmButtonColor: 'var(--primaria)',
    reverseButtons: true,
    didOpen: () => vincularLimpezaErroAoEditar(Swal.getHtmlContainer()),
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nome = document.getElementById('swal-edit-cat-nome').value.trim();
      const desc = document.getElementById('swal-edit-cat-desc').value.trim();
      if (!nome) {
        mostrarErroCampo('swal-edit-cat-nome', 'Informe o nome da categoria.', true);
        return false;
      }
      return { nome, descricao: desc };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch(`/api/categorias/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formValues),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso('Categoria atualizada com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-categorias", "busca-categoria-modal", estado.categorias, renderTabelaCategoriasGestao);
      carregarDadosView();
    } else {
      Swal.fire('Erro', data.erro || 'Falha ao atualizar.', 'error');
    }
  } catch (err) {
    Swal.fire('Erro', err.message, 'error');
  }
}

async function confirmarExcluirCategoria(id, nome, qtdDespesas) {
  if (qtdDespesas > 0) {
    Swal.fire({
      icon: 'error',
      title: 'Exclusão Bloqueada',
      html: `A categoria <b>"${escapeHtml(nome)}"</b> possui <b>${Number(qtdDespesas)}</b> despesa(s) vinculada(s).<br><br>Para excluí-la, remova ou reatribua essas despesas primeiro.`,
      confirmButtonColor: '#7c3aed'
    });
    return;
  }

  const result = await Swal.fire({
    title: 'Excluir Categoria?',
    html: `Deseja realmente remover a categoria <b>"${escapeHtml(nome)}"</b>?<br><small style="color:#6b7280;">Esta ação não pode ser desfeita.</small>`,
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
    const res = await fetch(`/api/categorias/${id}`, { method: 'DELETE' });
    const data = await res.json();

    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || 'Categoria excluída com sucesso!');
      await carregarListasAuxiliares();
      atualizarTabelaEntidadePreservandoContexto("modal-gerir-categorias", "busca-categoria-modal", estado.categorias, renderTabelaCategoriasGestao);
      carregarDadosView();
    } else {
      Swal.fire({ icon: 'error', title: 'Não foi possível excluir', text: data.erro || 'Erro desconhecido.' });
    }
  } catch (err) {
    Swal.fire({ icon: 'error', title: 'Erro', text: err.message });
  }
}
