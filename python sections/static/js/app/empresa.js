// ── Identidade da Empresa (Nome e Ícone do Cabeçalho) ──────────────────
const CATALOGO_ICONES_EMPRESA = [
  {
    chave: "cifrao",
    rotulo: "Finanças",
    svg: `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>`,
  },
  {
    chave: "predio",
    rotulo: "Edifício",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18"/><path d="M5 21V7l8-4v18"/><path d="M19 21V11l-6-4"/><path d="M9 9v.01"/><path d="M9 12v.01"/><path d="M9 15v.01"/></svg>`,
  },
  {
    chave: "maleta",
    rotulo: "Negócios",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="7" width="20" height="14" rx="2" ry="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>`,
  },
  {
    chave: "grafico",
    rotulo: "Crescimento",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>`,
  },
  {
    chave: "escudo",
    rotulo: "Governança",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>`,
  },
  {
    chave: "estrela",
    rotulo: "Marca",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`,
  },
  {
    chave: "globo",
    rotulo: "Global",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
  },
  {
    chave: "loja",
    rotulo: "Comércio",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M3 9l2-5h14l2 5"/><path d="M3 9h18v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9z"/><path d="M9 21V13h6v8"/></svg>`,
  },
  {
    chave: "industria",
    rotulo: "Indústria",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M2 20h20"/><path d="M4 20V8l6 4V8l6 4V4h4v16"/></svg>`,
  },
  {
    chave: "engrenagem",
    rotulo: "Operações",
    svg: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
  },
];

let empresaConfigAtual = {
  nome_empresa: (typeof EMPRESA_CONFIG_INICIAL !== "undefined" && EMPRESA_CONFIG_INICIAL?.nome_empresa) || "Controle Corporativo de Despesas",
  icone_tipo: (typeof EMPRESA_CONFIG_INICIAL !== "undefined" && EMPRESA_CONFIG_INICIAL?.icone_tipo) || "preset",
  icone_preset: (typeof EMPRESA_CONFIG_INICIAL !== "undefined" && EMPRESA_CONFIG_INICIAL?.icone_preset) || "cifrao",
  icone_imagem: (typeof EMPRESA_CONFIG_INICIAL !== "undefined" && EMPRESA_CONFIG_INICIAL?.icone_imagem) || null,
};

let rascunhoEmpresa = { ...empresaConfigAtual };

function obterSvgIconeEmpresa(chave) {
  const encontrado = CATALOGO_ICONES_EMPRESA.find((item) => item.chave === chave);
  return (encontrado || CATALOGO_ICONES_EMPRESA[0]).svg;
}

function renderizarIconeEmElemento(container, cfg) {
  if (!container) return;
  const usaUpload = Boolean(cfg.icone_tipo === "upload" && cfg.icone_imagem);
  if (container.classList.contains("header-logo")) {
    container.classList.toggle("header-logo--img", usaUpload);
  }
  if (usaUpload) {
    container.innerHTML = "";
    const img = document.createElement("img");
    img.src = cfg.icone_imagem;
    img.alt = `Logo ${cfg.nome_empresa || "Empresa"}`;
    img.className = "header-logo-img";
    container.appendChild(img);
  } else {
    container.innerHTML = obterSvgIconeEmpresa(cfg.icone_preset);
  }
}

function aplicarIdentidadeNoCabecalho(cfg) {
  // Suporta tanto o layout novo (sidebar) quanto o legado (header standalone)
  const logoEl = document.getElementById("sidebar-brand-logo")
              || document.getElementById("header-brand-logo");
  const tituloEl = document.getElementById("sidebar-brand-titulo")
                || document.getElementById("header-brand-titulo");
  renderizarIconeEmElemento(logoEl, cfg);
  if (tituloEl) {
    tituloEl.textContent = cfg.nome_empresa || "Controle Corporativo de Despesas";
  }
}

// Aplica o ícone preset correto logo ao carregar a página
aplicarIdentidadeNoCabecalho(empresaConfigAtual);

// ── Lógica do Modal de Identidade da Empresa (Exclusivo Admin) ─────────
(() => {
  const modal = document.getElementById("modal-identidade-empresa");
  const form = document.getElementById("form-identidade-empresa");
  if (!modal || !form) return;

  const inputNome = document.getElementById("emp-nome");
  const contadorNome = document.getElementById("emp-nome-contador");
  const gridIcones = document.getElementById("emp-icones-grid");
  const inputArquivo = document.getElementById("emp-icone-arquivo");
  const uploadStatus = document.getElementById("emp-upload-status");
  const uploadThumb = document.getElementById("emp-upload-thumb");
  const uploadNomeArq = document.getElementById("emp-upload-nome-arquivo");
  const btnRemoverImg = document.getElementById("btn-emp-remover-imagem");
  const btnSalvar = document.getElementById("btn-salvar-identidade-empresa");
  const btnResetar = document.getElementById("btn-resetar-identidade-empresa");
  const dicaSalvar = document.getElementById("emp-dica-salvar");
  const previewLogo = document.getElementById("emp-preview-logo");
  const previewTitulo = document.getElementById("emp-preview-titulo");

  vincularLimpezaErroAoEditar(form);

  function montarGradeIcones() {
    if (!gridIcones) return;
    gridIcones.innerHTML = "";
    CATALOGO_ICONES_EMPRESA.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "emp-icone-opcao";
      btn.dataset.icone = item.chave;
      btn.setAttribute("aria-pressed", "false");
      btn.innerHTML = `${item.svg}<span>${escapeHtml(item.rotulo)}</span>`;
      btn.addEventListener("click", () => {
        rascunhoEmpresa.icone_preset = item.chave;
        rascunhoEmpresa.icone_tipo = "preset";
        atualizarInterfaceModalEmpresa();
      });
      gridIcones.appendChild(btn);
    });
  }

  function alternarAbaTipoIcone(tipo) {
    rascunhoEmpresa.icone_tipo = tipo;
    limparErroCampo("emp-icone-arquivo");
    atualizarInterfaceModalEmpresa();
  }

  document.querySelectorAll(".emp-tipo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      alternarAbaTipoIcone(btn.getAttribute("data-emp-tipo"));
    });
  });

  function houveAlteracaoEmpresa() {
    return (
      (rascunhoEmpresa.nome_empresa || "").trim() !== (empresaConfigAtual.nome_empresa || "").trim() ||
      rascunhoEmpresa.icone_tipo !== empresaConfigAtual.icone_tipo ||
      rascunhoEmpresa.icone_preset !== empresaConfigAtual.icone_preset ||
      (rascunhoEmpresa.icone_imagem || null) !== (empresaConfigAtual.icone_imagem || null)
    );
  }

  function atualizarInterfaceModalEmpresa() {
    const nomeTrim = (rascunhoEmpresa.nome_empresa || "").trim();
    if (contadorNome) {
      const len = (inputNome?.value || "").length;
      contadorNome.textContent = `${len}/80`;
      contadorNome.style.color = len >= 80 ? "var(--vermelho)" : "var(--cinza-400)";
    }

    // Tabs de tipo de ícone
    document.querySelectorAll(".emp-tipo-btn").forEach((b) => {
      const ativo = b.getAttribute("data-emp-tipo") === rascunhoEmpresa.icone_tipo;
      b.classList.toggle("ativo", ativo);
      b.setAttribute("aria-selected", ativo ? "true" : "false");
    });
    document.getElementById("emp-painel-preset")?.classList.toggle("ativo", rascunhoEmpresa.icone_tipo === "preset");
    document.getElementById("emp-painel-upload")?.classList.toggle("ativo", rascunhoEmpresa.icone_tipo === "upload");

    // Grade de ícones predefinidos
    gridIcones?.querySelectorAll(".emp-icone-opcao").forEach((b) => {
      const ativo = b.dataset.icone === rascunhoEmpresa.icone_preset;
      b.classList.toggle("ativo", ativo);
      b.setAttribute("aria-pressed", ativo ? "true" : "false");
    });

    // Status de imagem carregada
    if (uploadStatus && uploadThumb) {
      if (rascunhoEmpresa.icone_imagem) {
        uploadThumb.src = rascunhoEmpresa.icone_imagem;
        uploadStatus.style.display = "flex";
      } else {
        uploadStatus.style.display = "none";
      }
    }

    // Pré-visualização ao vivo
    renderizarIconeEmElemento(previewLogo, rascunhoEmpresa);
    if (previewTitulo) {
      previewTitulo.textContent = nomeTrim || "Nome da sua empresa";
    }

    // Estado do botão Salvar com explicação clara quando desativado
    const alterado = houveAlteracaoEmpresa();
    const faltaImagem = rascunhoEmpresa.icone_tipo === "upload" && !rascunhoEmpresa.icone_imagem;
    const nomeCurto = nomeTrim.length < 2;
    const podeSalvar = alterado && !faltaImagem && !nomeCurto;

    if (btnSalvar) {
      btnSalvar.disabled = !podeSalvar;
      btnSalvar.setAttribute("aria-disabled", podeSalvar ? "false" : "true");
    }
    if (dicaSalvar) {
      if (!alterado) {
        dicaSalvar.innerHTML = "Faça alguma alteração no nome ou ícone para liberar o botão <strong>Salvar Identidade</strong>.";
        dicaSalvar.style.display = "block";
      } else if (nomeCurto) {
        dicaSalvar.innerHTML = "Digite um nome de empresa com pelo menos <strong>2 caracteres</strong> para liberar o salvamento.";
        dicaSalvar.style.display = "block";
      } else if (faltaImagem) {
        dicaSalvar.innerHTML = "Selecione um arquivo de imagem (PNG, JPG ou WebP) para liberar o botão <strong>Salvar Identidade</strong>.";
        dicaSalvar.style.display = "block";
      } else {
        dicaSalvar.style.display = "none";
      }
    }
  }

  function redimensionarLogoParaDataUrl(arquivo) {
    return new Promise((resolve, reject) => {
      if (!["image/png", "image/jpeg", "image/webp"].includes(arquivo.type)) {
        reject(new Error("Formato não suportado. Envie uma imagem PNG, JPG ou WebP."));
        return;
      }
      if (arquivo.size > 4 * 1024 * 1024) {
        reject(new Error("A imagem é muito grande (máximo 4 MB). Escolha um arquivo menor."));
        return;
      }
      const MAX_LARGURA = 480;
      const MAX_ALTURA = 240;
      const MAX_DATA_URL_CHARS = 390_000;

      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Não foi possível ler o arquivo selecionado."));
      reader.onload = () => {
        const img = new Image();
        img.onerror = () => reject(new Error("Arquivo de imagem inválido ou corrompido."));
        img.onload = () => {
          const escalaBase = Math.min(1, MAX_LARGURA / img.width, MAX_ALTURA / img.height);
          const canvas = document.createElement("canvas");
          const ctx = canvas.getContext("2d");
          if (!ctx) {
            reject(new Error("Não foi possível processar a imagem no navegador."));
            return;
          }

          function desenhar(fator, fundoBranco = false) {
            const w = Math.max(1, Math.round(img.width * escalaBase * fator));
            const h = Math.max(1, Math.round(img.height * escalaBase * fator));
            canvas.width = w;
            canvas.height = h;
            ctx.clearRect(0, 0, w, h);
            if (fundoBranco) {
              ctx.fillStyle = "#ffffff";
              ctx.fillRect(0, 0, w, h);
            }
            ctx.imageSmoothingEnabled = true;
            ctx.imageSmoothingQuality = "high";
            ctx.drawImage(img, 0, 0, w, h);
          }

          const fatores = [1, 0.8, 0.64, 0.5];
          for (const fator of fatores) {
            desenhar(fator, false);
            const pngUrl = canvas.toDataURL("image/png");
            if (pngUrl.length <= MAX_DATA_URL_CHARS) {
              resolve(pngUrl);
              return;
            }
            const webpUrl = canvas.toDataURL("image/webp", 0.9);
            if (webpUrl.startsWith("data:image/webp;base64,") && webpUrl.length <= MAX_DATA_URL_CHARS) {
              resolve(webpUrl);
              return;
            }
          }

          for (const fator of [0.8, 0.64, 0.5]) {
            desenhar(fator, true);
            const jpgUrl = canvas.toDataURL("image/jpeg", 0.88);
            if (jpgUrl.length <= MAX_DATA_URL_CHARS) {
              resolve(jpgUrl);
              return;
            }
          }

          reject(new Error("A imagem ainda excede o limite de 300 KB após otimização. Escolha uma logo mais leve."));
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(arquivo);
    });
  }

  inputNome?.addEventListener("input", () => {
    rascunhoEmpresa.nome_empresa = inputNome.value;
    atualizarInterfaceModalEmpresa();
  });

  inputArquivo?.addEventListener("change", async () => {
    limparErroCampo("emp-icone-arquivo");
    const arquivo = inputArquivo.files && inputArquivo.files[0];
    if (!arquivo) return;
    try {
      const dataUrl = await redimensionarLogoParaDataUrl(arquivo);
      rascunhoEmpresa.icone_imagem = dataUrl;
      rascunhoEmpresa.icone_tipo = "upload";
      if (uploadNomeArq) uploadNomeArq.textContent = arquivo.name;
      atualizarInterfaceModalEmpresa();
    } catch (err) {
      inputArquivo.value = "";
      mostrarErroCampo("emp-icone-arquivo", err.message, true);
    }
  });

  btnRemoverImg?.addEventListener("click", () => {
    rascunhoEmpresa.icone_imagem = null;
    if (inputArquivo) inputArquivo.value = "";
    limparErroCampo("emp-icone-arquivo");
    atualizarInterfaceModalEmpresa();
  });

  function abrirModalIdentidadeEmpresa() {
    limparErrosFormulario(form);
    rascunhoEmpresa = { ...empresaConfigAtual };
    if (inputNome) inputNome.value = rascunhoEmpresa.nome_empresa;
    if (inputArquivo) inputArquivo.value = "";
    if (uploadNomeArq) uploadNomeArq.textContent = "Logo atual cadastrada";
    atualizarInterfaceModalEmpresa();
    abrirModal("modal-identidade-empresa");
    setTimeout(() => inputNome?.focus(), 60);
  }

  document.getElementById("btn-abrir-modal-identidade-empresa")?.addEventListener("click", () => {
    abrirModalIdentidadeEmpresa();
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    limparErrosFormulario(form);

    const nome = (inputNome?.value || "").trim();
    if (nome.length < 2) {
      mostrarErroCampo("emp-nome", "Informe um nome da empresa com pelo menos 2 caracteres.", true);
      return;
    }
    if (rascunhoEmpresa.icone_tipo === "upload" && !rascunhoEmpresa.icone_imagem) {
      mostrarErroCampo("emp-icone-arquivo", "Selecione uma imagem (PNG, JPG ou WebP) para salvar.", true);
      return;
    }

    btnSalvar.disabled = true;
    btnSalvar.textContent = "Salvando...";

    try {
      const res = await fetch("/api/configuracao-empresa", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nome_empresa: nome,
          icone_tipo: rascunhoEmpresa.icone_tipo,
          icone_preset: rascunhoEmpresa.icone_preset,
          icone_imagem: rascunhoEmpresa.icone_tipo === "upload" ? rascunhoEmpresa.icone_imagem : null,
        }),
      });
      const data = await res.json();
      if (!res.ok || data.erro) {
        throw new Error(data.erro || "Falha ao salvar a identidade da empresa.");
      }

      empresaConfigAtual = { ...data.configuracao };
      aplicarIdentidadeNoCabecalho(empresaConfigAtual);
      avisarSucesso(data.mensagem || "Identidade da empresa atualizada!");
      fecharModal("modal-identidade-empresa");
    } catch (err) {
      avisarErro(err.message);
    } finally {
      btnSalvar.textContent = "Salvar Identidade";
      atualizarInterfaceModalEmpresa();
    }
  });

  btnResetar?.addEventListener("click", async () => {
    const result = await Swal.fire({
      title: "Restaurar identidade padrão?",
      html: `O título voltará para <b>"Controle Corporativo de Despesas"</b> e o ícone será redefinido para o cifrão padrão.`,
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#dc2626",
      cancelButtonColor: "#6b7280",
      confirmButtonText: "Sim, restaurar padrão",
      cancelButtonText: "Cancelar",
      reverseButtons: true,
    });
    if (!result.isConfirmed) return;

    try {
      const res = await fetch("/api/configuracao-empresa", { method: "DELETE" });
      const data = await res.json();
      if (!res.ok || data.erro) {
        throw new Error(data.erro || "Falha ao restaurar o padrão.");
      }
      empresaConfigAtual = { ...data.configuracao };
      rascunhoEmpresa = { ...empresaConfigAtual };
      if (inputNome) inputNome.value = empresaConfigAtual.nome_empresa;
      if (inputArquivo) inputArquivo.value = "";
      aplicarIdentidadeNoCabecalho(empresaConfigAtual);
      atualizarInterfaceModalEmpresa();
      avisarSucesso(data.mensagem || "Identidade restaurada para o padrão!");
      fecharModal("modal-identidade-empresa");
    } catch (err) {
      avisarErro(err.message);
    }
  });

  montarGradeIcones();
  atualizarInterfaceModalEmpresa();
})();
