// ── Controle do Menu Lateral (Sidebar Desktop + Drawer Mobile) ──────────
(() => {
  const sidebar = document.getElementById("sidebar");
  const overlay = document.getElementById("sidebar-overlay");
  const btnToggle = document.getElementById("btn-toggle-sidebar");

  if (!sidebar || !btnToggle) return;

  const mobileMedia = window.matchMedia("(max-width: 960px)");

  function ehMobile() {
    return mobileMedia.matches;
  }

  function fecharDrawer() {
    sidebar.classList.remove("sidebar--aberta");
    if (overlay) overlay.classList.remove("sidebar-overlay--visivel");
    btnToggle.setAttribute("aria-expanded", "false");
    document.body.style.overflow = "";
  }

  function abrirDrawer() {
    sidebar.classList.add("sidebar--aberta");
    if (overlay) overlay.classList.add("sidebar-overlay--visivel");
    btnToggle.setAttribute("aria-expanded", "true");
    document.body.style.overflow = "hidden";
  }

  btnToggle.addEventListener("click", () => {
    if (sidebar.classList.contains("sidebar--aberta")) {
      fecharDrawer();
    } else {
      abrirDrawer();
    }
  });

  if (overlay) overlay.addEventListener("click", fecharDrawer);

  // Fecha drawer ao clicar em item do menu (mobile)
  sidebar.querySelectorAll(".nav-item, .sidebar-item, .sidebar-subitem").forEach((item) => {
    item.addEventListener("click", () => {
      if (ehMobile()) fecharDrawer();
    });
  });

  // Fecha com Escape
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && sidebar.classList.contains("sidebar--aberta")) {
      fecharDrawer();
    }
  });

  // Fecha drawer ao passar para desktop
  mobileMedia.addEventListener("change", () => {
    if (!ehMobile()) fecharDrawer();
  });
})();

// ── Iniciar App ────────────────────────────────────────────────────────
aplicarPermissoesInterface();
inicializar();
