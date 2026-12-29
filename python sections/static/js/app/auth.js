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

  function validarRecaptchaFormulario(form) {
    const widget = form.querySelector(".g-recaptcha");
    if (!widget) return true;
    const errEl = document.getElementById("recaptcha-erro");
    if (typeof window.grecaptcha !== "undefined" && typeof window.grecaptcha.getResponse === "function") {
      const resp = (window.grecaptcha.getResponse() || "").trim();
      if (!resp) {
        if (errEl) {
          errEl.textContent = "Confirme que você não é um robô marcando o reCAPTCHA.";
          errEl.hidden = false;
        }
        return false;
      }
    }
    if (errEl) {
      errEl.textContent = "";
      errEl.hidden = true;
    }
    return true;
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
        const proximoVisivel = !visivel;
        inputSenha.type = proximoVisivel ? "text" : "password";
        icoFechado.style.display = proximoVisivel ? "none" : "";
        icoAberto.style.display = proximoVisivel ? "" : "none";
        btnToggle.setAttribute("aria-pressed", String(proximoVisivel));
        btnToggle.setAttribute("aria-label", proximoVisivel ? "Ocultar senha" : "Mostrar senha");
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
        mostrarErroAuth(inputUser, "Informe seu e-mail para entrar.");
        primeiroErro = primeiroErro || inputUser;
      }
      if (inputSenha && !inputSenha.value) {
        mostrarErroAuth(inputSenha, "Informe sua senha de acesso.");
        primeiroErro = primeiroErro || inputSenha;
      }
      const recOk = validarRecaptchaFormulario(formLogin);
      if (primeiroErro || !recOk) {
        e.preventDefault();
        if (primeiroErro) primeiroErro.focus();
        return;
      }
      const btn = document.getElementById("btn-login");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Entrando...";
      }
    });
  }

  // ── Tela de Solicitação de Recuperação de Senha (OTP) ─────────────────────
  const formSolicitar = document.getElementById("form-solicitar");
  if (formSolicitar) {
    const inpId = document.getElementById("identificador");
    if (inpId) {
      inpId.addEventListener("input", () => limparErroAuth(inpId));
    }
    formSolicitar.addEventListener("submit", (e) => {
      let ok = true;
      if (inpId && !inpId.value.trim()) {
        mostrarErroAuth(inpId, "Informe seu e-mail cadastrado ou nome de usuário.");
        inpId.focus();
        ok = false;
      }
      if (!validarRecaptchaFormulario(formSolicitar)) {
        ok = false;
      }
      if (!ok) {
        e.preventDefault();
        return;
      }
      const btn = document.getElementById("btn-submit-reset");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Enviando código...";
      }
    });
  }

  // ── Tela de Verificação de Código OTP (6 dígitos) ─────────────────────────
  const formOtp = document.getElementById("form-verificar-otp");
  if (formOtp) {
    const inputsOtp = Array.from(formOtp.querySelectorAll(".otp-digit"));
    const hiddenOtp = document.getElementById("codigo_otp");
    const erroOtp = document.getElementById("otp-erro-inline");

    const sincronizarOtp = () => {
      const codigo = inputsOtp.map((i) => (i.value || "").replace(/\D/g, "").slice(0, 1)).join("");
      if (hiddenOtp) hiddenOtp.value = codigo;
      return codigo;
    };

    const limparErroOtp = () => {
      inputsOtp.forEach((i) => i.classList.remove("campo-invalido"));
      if (erroOtp) {
        erroOtp.textContent = "";
        erroOtp.hidden = true;
      }
    };

    const distribuirDigitos = (texto, idxInicial) => {
      const digitos = String(texto || "").replace(/\D/g, "").slice(0, inputsOtp.length);
      if (!digitos) return;
      for (let i = 0; i < digitos.length && idxInicial + i < inputsOtp.length; i += 1) {
        inputsOtp[idxInicial + i].value = digitos[i];
      }
      const proximo = Math.min(idxInicial + digitos.length, inputsOtp.length - 1);
      inputsOtp[proximo].focus();
      inputsOtp[proximo].select();
      sincronizarOtp();
      limparErroOtp();
    };

    inputsOtp.forEach((input, idx) => {
      input.addEventListener("input", () => {
        const limpo = (input.value || "").replace(/\D/g, "");
        if (limpo.length > 1) {
          distribuirDigitos(limpo, idx);
          return;
        }
        input.value = limpo;
        sincronizarOtp();
        limparErroOtp();
        if (limpo && idx < inputsOtp.length - 1) {
          inputsOtp[idx + 1].focus();
        }
      });

      input.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !input.value && idx > 0) {
          inputsOtp[idx - 1].value = "";
          inputsOtp[idx - 1].focus();
          sincronizarOtp();
          e.preventDefault();
        } else if (e.key === "ArrowLeft" && idx > 0) {
          inputsOtp[idx - 1].focus();
          e.preventDefault();
        } else if (e.key === "ArrowRight" && idx < inputsOtp.length - 1) {
          inputsOtp[idx + 1].focus();
          e.preventDefault();
        }
      });

      input.addEventListener("paste", (e) => {
        const texto = (e.clipboardData || window.clipboardData)?.getData("text") || "";
        const digitos = texto.replace(/\D/g, "");
        if (digitos) {
          e.preventDefault();
          distribuirDigitos(digitos, digitos.length >= inputsOtp.length ? 0 : idx);
        }
      });
    });

    formOtp.addEventListener("submit", (e) => {
      const codigo = sincronizarOtp();
      if (!/^\d{6}$/.test(codigo)) {
        e.preventDefault();
        inputsOtp.forEach((i) => i.classList.add("campo-invalido"));
        if (erroOtp) {
          erroOtp.textContent = "Digite todos os 6 dígitos numéricos enviados para seu e-mail.";
          erroOtp.hidden = false;
        }
        const primeiroVazio = inputsOtp.find((i) => !i.value) || inputsOtp[0];
        if (primeiroVazio) primeiroVazio.focus();
        return;
      }
      const btn = document.getElementById("btn-submit-otp");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Verificando...";
      }
    });

    // Cronômetro regressivo de reenvio
    const btnReenviar = document.getElementById("btn-reenviar-otp");
    if (btnReenviar) {
      let restante = parseInt(btnReenviar.dataset.cooldownRestante || "0", 10) || 0;
      const atualizarBotaoReenvio = () => {
        if (restante > 0) {
          btnReenviar.disabled = true;
          btnReenviar.textContent = `Reenviar em ${restante}s`;
        } else {
          btnReenviar.disabled = false;
          btnReenviar.textContent = "Reenviar código";
        }
      };
      atualizarBotaoReenvio();
      if (restante > 0) {
        const timer = window.setInterval(() => {
          restante -= 1;
          atualizarBotaoReenvio();
          if (restante <= 0) window.clearInterval(timer);
        }, 1000);
      }
    }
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
        if (inpNova.value.length < 10) {
          mostrarErroAuth(inpNova, "A nova senha precisa ter no mínimo 10 caracteres (com número e caractere especial).");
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
