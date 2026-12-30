// ── Controle do Menu Lateral (Sidebar Desktop + Drawer Mobile) ──────────
(() => {
  const appShell = document.getElementById("app-shell");
  const sidebar = document.getElementById("app-sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const btnToggle = document.getElementById("btn-toggle-sidebar");
  const btnFecharMobile = document.getElementById("btn-fechar-sidebar-mobile");
  const btnNavPainel = document.getElementById("btn-nav-painel");

  if (!appShell || !sidebar || !btnToggle) return;

  const STORAGE_KEY = "budget_control_sidebar_recolhida";
  const mobileMedia = window.matchMedia("(max-width: 960px)");

  function ehMobile() {
    return mobileMedia.matches;
  }

  function atualizarEstadoAcessibilidade() {
    if (ehMobile()) {
      const aberta = sidebar.classList.contains("aberta");
      btnToggle.setAttribute("aria-expanded", String(aberta));
      if (aberta) {
        sidebar.setAttribute("role", "dialog");
        sidebar.setAttribute("aria-modal", "true");
      } else {
        sidebar.removeAttribute("role");
        sidebar.removeAttribute("aria-modal");
      }
    } else {
      const recolhida = appShell.classList.contains("sidebar-recolhida");
      btnToggle.setAttribute("aria-expanded", String(!recolhida));
      sidebar.removeAttribute("role");
      sidebar.removeAttribute("aria-modal");
    }
  }

  function fecharDrawerMobile(restaurarFoco = false) {
    if (!sidebar.classList.contains("aberta")) return;
    sidebar.classList.remove("aberta");
    if (backdrop) backdrop.classList.remove("visivel");
    atualizarEstadoAcessibilidade();
    if (restaurarFoco) btnToggle.focus();
  }

  function abrirDrawerMobile() {
    sidebar.classList.add("aberta");
    if (backdrop) backdrop.classList.add("visivel");
    atualizarEstadoAcessibilidade();
    if (btnFecharMobile) btnFecharMobile.focus({ preventScroll: true });
  }

  // Restaura estado recolhido salvo no desktop
  try {
    if (!ehMobile() && localStorage.getItem(STORAGE_KEY) === "1") {
      appShell.classList.add("sidebar-recolhida");
    }
  } catch {
    // Ignora indisponibilidade de localStorage em contextos restritos
  }
  atualizarEstadoAcessibilidade();

  btnToggle.addEventListener("click", () => {
    if (ehMobile()) {
      if (sidebar.classList.contains("aberta")) {
        fecharDrawerMobile(false);
      } else {
        abrirDrawerMobile();
      }
      return;
    }

    const recolhida = appShell.classList.toggle("sidebar-recolhida");
    try {
      localStorage.setItem(STORAGE_KEY, recolhida ? "1" : "0");
    } catch {
      // Ignora erro de persistência
    }
    atualizarEstadoAcessibilidade();
  });

  btnFecharMobile?.addEventListener("click", () => fecharDrawerMobile(true));
  backdrop?.addEventListener("click", () => fecharDrawerMobile(true));

  // Fecha o drawer mobile ao clicar em qualquer ação do menu
  sidebar.querySelectorAll(".sidebar-item, .sidebar-subitem").forEach((item) => {
    item.addEventListener("click", () => {
      if (ehMobile()) fecharDrawerMobile(false);
    });
  });

  // Botão Painel retorna ao topo do dashboard
  btnNavPainel?.addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  // Fecha drawer mobile com Escape
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && ehMobile() && sidebar.classList.contains("aberta")) {
      fecharDrawerMobile(true);
    }
  });

  // Sincroniza estados ao redimensionar entre desktop e mobile
  mobileMedia.addEventListener("change", () => {
    if (!ehMobile()) {
      sidebar.classList.remove("aberta");
      if (backdrop) backdrop.classList.remove("visivel");
    }
    atualizarEstadoAcessibilidade();
  });
})();

// ── Iniciar App ────────────────────────────────────────────────────────
aplicarPermissoesInterface();
inicializar();
