// Ingress runs in an iframe. Keep the Companion app's existing frontend alive.
(() => {
  const button = document.getElementById("open-panel");
  const instructions = document.getElementById("instructions");
  const detected = document.getElementById("detected");
  const action = document.getElementById("console-action");
  const ip = detected?.dataset.ip;
  const fallback = instructions.textContent;
  const panel = "ps5-connect-dashboard";
  const host = window.top;
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  let busy = false;

  function hass() {
    return host.document.querySelector("home-assistant")?.hass;
  }

  function navigate(path, automatic = false) {
    if (!window.frameElement?.isConnected) return;
    const method = automatic ? "replaceState" : "pushState";
    host.history[method]({from: host.location.pathname}, "", "/" + path);
    host.dispatchEvent(new host.CustomEvent("location-changed", {detail: {}}));
  }

  function manual(ha) {
    if (!ha?.user?.is_admin || !ha.panels?.config) return;
    button.textContent = "Abrir Dispositivos y servicios";
    button.onclick = () => navigate("config/integrations");
    button.hidden = false;
  }

  function panelFor(panels, id) {
    return Object.keys(panels).find(path =>
      (path === panel || path.startsWith(panel + "-")) && panels[path].config?.entry === id);
  }

  async function configuredEntry(ha) {
    const entries = await ha.callWS({type: "config_entries/get", domain: "ps5_connect"});
    for (const entry of entries) {
      if (entry.domain !== "ps5_connect") continue;
      if (entry.state !== "loaded") {
        if (entry.title === "PS5 Connect · " + ip) return entry;
        continue;
      }
      const result = await ha.callService("ps5_connect", "setup_status",
        {entry_id: entry.entry_id}, undefined, true, true);
      const consoleAddress = (result?.response ?? result)?.console;
      if (!consoleAddress) throw new Error("Missing console address");
      if (consoleAddress.split(":")[0] === ip) return entry;
    }
  }

  async function openConsole(automatic) {
    if (busy) return;
    busy = true;
    button.hidden = true;
    detected.setAttribute("aria-busy", "true");
    try {
      const ha = hass();
      if (!ha?.connected || !ha.panels) throw new Error("Frontend unavailable");
      if (!ha.user?.is_admin) {
        if (ha.panels[panel]) {
          instructions.textContent = "Abre el panel de PS5 Connect.";
          if (!automatic) navigate(panel);
        } else instructions.textContent = "Un administrador debe dar de alta la consola.";
        return;
      }
      instructions.textContent = "Comprobando si esta PS5 ya está configurada…";
      const entry = await configuredEntry(ha);
      if (entry) {
        const path = panelFor(hass().panels, entry.entry_id);
        if (!path) {
          instructions.textContent = "Esta PS5 ya está registrada. Comprueba que la integración y su panel estén habilitados.";
          manual(ha);
          return;
        }
        instructions.textContent = "Esta PS5 ya está configurada.";
        action.textContent = "Abrir panel →";
        if (!automatic) navigate(path);
        return;
      }
      if (!window.frameElement?.isConnected) return;
      instructions.textContent = "Abriendo el asistente de PS5 Connect…";
      const endpoint = "config/config_entries/flow";
      const form = await ha.callApi("POST", endpoint, {handler: "ps5_connect"});
      if (form.type !== "form" || form.step_id !== "user" || !form.flow_id ||
          !form.data_schema?.some(field => field.name === "console")) {
        throw new Error("Unexpected console form");
      }
      if (!window.frameElement?.isConnected) return;
      const result = await ha.callApi("POST", endpoint + "/" + form.flow_id, {console: ip});
      if (result.type === "abort" && result.reason === "already_configured") {
        instructions.textContent = "Esta PS5 ya está registrada. Comprueba su panel en Home Assistant.";
        manual(ha);
        return;
      }
      const id = result.result?.entry_id;
      if (result.type !== "create_entry" || !id) throw new Error("Setup unavailable");
      // Panel registration can finish after the config flow and after the first HA render.
      for (let attempt = 0; attempt < 40 && window.frameElement?.isConnected; attempt++) {
        const path = panelFor(hass().panels, id);
        if (path) return navigate(path, automatic);
        await delay(300);
      }
      throw new Error("Panel unavailable");
    } catch {
      instructions.textContent = "No se pudo abrir el asistente. Toca la consola para reintentar.";
      action.textContent = "Reintentar →";
      try { manual(hass()); } catch { instructions.textContent = fallback; }
    } finally {
      busy = false;
      detected.removeAttribute("aria-busy");
    }
  }

  async function init() {
    if (detected) detected.onclick = () => openConsole(false);
    try {
      for (let attempt = 0; attempt < 20; attempt++) {
        const ha = hass();
        if (ha?.connected && ha.panels && ha.user) {
          if (ip) return openConsole(true);
          if (ha.panels[panel]) {
            instructions.textContent = "Abre el panel para configurar tu consola o ver la biblioteca.";
            button.textContent = "Abrir panel PS5 Connect";
            button.onclick = () => navigate(panel);
            button.hidden = false;
          } else manual(ha);
          return;
        }
        await delay(250);
      }
    } catch {
      instructions.textContent = fallback;
    }
  }
  void init();
})();
