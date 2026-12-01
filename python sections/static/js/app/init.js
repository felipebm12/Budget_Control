// ── Controle do Menu Suspenso do Sistema ────────────────────────────────
const btnToggleMenu = document.getElementById("btn-toggle-menu-sistema");
const painelMenu = document.getElementById("painel-menu-sistema");

if (btnToggleMenu && painelMenu) {
  btnToggleMenu.addEventListener("click", (e) => {
    e.stopPropagation();
    const aberto = painelMenu.classList.toggle("aberto");
    btnToggleMenu.classList.toggle("ativo", aberto);
  });

  // Fechar ao clicar fora
  document.addEventListener("click", (e) => {
    if (!painelMenu.contains(e.target) && !btnToggleMenu.contains(e.target)) {
      painelMenu.classList.remove("aberto");
      btnToggleMenu.classList.remove("ativo");
    }
  });

  // Fechar ao clicar em qualquer item do menu
  painelMenu.querySelectorAll(".dropdown-item").forEach((item) => {
    item.addEventListener("click", () => {
      painelMenu.classList.remove("aberto");
      btnToggleMenu.classList.remove("ativo");
    });
  });

  // Fechar com ESC
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      painelMenu.classList.remove("aberto");
      btnToggleMenu.classList.remove("ativo");
    }
  });
}

// ── Iniciar App ────────────────────────────────────────────────────────
aplicarPermissoesInterface();
inicializar();
