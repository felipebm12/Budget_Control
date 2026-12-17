// ── Módulo Minha Conta (Alteração de E-mail via OTP e Telefone) ──────────────
(() => {
  "use strict";

  const btnAbrir = document.getElementById("btn-abrir-modal-minha-conta");
  const modal = document.getElementById("modal-minha-conta");
  if (!btnAbrir || !modal) return;

  const elNome = document.getElementById("conta-resumo-nome");
  const elUsername = document.getElementById("conta-resumo-username");
  const elEmail = document.getElementById("conta-resumo-email");
  const elTelefone = document.getElementById("conta-resumo-telefone");

  const formSolicitarEmail = document.getElementById("form-conta-solicitar-email");
  const inpNovoEmail = document.getElementById("conta-novo-email");
  const inpEmailSenha = document.getElementById("conta-email-senha-atual");
  const btnEnviarOtpEmail = document.getElementById("btn-conta-enviar-otp-email");

  const formConfirmarEmail = document.getElementById("form-conta-confirmar-email");
  const lblEmailPendente = document.getElementById("conta-email-pendente-lbl");
  const inpOtpEmail = document.getElementById("conta-codigo-otp-email");
  const btnConfirmarOtpEmail = document.getElementById("btn-conta-confirmar-otp-email");

  const formTelefone = document.getElementById("form-conta-telefone");
  const inpNovoTelefone = document.getElementById("conta-novo-telefone");
  const inpTelSenha = document.getElementById("conta-tel-senha-atual");
  const btnSalvarTelefone = document.getElementById("btn-conta-salvar-telefone");

  let cooldownTimer = null;

  function iniciarCooldownReenvio(segundos) {
    if (cooldownTimer) {
      window.clearInterval(cooldownTimer);
      cooldownTimer = null;
    }
    let restante = parseInt(segundos || 0, 10) || 0;
    if (!btnEnviarOtpEmail) return;
    if (restante <= 0) {
      btnEnviarOtpEmail.disabled = false;
      btnEnviarOtpEmail.textContent = "Enviar Código de Verificação";
      return;
    }
    const atualizar = () => {
      if (restante > 0) {
        btnEnviarOtpEmail.disabled = true;
        btnEnviarOtpEmail.textContent = `Aguarde ${restante}s para reenviar`;
      } else {
        btnEnviarOtpEmail.disabled = false;
        btnEnviarOtpEmail.textContent = "Enviar Código de Verificação";
      }
    };
    atualizar();
    cooldownTimer = window.setInterval(() => {
      restante -= 1;
      atualizar();
      if (restante <= 0) {
        window.clearInterval(cooldownTimer);
        cooldownTimer = null;
      }
    }, 1000);
  }

  async function carregarDadosMinhaConta() {
    try {
      const res = await fetch("/api/minha-conta");
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.erro || "Falha ao carregar dados da conta.");
      }
      if (elNome) elNome.textContent = data.nome_completo || data.username || "";
      if (elUsername) elUsername.textContent = `@${data.username || ""}`;
      if (elEmail) elEmail.textContent = data.email || "Não informado";
      if (elTelefone) elTelefone.textContent = data.telefone || "Não informado";
      if (inpNovoTelefone) inpNovoTelefone.value = data.telefone || "";
      if (inpEmailSenha) inpEmailSenha.value = "";
      if (inpTelSenha) inpTelSenha.value = "";

      if (data.email_pendente && formConfirmarEmail && lblEmailPendente) {
        lblEmailPendente.textContent = data.email_pendente;
        formConfirmarEmail.hidden = false;
      } else if (formConfirmarEmail) {
        formConfirmarEmail.hidden = true;
      }
      iniciarCooldownReenvio(data.cooldown_reenvio || 0);
    } catch (err) {
      Swal.fire({ icon: "error", title: "Erro", text: err.message });
    }
  }

  btnAbrir.addEventListener("click", async () => {
    modal.classList.add("aberto");
    await carregarDadosMinhaConta();
  });

  if (inpOtpEmail) {
    inpOtpEmail.addEventListener("input", () => {
      inpOtpEmail.value = (inpOtpEmail.value || "").replace(/\D/g, "").slice(0, 6);
    });
  }

  if (formSolicitarEmail) {
    formSolicitarEmail.addEventListener("submit", async (e) => {
      e.preventDefault();
      const novoEmail = (inpNovoEmail?.value || "").trim();
      const senhaAtual = inpEmailSenha?.value || "";
      if (!novoEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(novoEmail)) {
        Swal.fire({ icon: "warning", title: "E-mail inválido", text: "Informe um novo endereço de e-mail válido." });
        inpNovoEmail?.focus();
        return;
      }
      if (!senhaAtual) {
        Swal.fire({ icon: "warning", title: "Senha obrigatória", text: "Informe sua senha atual para solicitar a troca de e-mail." });
        inpEmailSenha?.focus();
        return;
      }
      if (btnEnviarOtpEmail) {
        btnEnviarOtpEmail.disabled = true;
        btnEnviarOtpEmail.textContent = "Enviando código...";
      }
      try {
        const res = await fetch("/api/minha-conta/email/solicitar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ novo_email: novoEmail, senha_atual: senhaAtual }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.sucesso) {
          if (lblEmailPendente) lblEmailPendente.textContent = data.email_destino || novoEmail;
          if (formConfirmarEmail) formConfirmarEmail.hidden = false;
          if (inpEmailSenha) inpEmailSenha.value = "";
          if (inpOtpEmail) {
            inpOtpEmail.value = "";
            inpOtpEmail.focus();
          }
          iniciarCooldownReenvio(data.cooldown_segundos || 60);
          Swal.fire({
            icon: "info",
            title: "Código Enviado",
            text: data.mensagem,
            confirmButtonColor: "var(--primaria)",
          });
        } else {
          iniciarCooldownReenvio(0);
          Swal.fire({ icon: "error", title: "Não foi possível enviar", text: data.erro || "Falha ao solicitar alteração de e-mail." });
        }
      } catch (err) {
        iniciarCooldownReenvio(0);
        Swal.fire({ icon: "error", title: "Erro", text: err.message });
      }
    });
  }

  if (formConfirmarEmail) {
    formConfirmarEmail.addEventListener("submit", async (e) => {
      e.preventDefault();
      const codigo = (inpOtpEmail?.value || "").replace(/\D/g, "");
      if (!/^\d{6}$/.test(codigo)) {
        Swal.fire({ icon: "warning", title: "Código incompleto", text: "Digite os 6 dígitos numéricos enviados para o novo e-mail." });
        inpOtpEmail?.focus();
        return;
      }
      if (btnConfirmarOtpEmail) {
        btnConfirmarOtpEmail.disabled = true;
        btnConfirmarOtpEmail.textContent = "Confirmando...";
      }
      try {
        const res = await fetch("/api/minha-conta/email/confirmar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ codigo_otp: codigo }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.sucesso) {
          if (elEmail) elEmail.textContent = data.email || "Não informado";
          if (inpNovoEmail) inpNovoEmail.value = "";
          if (inpOtpEmail) inpOtpEmail.value = "";
          formConfirmarEmail.hidden = true;
          iniciarCooldownReenvio(0);
          Swal.fire({
            icon: "success",
            title: "E-mail Atualizado!",
            text: data.mensagem,
            confirmButtonColor: "var(--primaria)",
          });
        } else {
          Swal.fire({ icon: "error", title: "Código Inválido", text: data.erro || "Não foi possível confirmar o código OTP." });
        }
      } catch (err) {
        Swal.fire({ icon: "error", title: "Erro", text: err.message });
      } finally {
        if (btnConfirmarOtpEmail) {
          btnConfirmarOtpEmail.disabled = false;
          btnConfirmarOtpEmail.textContent = "Confirmar Novo E-mail";
        }
      }
    });
  }

  if (formTelefone) {
    formTelefone.addEventListener("submit", async (e) => {
      e.preventDefault();
      const telefone = (inpNovoTelefone?.value || "").trim();
      const senhaAtual = inpTelSenha?.value || "";
      if (!senhaAtual) {
        Swal.fire({ icon: "warning", title: "Senha obrigatória", text: "Informe sua senha atual para alterar o telefone." });
        inpTelSenha?.focus();
        return;
      }
      if (btnSalvarTelefone) {
        btnSalvarTelefone.disabled = true;
        btnSalvarTelefone.textContent = "Salvando...";
      }
      try {
        const res = await fetch("/api/minha-conta/telefone", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ telefone, senha_atual: senhaAtual }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.sucesso) {
          if (elTelefone) elTelefone.textContent = data.telefone || "Não informado";
          if (inpNovoTelefone) inpNovoTelefone.value = data.telefone || "";
          if (inpTelSenha) inpTelSenha.value = "";
          Swal.fire({
            icon: "success",
            title: "Telefone Atualizado!",
            text: data.mensagem,
            confirmButtonColor: "var(--primaria)",
          });
        } else {
          Swal.fire({ icon: "error", title: "Erro", text: data.erro || "Não foi possível atualizar o telefone." });
        }
      } catch (err) {
        Swal.fire({ icon: "error", title: "Erro", text: err.message });
      } finally {
        if (btnSalvarTelefone) {
          btnSalvarTelefone.disabled = false;
          btnSalvarTelefone.textContent = "Salvar Telefone";
        }
      }
    });
  }
})();
