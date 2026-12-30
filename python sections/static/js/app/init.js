// ── Controle do Menu Lateral (Sidebar Desktop + Drawer Mobile) ──────────
(() => {
  const appShell = document.getElementById("app-shell");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const btnToggle = document.getElementById("btn-toggle-sidebar");
  const btnFecharMobile = document.getElementById("btn-fechar-sidebar-mobile");

  if (!sidebar || !btnToggle) return;

  const mobileMedia = window.matchMedia("(max-width: 960px)");

  function ehMobile() { return mobileMedia.matches; }

  function fecharDrawer(restaurarFoco = false) {
    sidebar.classList.remove("aberta");
    if (backdrop) backdrop.classList.remove("visivel");
    btnToggle.setAttribute("aria-expanded", "false");
    document.body.style.overflow = "";
    if (restaurarFoco) btnToggle.focus();
  }

  function abrirDrawer() {
    sidebar.classList.add("aberta");
    if (backdrop) backdrop.classList.add("visivel");
    btnToggle.setAttribute("aria-expanded", "true");
    document.body.style.overflow = "hidden";
    if (btnFecharMobile) btnFecharMobile.focus({ preventScroll: true });
  }

  btnToggle.addEventListener("click", () => {
    if (ehMobile()) {
      sidebar.classList.contains("aberta") ? fecharDrawer(false) : abrirDrawer();
      return;
    }
    // Desktop: recolher/expandir via app-shell
    if (appShell) {
      const recolhida = appShell.classList.toggle("sidebar-recolhida");
      try { localStorage.setItem("budget_control_sidebar_recolhida", recolhida ? "1" : "0"); } catch {}
    }
  });

  btnFecharMobile?.addEventListener("click", () => fecharDrawer(true));
  if (backdrop) backdrop.addEventListener("click", () => fecharDrawer(true));

  sidebar.querySelectorAll(".sidebar-item, .sidebar-subitem").forEach((item) => {
    item.addEventListener("click", () => { if (ehMobile()) fecharDrawer(false); });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && sidebar.classList.contains("aberta")) fecharDrawer(true);
  });

  mobileMedia.addEventListener("change", () => {
    if (!ehMobile()) { sidebar.classList.remove("aberta"); if (backdrop) backdrop.classList.remove("visivel"); }
  });

  // Restaura estado recolhido no desktop
  try {
    if (!ehMobile() && appShell && localStorage.getItem("budget_control_sidebar_recolhida") === "1") {
      appShell.classList.add("sidebar-recolhida");
    }
  } catch {}
})();

// ── Iniciar App ────────────────────────────────────────────────────────
aplicarPermissoesInterface();
inicializar();
