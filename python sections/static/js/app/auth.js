(() => {
  "use strict";

  function mostrarErroAuth(input, msg) {
    input.classList.add("campo-invalido");
    input.setAttribute("aria-invalid", "true");
    const wrap = input.closest(".login-input-wrap") || input;
    let err = wrap.nextElementSibling;
    if (!err || !err.classList.contains("campo-erro-msg")) {
      err = document.createElement("span");
      err.className = "campo-erro-msg";
      err.setAttribute("role", "alert");
      wrap.insertAdjacentElement("afterend", err);
    }
    err.textContent = msg;
  }

  function limparErroAuth(input) {
    input.classList.remove("campo-invalido");
    input.removeAttribute("aria-invalid");
    const wrap = input.closest(".login-input-wrap") || input;
    const err = wrap.nextElementSibling;
    if (err && err.classList.contains("campo-erro-msg")) err.remove();
  }

  // ── Tela de Login ──────────────────────────────────────────────────────────
  const formLogin = document.getElementById("form-login");
  if (formLogin) {
    const btnToggle = document.getElementById("btn-toggle-senha");
    const inputSenha = document.getElementById("senha");
    const inputUser = document.getElementById("username");
    const icoFechado = document.getElementById("ico-olho-fechado");
    const icoAberto = document.getElementById("ico-olho-aberto");

    if (btnToggle && inputSenha && icoFechado && icoAberto) {
      btnToggle.addEventListener("click", () => {
        const visivel = inputSenha.type === "text";
        inputSenha.type = visivel ? "password" : "text";
        icoFechado.style.display = visivel ? "" : "none";
        icoAberto.style.display = visivel ? "none" : "";
      });
    }

    [inputUser, inputSenha].filter(Boolean).forEach((el) => {
      el.addEventListener("input", () => limparErroAuth(el));
    });

    const card = document.getElementById("login-card");
    if (card && card.dataset.hasError === "true") {
      card.classList.add("shake");
      card.addEventListener("animationend", () => card.classList.remove("shake"), { once: true });
    }

    formLogin.addEventListener("submit", (e) => {
      let primeiroErro = null;
      if (inputUser && !inputUser.value.trim()) {
        mostrarErroAuth(inputUser, "Informe seu nome de usuário para entrar.");
        primeiroErro = primeiroErro || inputUser;
      }
      if (inputSenha && !inputSenha.value) {
        mostrarErroAuth(inputSenha, "Informe sua senha de acesso.");
        primeiroErro = primeiroErro || inputSenha;
      }
      if (primeiroErro) {
        e.preventDefault();
        primeiroErro.focus();
        return;
      }
      const btn = document.getElementById("btn-login");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Entrando...";
      }
    });
  }

  // ── Tela de Solicitação de Recuperação de Senha ────────────────────────────
  const formSolicitar = document.getElementById("form-solicitar");
  if (formSolicitar) {
    const inpId = document.getElementById("identificador");
    if (inpId) {
      inpId.addEventListener("input", () => limparErroAuth(inpId));
    }
    formSolicitar.addEventListener("submit", (e) => {
      if (inpId && !inpId.value.trim()) {
        e.preventDefault();
        mostrarErroAuth(inpId, "Informe seu e-mail cadastrado ou nome de usuário.");
        inpId.focus();
        return;
      }
      const btn = document.getElementById("btn-submit-reset");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Processando...";
      }
    });
  }

  // ── Tela de Redefinição de Senha ───────────────────────────────────────────
  const formRedefinir = document.getElementById("form-redefinir");
  if (formRedefinir) {
    const inpNova = document.getElementById("nova_senha");
    const inpConf = document.getElementById("confirmar_senha");
    if (inpNova && inpConf) {
      inpNova.addEventListener("input", () => {
        limparErroAuth(inpNova);
        if (inpConf.value && inpNova.value === inpConf.value) limparErroAuth(inpConf);
      });
      inpConf.addEventListener("input", () => {
        if (inpConf.value && inpNova.value !== inpConf.value) {
          mostrarErroAuth(inpConf, "As senhas não conferem. Digite exatamente a mesma senha.");
        } else {
          limparErroAuth(inpConf);
        }
      });

      formRedefinir.addEventListener("submit", (e) => {
        let primeiroErro = null;
        if (inpNova.value.length < 8) {
          mostrarErroAuth(inpNova, "A nova senha precisa ter no mínimo 8 caracteres.");
          primeiroErro = primeiroErro || inpNova;
        }
        if (!inpConf.value) {
          mostrarErroAuth(inpConf, "Confirme a nova senha digitando-a novamente.");
          primeiroErro = primeiroErro || inpConf;
        } else if (inpNova.value !== inpConf.value) {
          mostrarErroAuth(inpConf, "As senhas não conferem. Digite exatamente a mesma senha.");
          primeiroErro = primeiroErro || inpConf;
        }
        if (primeiroErro) {
          e.preventDefault();
          primeiroErro.focus();
          return;
        }
        const btn = document.getElementById("btn-submit-reset");
        if (btn) {
          btn.disabled = true;
          btn.textContent = "Processando...";
        }
      });
    }
  }
})();
