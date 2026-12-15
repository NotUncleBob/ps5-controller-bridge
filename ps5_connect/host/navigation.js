// Ingress runs in an iframe. Keep the Companion app's existing frontend alive.
(() => {
  const button = document.getElementById("open-panel");
  const instructions = document.getElementById("instructions");
  const fallback = instructions.textContent;
  const panel = "ps5-connect-dashboard";

  function destination() {
    button.hidden = true;
    instructions.textContent = fallback;
    try {
      const hass = window.top.document.querySelector("home-assistant")?.hass;
      if (!hass?.connected || !hass.panels) return;
      if (hass.panels[panel]) {
        instructions.textContent = "Abre el panel para configurar tu consola o ver la biblioteca.";
        button.textContent = "Abrir panel PS5 Connect";
        button.hidden = false;
        return "/" + panel;
      }
      if (hass.user?.is_admin && hass.panels.config) {
        instructions.textContent = "El panel aún no está disponible. En Dispositivos y servicios, "
          + "añade la integración PS5 Connect con la IP de tu consola. Si ya la añadiste, "
          + "comprueba que esté cargada y que su panel esté habilitado.";
        button.textContent = "Abrir Dispositivos y servicios";
        button.hidden = false;
        return "/config/integrations";
      }
    } catch {
      // A sandboxed frame can still show the manual directions.
    }
  }

  destination();
  button.addEventListener("click", () => {
    const path = destination();
    if (!path) return;
    try {
      const host = window.top;
      const { pathname, search, hash } = host.location;
      host.history.pushState({ from: pathname + search + hash }, "", path);
      host.dispatchEvent(new host.CustomEvent("location-changed", { detail: {} }));
    } catch {
      button.hidden = true;
      instructions.textContent = fallback;
    }
  });
})();
