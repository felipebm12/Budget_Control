// ── Gestão de Usuários e Permissões (Administrador) ─────────────────────
function montarHtmlPainelPermissoes(prefixoId, permissoesAtuais = null, oculto = false) {
  const perms = {};
  CATALOGO_PERMISSOES.forEach((p) => {
    perms[p.chave] = permissoesAtuais && typeof permissoesAtuais[p.chave] === "boolean"
      ? permissoesAtuais[p.chave]
      : p.padrao;
  });

  const grupos = {};
  CATALOGO_PERMISSOES.forEach((p) => {
    if (!grupos[p.grupo]) grupos[p.grupo] = [];
    grupos[p.grupo].push(p);
  });

  let gruposHtml = "";
  for (const [nomeGrupo, itens] of Object.entries(grupos)) {
    gruposHtml += `
      <div style="margin-top:0.55rem;">
        <div style="font-size:0.72rem; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:var(--cinza-600); margin-bottom:0.35rem;">
          ${escapeHtml(nomeGrupo)}
        </div>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.4rem;">
          ${itens.map((item) => `
            <label style="display:flex; align-items:flex-start; gap:0.45rem; padding:0.42rem 0.55rem; background:#ffffff; border:1px solid var(--cinza-200); border-radius:6px; cursor:pointer; user-select:none; font-size:0.78rem;">
              <input type="checkbox" id="${prefixoId}-perm-${item.chave}" data-perm-chave="${item.chave}" ${perms[item.chave] ? "checked" : ""} style="margin-top:0.15rem; accent-color:var(--primaria); cursor:pointer;" />
              <span style="line-height:1.25;">
                <strong style="display:block; color:var(--cinza-800); font-size:0.78rem;">${escapeHtml(item.titulo)}</strong>
                <small style="color:var(--cinza-600); font-size:0.7rem;">${escapeHtml(item.desc)}</small>
              </span>
            </label>
          `).join("")}
        </div>
      </div>
    `;
  }

  return `
    <div id="${prefixoId}-box-permissoes" style="display:${oculto ? "none" : "block"}; background:var(--cinza-50); border:1px solid var(--cinza-200); border-radius:8px; padding:0.7rem; margin-top:0.25rem;">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.4rem; margin-bottom:0.35rem;">
        <span style="font-size:0.8rem; font-weight:700; color:var(--cinza-800);">Permissões do Usuário</span>
        <div style="display:flex; gap:0.3rem; flex-wrap:wrap;">
          <button type="button" data-action="preset-permissoes" data-prefixo="${escapeHtml(prefixoId)}" data-preset="completo" style="font-size:0.68rem; padding:0.18rem 0.48rem; border-radius:4px; border:1px solid var(--cinza-300); background:#fff; cursor:pointer; font-weight:600; color:var(--cinza-800);">Liberar Tudo</button>
          <button type="button" data-action="preset-permissoes" data-prefixo="${escapeHtml(prefixoId)}" data-preset="operador" style="font-size:0.68rem; padding:0.18rem 0.48rem; border-radius:4px; border:1px solid var(--cinza-300); background:#fff; cursor:pointer; font-weight:600; color:var(--cinza-800);">Operador (Padrão)</button>
          <button type="button" data-action="preset-permissoes" data-prefixo="${escapeHtml(prefixoId)}" data-preset="leitura" style="font-size:0.68rem; padding:0.18rem 0.48rem; border-radius:4px; border:1px solid var(--cinza-300); background:#fff; cursor:pointer; font-weight:600; color:var(--cinza-800);">Somente Leitura</button>
        </div>
      </div>
      ${gruposHtml}
    </div>
    <div id="${prefixoId}-aviso-admin" style="display:${oculto ? "block" : "none"}; padding:0.55rem 0.7rem; background:#fffbeb; border:1px solid #fde68a; border-radius:6px; font-size:0.76rem; color:#92400e;">
      Administradores possuem <strong>acesso total irrestrito</strong> a todos os módulos, cadastros, relatórios e gestão de usuários.
    </div>
  `;
}

function aplicarPresetPermissoes(prefixoId, preset) {
  CATALOGO_PERMISSOES.forEach((p) => {
    const chk = document.getElementById(`${prefixoId}-perm-${p.chave}`);
    if (!chk) return;
    if (preset === "completo") {
      chk.checked = true;
    } else if (preset === "leitura") {
      chk.checked = false;
    } else {
      chk.checked = p.padrao;
    }
  });
}

function coletarPermissoesDoPainel(prefixoId) {
  const resultado = {};
  CATALOGO_PERMISSOES.forEach((p) => {
    const chk = document.getElementById(`${prefixoId}-perm-${p.chave}`);
    resultado[p.chave] = Boolean(chk && chk.checked);
  });
  return resultado;
}

function vincularTogglePerfilPermissoes(selectId, prefixoId) {
  const sel = document.getElementById(selectId);
  if (!sel) return;
  sel.addEventListener("change", () => {
    const ehAdmin = sel.value === "admin";
    const boxPerms = document.getElementById(`${prefixoId}-box-permissoes`);
    const avisoAdmin = document.getElementById(`${prefixoId}-aviso-admin`);
    if (boxPerms) boxPerms.style.display = ehAdmin ? "none" : "block";
    if (avisoAdmin) avisoAdmin.style.display = ehAdmin ? "block" : "none";
  });
}

async function abrirModalGerirUsuarios() {
  await carregarUsuarios();
  abrirModal("modal-gerir-usuarios");
}

async function carregarUsuarios() {
  const scrollWrap = document.querySelector("#modal-gerir-usuarios .tabela-gestao-scroll");
  const scrollTopAnterior = scrollWrap ? scrollWrap.scrollTop : 0;
  try {
    const res = await fetch("/api/usuarios");
    const contentType = res.headers.get("content-type") || "";
    if (res.redirected || !contentType.includes("application/json")) {
      window.location.href = "/login";
      return;
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.erro || "Falha ao carregar lista de usuários.");
    }
    estado.usuarios = await res.json();
    const termo = (document.getElementById("busca-usuario-modal")?.value || "").toLowerCase().trim();
    const lista = termo
      ? estado.usuarios.filter(
          (u) =>
            (u.username || "").toLowerCase().includes(termo) ||
            (u.nome_completo || "").toLowerCase().includes(termo) ||
            (u.email || "").toLowerCase().includes(termo)
        )
      : estado.usuarios;
    renderTabelaUsuariosGestao(lista);
    if (scrollWrap) {
      requestAnimationFrame(() => { scrollWrap.scrollTop = scrollTopAnterior; });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

function renderTabelaUsuariosGestao(usuarios) {
  const tbody = document.getElementById("tbody-usuarios-gestao");
  if (!tbody) return;
  tbody.innerHTML = "";

  if (!usuarios || usuarios.length === 0) {
    const termo = (document.getElementById("busca-usuario-modal")?.value || "").trim();
    const acaoHtml = termo
      ? `<button type="button" class="btn btn-outline" data-action="limpar-busca-usuarios">Limpar busca</button>`
      : `<button type="button" class="btn btn-primario" data-action="clicar-alvo" data-target-id="btn-abrir-novo-usuario">+ Novo Usuário</button>`;
    tbody.innerHTML = `
      <tr>
        <td colspan="8" style="padding: 1.5rem 1rem; white-space: normal;">
          <div class="empty-state-card">
            <h3 class="empty-state-titulo">${termo ? `Nenhum usuário encontrado para "${escapeHtml(termo)}"` : "Nenhum usuário cadastrado"}</h3>
            <p class="empty-state-desc">${termo ? "Verifique o termo digitado ou limpe a busca para visualizar todos os usuários." : "Cadastre o primeiro usuário para gerenciar acessos e permissões do sistema."}</p>
            <div class="empty-state-acoes">${acaoHtml}</div>
          </div>
        </td>
      </tr>`;
    return;
  }

  const totalPerms = CATALOGO_PERMISSOES.length;
  const frag = document.createDocumentFragment();
  usuarios.forEach((u) => {
    const tr = document.createElement("tr");
    const ehAdmin = u.tipo === "admin";
    const badgePerfil = ehAdmin
      ? `<span class="badge badge-admin">Administrador</span>`
      : `<span class="badge badge-usuario">Usuário</span>`;

    const permsObj = u.permissoes || {};
    const ativas = CATALOGO_PERMISSOES.filter((p) => ehAdmin || permsObj[p.chave]).map((p) => p.titulo);
    const qtdAtivas = ativas.length;
    const resumoTooltip = ativas.length > 0 ? `Liberado: ${ativas.join(", ")}` : "Nenhuma permissão de edição/ação liberada (Somente leitura)";

    const badgePermissoes = ehAdmin
      ? `<span class="badge badge-ok" title="Administradores possuem todas as permissões">Acesso Total</span>`
      : `<button type="button" data-action="gerenciar-permissoes-usuario" data-id="${Number(u.id)}"
           title="${escapeHtml(resumoTooltip)} — Clique para configurar"
           style="border:1px solid var(--cinza-300); background:${qtdAtivas === 0 ? '#f3f4f6' : '#eff6ff'}; color:${qtdAtivas === 0 ? '#4b5563' : '#1d4ed8'}; border-radius:999px; padding:0.2rem 0.65rem; font-size:0.75rem; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:0.3rem;">
           <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
           ${qtdAtivas === 0 ? "Somente Leitura" : `${qtdAtivas}/${totalPerms} liberadas`}
         </button>`;

    const badgeStatus = u.ativo
      ? `<span class="badge badge-ativo"><span class="dot dot-ok"></span> Ativo</span>`
      : `<span class="badge badge-inativo"><span class="dot" style="background:#9ca3af;"></span> Inativo</span>`;

    const ehProprioUsuario = CURRENT_USER_ID !== null && u.id === CURRENT_USER_ID;

    const btnPermissoes = ehAdmin
      ? `<button type="button" class="btn-icone btn-icone-bloqueado" aria-disabled="true" data-motivo-bloqueio="Administradores já possuem todas as permissões. Altere o perfil para Usuário para personalizar." data-action="avisar-erro" data-msg="Administradores já possuem acesso total. Altere o perfil para Usuário para personalizar permissões.">
           <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
         </button>`
      : `<button type="button" class="btn-icone btn-icone-edit" style="color:#2563eb;" title="Configurar permissões deste usuário" data-action="gerenciar-permissoes-usuario" data-id="${Number(u.id)}">
           <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
         </button>`;

    const btnExcluir = ehProprioUsuario
      ? `<button type="button" class="btn-icone btn-icone-bloqueado" aria-disabled="true" data-motivo-bloqueio="Você não pode excluir sua própria conta conectada. Peça a outro administrador para fazê-lo." data-action="avisar-erro" data-msg="Você não pode excluir sua própria conta enquanto estiver conectado.">
           <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
         </button>`
      : `<button type="button" class="btn-icone btn-icone-del" title="Excluir usuário" data-action="excluir-usuario" data-id="${Number(u.id)}" data-username="${escapeHtml(u.username)}">
           <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
         </button>`;

    const emailExibicao = u.email
      ? `<span style="font-size:0.82rem; color:var(--cinza-700);">${escapeHtml(u.email)}</span>`
      : `<span style="font-size:0.76rem; color:#d97706; font-style:italic;" title="Edite o usuário para cadastrar um e-mail de recuperação">Sem e-mail</span>`;

    tr.innerHTML = `
      <td class="td-destaque" style="font-family:monospace; font-size:0.86rem;">${escapeHtml(u.username)}</td>
      <td>${escapeHtml(u.nome_completo || "-")}</td>
      <td>${emailExibicao}</td>
      <td style="text-align:center;">${badgePerfil}</td>
      <td style="text-align:center;">${badgePermissoes}</td>
      <td style="text-align:center;">${badgeStatus}</td>
      <td style="color:var(--cinza-600); font-size:0.82rem;">${escapeHtml(u.ultimo_acesso)}</td>
      <td style="text-align:center; white-space:nowrap;">
        <div class="acoes-tabela">
          <span class="acoes-tabela-rotina">
            ${btnPermissoes}
            <button type="button" class="btn-icone btn-icone-edit" title="Editar dados e permissões do usuário" data-action="editar-usuario" data-id="${Number(u.id)}" data-nome="${escapeHtml(u.nome_completo)}" data-tipo="${escapeHtml(u.tipo)}" data-ativo="${Boolean(u.ativo)}">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
            </button>
            <button type="button" class="btn-icone btn-icone-key" title="Redefinir senha ou enviar link de recuperação por e-mail" data-action="redefinir-senha-usuario" data-id="${Number(u.id)}" data-username="${escapeHtml(u.username)}">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 2l-2 2m-1.5 1.5L14 9l-1.5-1.5L10 10l1.5 1.5L9 14l-1.5-1.5L5 15l2 2-3 3 1 1 3-3 2 2 1-1-1.5-1.5L10 14l1.5 1.5L14 13l-1.5-1.5L15 9l2 2 4-4-2-2z"/></svg>
            </button>
          </span>
          <span class="acoes-tabela-perigo">
            ${btnExcluir}
          </span>
        </div>
      </td>
    `;
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);
}

async function gerenciarPermissoesUsuario(id) {
  const u = (estado.usuarios || []).find((x) => x.id === id);
  if (!u) return;
  if (u.tipo === "admin") {
    Swal.fire({
      icon: "info",
      title: "Administrador",
      text: "Usuários com perfil Administrador possuem acesso total irrestrito a todas as funções do sistema."
    });
    return;
  }

  const { value: novasPermissoes } = await Swal.fire({
    title: `Permissões: ${u.nome_completo || u.username}`,
    width: 650,
    html: `
      <div style="text-align:left;">
        <p style="font-size:0.8rem; color:var(--cinza-600); margin:0 0 0.5rem 0; max-width:65ch; line-height:1.5;">
          Escolha exatamente o que o usuário <strong>@${escapeHtml(u.username)}</strong> poderá fazer ou editar no sistema:
        </p>
        ${montarHtmlPainelPermissoes("swal-only-perm", u.permissoes, false)}
      </div>
    `,
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: "Salvar Permissões",
    cancelButtonText: "Cancelar",
    confirmButtonColor: "var(--primaria)",
    reverseButtons: true,
    preConfirm: () => coletarPermissoesDoPainel("swal-only-perm"),
  });

  if (!novasPermissoes) return;

  try {
    const res = await fetch(`/api/usuarios/${id}/permissoes`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ permissoes: novasPermissoes }),
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || "Permissões atualizadas com sucesso!");
      await carregarUsuarios();
    } else {
      Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Falha ao salvar permissões." });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

// Busca rápida de usuários
const inputBuscaUsuario = document.getElementById("busca-usuario-modal");
if (inputBuscaUsuario) {
  inputBuscaUsuario.addEventListener("input", (e) => {
    const termo = e.target.value.toLowerCase().trim();
    const filtrados = (estado.usuarios || []).filter(
      (u) =>
        u.username.toLowerCase().includes(termo) ||
        (u.nome_completo || "").toLowerCase().includes(termo) ||
        (u.email || "").toLowerCase().includes(termo)
    );
    renderTabelaUsuariosGestao(filtrados);
  });
}

// Botão abrir modal usuários
document.getElementById("btn-abrir-modal-gerir-usuarios")?.addEventListener("click", () => {
  abrirModalGerirUsuarios();
});

// Novo Usuário
const btnNovoUsuario = document.getElementById("btn-abrir-novo-usuario");
if (btnNovoUsuario) {
  btnNovoUsuario.addEventListener("click", async () => {
    const { value: formValues } = await Swal.fire({
      title: "Cadastrar Novo Usuário",
      width: 650,
      html: `
        <div style="text-align:left; display:flex; flex-direction:column; gap:0.65rem;">
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.65rem;">
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Login (Username) *</label>
              <input id="swal-novo-user-login" class="swal2-input" autocomplete="off" pattern="[A-Za-z0-9]+" title="Apenas letras e números (sem símbolos ou espaços)" placeholder="Ex: joaosilva" style="margin:0; width:100%; box-sizing:border-box;">
            </div>
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Nome Completo *</label>
              <input id="swal-novo-user-nome" class="swal2-input" placeholder="Ex: João da Silva" style="margin:0; width:100%; box-sizing:border-box;">
            </div>
          </div>
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.65rem;">
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">E-mail (para recuperação) *</label>
              <input id="swal-novo-user-email" type="email" class="swal2-input" autocomplete="off" placeholder="Ex: joao@empresa.com" style="margin:0; width:100%; box-sizing:border-box;">
            </div>
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Perfil de Acesso *</label>
              <select id="swal-novo-user-tipo" class="swal2-input" style="margin:0; width:100%; box-sizing:border-box; padding:0.5rem; height:42px;">
                <option value="usuario">Usuário Padrão (Permissões Personalizáveis)</option>
                <option value="admin">Administrador (Acesso Total)</option>
              </select>
            </div>
          </div>
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.65rem;">
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Senha Inicial (mín. 8) *</label>
              <input id="swal-novo-user-senha" type="password" class="swal2-input" placeholder="Digite uma senha forte" style="margin:0; width:100%; box-sizing:border-box;">
            </div>
            <div>
              <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Confirmar Senha *</label>
              <input id="swal-novo-user-confirmar" type="password" class="swal2-input" placeholder="Confirme a senha" style="margin:0; width:100%; box-sizing:border-box;">
            </div>
          </div>
          ${montarHtmlPainelPermissoes("swal-novo-user", null, false)}
        </div>
      `,
      didOpen: () => {
        vincularTogglePerfilPermissoes("swal-novo-user-tipo", "swal-novo-user");
        const inputLogin = document.getElementById("swal-novo-user-login");
        if (inputLogin) {
          inputLogin.addEventListener("keydown", (e) => {
            if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && !/^[a-zA-Z0-9]$/.test(e.key)) {
              e.preventDefault();
            }
          });
          inputLogin.addEventListener("input", () => {
            const pos = inputLogin.selectionStart;
            const antes = inputLogin.value;
            const limpo = antes
              .normalize("NFD")
              .replace(/[\u0300-\u036f]/g, "")
              .replace(/[^a-zA-Z0-9]/g, "");
            if (antes !== limpo) {
              const diff = antes.length - limpo.length;
              inputLogin.value = limpo;
              const novaPos = Math.max(0, (pos || limpo.length) - diff);
              inputLogin.setSelectionRange(novaPos, novaPos);
            }
          });
        }
        vincularLimpezaErroAoEditar(Swal.getHtmlContainer());
      },
      focusConfirm: false,
      showCancelButton: true,
      confirmButtonText: "Cadastrar Usuário",
      cancelButtonText: "Cancelar",
      confirmButtonColor: "var(--primaria)",
      reverseButtons: true,
      preConfirm: () => {
        limparErrosFormulario(Swal.getHtmlContainer());
        const username = (document.getElementById("swal-novo-user-login")?.value || "").trim().toLowerCase();
        const nomeCompleto = (document.getElementById("swal-novo-user-nome")?.value || "").trim();
        const email = (document.getElementById("swal-novo-user-email")?.value || "").trim().toLowerCase();
        const tipo = document.getElementById("swal-novo-user-tipo")?.value || "usuario";
        const senha = document.getElementById("swal-novo-user-senha")?.value || "";
        const confirmar = document.getElementById("swal-novo-user-confirmar")?.value || "";
        const permissoes = coletarPermissoesDoPainel("swal-novo-user");

        if (!username) {
          mostrarErroCampo("swal-novo-user-login", "Informe o login (username) do usuário.", true);
          return false;
        }
        if (username.length < 3) {
          mostrarErroCampo("swal-novo-user-login", "O login deve ter pelo menos 3 caracteres.", true);
          return false;
        }
        if (!/^[a-z0-9]+$/.test(username)) {
          mostrarErroCampo("swal-novo-user-login", "Use apenas letras e números, sem símbolos ou espaços.", true);
          return false;
        }
        if (!nomeCompleto) {
          mostrarErroCampo("swal-novo-user-nome", "Informe o nome completo do usuário.", true);
          return false;
        }
        if (!email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
          mostrarErroCampo("swal-novo-user-email", "Informe um endereço de e-mail válido (ex: nome@empresa.com).", true);
          return false;
        }
        if (!senha || senha.length < 8) {
          mostrarErroCampo("swal-novo-user-senha", "A senha deve ter no mínimo 8 caracteres.", true);
          return false;
        }
        if (senha !== confirmar) {
          mostrarErroCampo("swal-novo-user-confirmar", "As senhas não conferem. Digite a mesma senha novamente.", true);
          return false;
        }
        return { username, nome_completo: nomeCompleto, email, tipo, senha, permissoes };
      }
    });

    if (!formValues) return;

    try {
      const res = await fetch("/api/usuarios", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(formValues)
      });
      const data = await res.json();
      if (res.ok && data.sucesso) {
        avisarSucesso(data.mensagem || "Usuário cadastrado com sucesso!");
        await carregarUsuarios();
      } else {
        Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Falha ao cadastrar usuário." });
      }
    } catch (err) {
      Swal.fire({ icon: "error", title: "Erro", text: err.message });
    }
  });
}

async function editarUsuario(id, nomeAtual, tipoAtual, ativoAtual) {
  const ehProprio = CURRENT_USER_ID !== null && id === CURRENT_USER_ID;
  const uObj = (estado.usuarios || []).find((x) => x.id === id);
  const permsAtuais = uObj ? uObj.permissoes : null;
  const emailAtual = uObj && uObj.email ? uObj.email : "";
  const avisoProprio = ehProprio
    ? `<div style="padding:0.5rem; background:#eff6ff; border-radius:6px; font-size:0.75rem; color:#1e40af; margin-bottom:0.5rem;">
         Você está editando sua própria conta logada. Por segurança, o perfil e o status não podem ser alterados nesta tela.
       </div>`
    : "";

  const { value: formValues } = await Swal.fire({
    title: "Editar Usuário",
    width: 650,
    html: `
      <div style="text-align:left; display:flex; flex-direction:column; gap:0.65rem;">
        ${avisoProprio}
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.65rem;">
          <div>
            <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Nome Completo *</label>
            <input id="swal-edit-user-nome" class="swal2-input" value="${escapeHtml(nomeAtual)}" style="margin:0; width:100%; box-sizing:border-box;">
          </div>
          <div>
            <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">E-mail (para recuperação) *</label>
            <input id="swal-edit-user-email" type="email" class="swal2-input" value="${escapeHtml(emailAtual)}" placeholder="Ex: usuario@empresa.com" style="margin:0; width:100%; box-sizing:border-box;">
          </div>
        </div>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.65rem;">
          <div>
            <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Perfil de Acesso</label>
            <select id="swal-edit-user-tipo" class="swal2-input" ${ehProprio ? "disabled" : ""} style="margin:0; width:100%; box-sizing:border-box; padding:0.5rem; height:42px;">
              <option value="usuario" ${tipoAtual === "usuario" ? "selected" : ""}>Usuário Padrão</option>
              <option value="admin" ${tipoAtual === "admin" ? "selected" : ""}>Administrador</option>
            </select>
          </div>
          <div>
            <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Status da Conta</label>
            <select id="swal-edit-user-status" class="swal2-input" ${ehProprio ? "disabled" : ""} style="margin:0; width:100%; box-sizing:border-box; padding:0.5rem; height:42px;">
              <option value="true" ${ativoAtual ? "selected" : ""}>Ativo (Acesso Liberado)</option>
              <option value="false" ${!ativoAtual ? "selected" : ""}>Inativo (Acesso Bloqueado)</option>
            </select>
          </div>
        </div>
        ${montarHtmlPainelPermissoes("swal-edit-user", permsAtuais, tipoAtual === "admin")}
      </div>
    `,
    didOpen: () => {
      vincularTogglePerfilPermissoes("swal-edit-user-tipo", "swal-edit-user");
      vincularLimpezaErroAoEditar(Swal.getHtmlContainer());
    },
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: "Salvar Alterações",
    cancelButtonText: "Cancelar",
    confirmButtonColor: "var(--primaria)",
    reverseButtons: true,
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const nomeCompleto = (document.getElementById("swal-edit-user-nome")?.value || "").trim();
      const email = (document.getElementById("swal-edit-user-email")?.value || "").trim().toLowerCase();
      const tipo = ehProprio ? tipoAtual : document.getElementById("swal-edit-user-tipo")?.value || "usuario";
      const ativo = ehProprio ? true : document.getElementById("swal-edit-user-status")?.value === "true";
      const permissoes = coletarPermissoesDoPainel("swal-edit-user");

      if (!nomeCompleto) {
        mostrarErroCampo("swal-edit-user-nome", "Informe o nome completo do usuário.", true);
        return false;
      }
      if (!email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
        mostrarErroCampo("swal-edit-user-email", "Informe um endereço de e-mail válido (ex: nome@empresa.com).", true);
        return false;
      }
      return { nome_completo: nomeCompleto, email, tipo, ativo, permissoes };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch(`/api/usuarios/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(formValues)
    });
    const contentType = res.headers.get("content-type") || "";
    if (res.redirected || !contentType.includes("application/json")) {
      window.location.href = "/login";
      return;
    }
    const data = await res.json();
    if (res.ok && data.sucesso) {
      if (ehProprio && data.usuario) {
        const novoNome = data.usuario.nome_completo || data.usuario.username || "";
        const elHeaderNome = document.querySelector(".usuario-header-nome");
        if (elHeaderNome) elHeaderNome.textContent = novoNome;
        const elContaNome = document.getElementById("conta-resumo-nome");
        if (elContaNome) elContaNome.textContent = novoNome;
      }
      avisarSucesso(data.mensagem || "Usuário atualizado com sucesso!");
      await carregarUsuarios();
    } else {
      Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Falha ao atualizar usuário." });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

async function enviarLinkResetPorEmailAdmin(id, email) {
  try {
    Swal.fire({
      title: "Enviando código OTP...",
      text: `Disparando código de 6 dígitos para ${email}`,
      allowOutsideClick: false,
      didOpen: () => Swal.showLoading(),
    });
    const res = await fetch(`/api/usuarios/${id}/enviar-otp-reset`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.sucesso) {
      Swal.fire({ icon: "success", title: "Código OTP Enviado!", text: data.mensagem, confirmButtonColor: "var(--primaria)" });
    } else {
      Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Não foi possível enviar o código OTP." });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

async function redefinirSenhaUsuario(id, username) {
  const uObj = (estado.usuarios || []).find((x) => x.id === id);
  const emailUser = uObj && uObj.email ? uObj.email : "";
  const blocoEmailLink = emailUser
    ? `<div style="padding:0.65rem 0.75rem; background:#eff6ff; border:1px solid #bfdbfe; border-radius:8px; display:flex; align-items:center; justify-content:space-between; gap:0.5rem;">
         <div style="font-size:0.78rem; color:#1e3a8a; line-height:1.35;">
           <strong>Código OTP por E-mail (Supabase):</strong><br>${escapeHtml(emailUser)}
         </div>
         <button type="button" id="btn-disparar-link-email" class="btn btn-primario" style="font-size:0.75rem; padding:0.4rem 0.7rem; white-space:nowrap;">
           Enviar OTP
         </button>
       </div>`
    : `<div style="padding:0.55rem 0.75rem; background:#fffbeb; border:1px solid #fde68a; border-radius:8px; font-size:0.76rem; color:#92400e;">
         Este usuário ainda não possui e-mail cadastrado para receber código OTP de recuperação.
       </div>`;

  const { value: formValues } = await Swal.fire({
    title: "Redefinir Senha",
    html: `
      <div style="text-align:left; display:flex; flex-direction:column; gap:0.75rem;">
        ${blocoEmailLink}
        <hr style="border:none; border-top:1px solid var(--cinza-200); margin:0.15rem 0;" />
        <p style="font-size:0.82rem; color:var(--cinza-600); margin:0;">
          Ou defina manualmente uma nova senha para <strong>"${escapeHtml(username)}"</strong>:
        </p>
        <div>
          <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Nova Senha (mín. 10 caracteres, número e símbolo) *</label>
          <input id="swal-reset-senha" type="password" class="swal2-input" placeholder="Digite a nova senha" style="margin:0; width:100%; box-sizing:border-box;">
        </div>
        <div>
          <label style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.25rem;">Confirmar Nova Senha *</label>
          <input id="swal-reset-confirmar" type="password" class="swal2-input" placeholder="Confirme a nova senha" style="margin:0; width:100%; box-sizing:border-box;">
        </div>
      </div>
    `,
    didOpen: () => {
      const btnEmail = document.getElementById("btn-disparar-link-email");
      if (btnEmail) {
        btnEmail.addEventListener("click", () => {
          Swal.close();
          enviarLinkResetPorEmailAdmin(id, emailUser);
        });
      }
      vincularLimpezaErroAoEditar(Swal.getHtmlContainer());
    },
    focusConfirm: false,
    showCancelButton: true,
    confirmButtonText: "Salvar Senha Manual",
    cancelButtonText: "Cancelar",
    confirmButtonColor: "var(--primaria)",
    reverseButtons: true,
    preConfirm: () => {
      limparErrosFormulario(Swal.getHtmlContainer());
      const novaSenha = document.getElementById("swal-reset-senha")?.value || "";
      const confirmar = document.getElementById("swal-reset-confirmar")?.value || "";

      if (!novaSenha || novaSenha.length < 10) {
        mostrarErroCampo("swal-reset-senha", "A nova senha deve ter no mínimo 10 caracteres (com número e caractere especial).", true);
        return false;
      }
      if (novaSenha !== confirmar) {
        mostrarErroCampo("swal-reset-confirmar", "As senhas não conferem. Digite exatamente a mesma senha.", true);
        return false;
      }
      return { nova_senha: novaSenha, confirmar };
    }
  });

  if (!formValues) return;

  try {
    const res = await fetch(`/api/usuarios/${id}/senha`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(formValues)
    });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || "Senha redefinida com sucesso!");
    } else {
      Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Falha ao redefinir senha." });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

async function confirmarExcluirUsuario(id, username) {
  const result = await Swal.fire({
    title: "Excluir Usuário?",
    html: `Deseja realmente excluir o usuário <b>"${escapeHtml(username)}"</b>?<br><small style="color:#6b7280;">Esta ação é irreversível.</small>`,
    icon: "warning",
    showCancelButton: true,
    confirmButtonColor: "#dc2626",
    cancelButtonColor: "#6b7280",
    confirmButtonText: "Sim, excluir",
    cancelButtonText: "Cancelar",
    reverseButtons: true
  });

  if (!result.isConfirmed) return;

  try {
    const res = await fetch(`/api/usuarios/${id}`, { method: "DELETE" });
    const data = await res.json();
    if (res.ok && data.sucesso) {
      avisarSucesso(data.mensagem || "Usuário excluído com sucesso!");
      await carregarUsuarios();
    } else {
      Swal.fire({ icon: "error", title: "Não foi possível excluir", text: data.erro || "Erro desconhecido." });
    }
  } catch (err) {
    Swal.fire({ icon: "error", title: "Erro", text: err.message });
  }
}

// ── Trocar Senha (SweetAlert2) ──────────────────────────────────────────
const btnTrocarSenha = document.getElementById("btn-abrir-modal-trocar-senha");
if (btnTrocarSenha) {
  btnTrocarSenha.addEventListener("click", async () => {
    const { value: formValues } = await Swal.fire({
      title: "Trocar Senha",
      html: `
        <div style="display:flex; flex-direction:column; gap:0.85rem; text-align:left; margin-top:0.6rem;">
          <div>
            <label for="swal-senha-atual" style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.3rem;">Senha Atual</label>
            <input id="swal-senha-atual" type="password" class="swal2-input" placeholder="Digite sua senha atual" style="margin:0; width:100%; box-sizing:border-box;">
          </div>
          <div>
            <label for="swal-nova-senha" style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.3rem;">Nova Senha (mín. 10 caracteres, número e símbolo)</label>
            <input id="swal-nova-senha" type="password" class="swal2-input" placeholder="Digite a nova senha" style="margin:0; width:100%; box-sizing:border-box;">
          </div>
          <div>
            <label for="swal-confirmar-senha" style="font-size:0.8rem; font-weight:600; color:var(--cinza-700); display:block; margin-bottom:0.3rem;">Confirmar Nova Senha</label>
            <input id="swal-confirmar-senha" type="password" class="swal2-input" placeholder="Confirme a nova senha" style="margin:0; width:100%; box-sizing:border-box;">
          </div>
        </div>
      `,
      showCancelButton: true,
      confirmButtonText: "Salvar Nova Senha",
      cancelButtonText: "Cancelar",
      confirmButtonColor: "var(--primaria)",
      reverseButtons: true,
      didOpen: () => {
        const inputAtual = document.getElementById("swal-senha-atual");
        if (inputAtual) inputAtual.focus();
        vincularLimpezaErroAoEditar(Swal.getHtmlContainer());
      },
      preConfirm: () => {
        limparErrosFormulario(Swal.getHtmlContainer());
        const senhaAtual = (document.getElementById("swal-senha-atual")?.value || "").trim();
        const novaSenha = document.getElementById("swal-nova-senha")?.value || "";
        const confirmar = document.getElementById("swal-confirmar-senha")?.value || "";

        if (!senhaAtual) {
          mostrarErroCampo("swal-senha-atual", "Informe sua senha atual.", true);
          return false;
        }
        if (novaSenha.length < 10) {
          mostrarErroCampo("swal-nova-senha", "A nova senha deve ter no mínimo 10 caracteres (com número e caractere especial).", true);
          return false;
        }
        if (!confirmar || novaSenha !== confirmar) {
          mostrarErroCampo("swal-confirmar-senha", "As senhas não conferem. Digite exatamente a mesma senha.", true);
          return false;
        }
        return { senha_atual: senhaAtual, nova_senha: novaSenha, confirmar: confirmar };
      }
    });

    if (formValues) {
      Swal.fire({
        title: "Atualizando senha...",
        text: "Aguarde um instante.",
        allowOutsideClick: false,
        didOpen: () => {
          Swal.showLoading();
        }
      });

      try {
        const res = await fetch("/api/trocar-senha", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(formValues)
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.erro || `Erro ao processar alteração (${res.status}).`);
        }
        Swal.fire({
          icon: "success",
          title: "Sucesso!",
          text: data.mensagem || "Senha atualizada com sucesso.",
          confirmButtonColor: "var(--primaria)"
        });
      } catch (err) {
        Swal.fire({
          icon: "error",
          title: "Não foi possível trocar a senha",
          text: err.message,
          confirmButtonColor: "var(--primaria)"
        });
      }
    }
  });
}
