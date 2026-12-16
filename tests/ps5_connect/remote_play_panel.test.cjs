const test = require("node:test");
const assert = require("node:assert/strict");

const elements = new Map();
global.HTMLElement = class {};
global.customElements = {
  get(name) { return elements.get(name); },
  define(name, component) {
    assert(!elements.has(name));
    assert(![...elements.values()].includes(component));
    elements.set(name, component);
  }
};
require("../../custom_components/ps5_connect/ps5-connect-panel.js");
const Panel = elements.get("ps5-connect-panel");

test("an open HA frontend loads the new wizard alongside previous registrations", async () => {
  const {version} = require("../../custom_components/ps5_connect/manifest.json");
  const path = "../../custom_components/ps5_connect/ps5-connect-panel.js";
  await import(path + "?v=0.3.15");
  const previous = elements.get("ps5-connect-panel-v0-3-15");
  await import(path + "?v=" + version);
  const current = elements.get("ps5-connect-panel-v" + version.replaceAll(".", "-"));
  assert.equal(elements.get("ps5-connect-panel"), Panel);
  assert(previous && current && current !== previous);
  assert.equal(typeof current.prototype.continueRemotePlay, "function");
});

function wizard(route = true) {
  const fields = new Map();
  const user = {uid: 7, activated: true, slot: 1, account_id_b64: "AQIDBAUGBwg="};
  const panel = Object.assign(Object.create(Panel.prototype), {
    cfg: {entry: "test"}, ha: {user: {is_admin: true}},
    equipmentStored: {has_jailbreak: route}, setupUsers: [user],
    setupChoice: {uid: 7}, setupStored: {uid: 7}, remotePlayAvailable: true,
    setupStep: "rp", renderSetupDiagnostics() {}, renderSetupSteps() {},
    renderRemotePlayProfiles() {}, showSetupStep(step) { this.setupStep = step; },
    q(id) {
      if (!fields.has(id)) fields.set(id, {value: "", classList: {toggle() {}, add() {}, remove() {}}});
      return fields.get(id);
    }
  });
  panel.q("#rp-profile").value = "player";
  panel.q("#rp-existing").value = "user_7";
  panel.q("#rp-account").value = user.account_id_b64;
  panel.q("#rp-pin").value = "12345678";
  return panel;
}

test("the app picker prioritizes only installed exact matches and retains the chosen ID", async () => {
  const panel = wizard();
  panel.validateSetup = () => {};
  panel.renderSetup = () => panel.renderSelectedTitle();
  panel.cover = (id, name) => ({id, name});
  panel.titleDetails = title => title.title_name;
  const trigger = panel.q("#setup-title");
  trigger.replaceChildren = (...items) => { trigger.items = items; };
  panel.setupChoice.title_id = "PPSA99991";
  panel.setupLoaded = true;
  panel.catalogRequestId = 0;
  let titles = [
    {title_name: "YouTube Max’d", title_id: "PPSA99991"},
    {title_name: "Y2JB", title_id: "PPSA00002"},
    {title_name: "Apple", title_id: "PPSA00003"},
    {title_name: "YouTube", title_id: "PPSA01650"},
    {title_name: "WebKit AutoLoader", title_id: "PPSA00005"},
    {title_name: "WOKOB", title_id: "PPSA00006"},
    {title_name: "WebKit-AutoLoader", title_id: "PPSA00008"},
    {title_name: "WebKit AutoLoader", title_id: "PPSA00007", system: true},
    {title_name: "YouTube", title_id: "PSUP00001"}
  ];
  panel.ha.callService = async () => ({response: {titles, incomplete: false, registered_unavailable: false}});
  await panel.loadCatalog();
  assert.deepEqual(panel.setupTitles.map(t => t.title_name),
    ["WebKit AutoLoader", "WOKOB", "YouTube", "Y2JB", "Apple", "WebKit-AutoLoader", "YouTube Max’d"]);
  assert.equal(trigger.value, "PPSA99991");
  assert.equal(trigger.items[0].id, "PPSA99991");
  titles = titles.filter(t => ["Apple", "YouTube", "YouTube Max’d"].includes(t.title_name));
  await panel.loadCatalog(true);
  assert.deepEqual(panel.setupTitles.map(t => t.title_name), ["YouTube", "Apple", "YouTube Max’d"]);
  assert.equal(trigger.value, "PPSA99991");
  titles = titles.filter(t => t.title_name !== "YouTube");
  await panel.loadCatalog(true);
  assert.deepEqual(panel.setupTitles.map(t => t.title_name), ["Apple", "YouTube Max’d"]);
});

function dashboardWizard() {
  const p = wizard();
  const dashboard = {path: "dashboard-ps5-connect", title: "PS5 Connect",
    module: "/ps5-connect-static/ps5-connect-panel.js?v=0.3.21"};
  Object.assign(p.cfg, {player: "media_player.console", library: "sensor.games",
    setup: "sensor.setup", art: "/ps5-connect-art", start_button: null, dashboard});
  p.setupStep = "switch";
  p.setupActive = true;
  p.controllerComplete = () => true;
  p.ha.states = {};
  p.validateSetup = () => {};
  p.suggestedSetupStep = () => "summary";
  p.ha.callService = async () => ({response: {switch_entity_id: "", dashboard_ready: true}});
  const state = {dashboards: [{url_path: "dashboard-ps5upload"}], resources: [], writes: []};
  p.ha.callWS = async msg => {
    if (msg.type === "lovelace/dashboards/list") return state.dashboards;
    if (msg.type === "lovelace/resources") return state.resources;
    if (msg.type === "lovelace/config") {
      if (!state.config) throw {code: "config_not_found"};
      return state.config;
    }
    state.writes.push(msg);
    if (msg.type === "lovelace/resources/create") state.resources.push({url: msg.url, id: "module"});
    if (msg.type === "lovelace/dashboards/create") {
      const item = {...msg, id: "board"};
      state.dashboards.push(item);
      return item;
    }
    if (msg.type === "lovelace/config/save") {
      if (state.failSave) throw new Error("interrupted");
      state.config = msg.config;
    }
  };
  return {p, state, dashboard};
}

test("only a successful final save creates one Lovelace library for this console", async () => {
  const {p, state, dashboard} = dashboardWizard();
  await p.createDashboard();
  p.showSetupStep("summary");
  assert.deepEqual(state.writes, []);
  p.setupStep = "switch";
  await p.saveSwitch();
  assert.deepEqual(state.writes.map(m => m.type), [
    "lovelace/resources/create", "lovelace/dashboards/create", "lovelace/config/save"]);
  assert.equal(state.resources[0].url, dashboard.module);
  assert.equal(state.dashboards[1].show_in_sidebar, true);
  assert.equal(state.dashboards[1].title, "PS5 Connect");
  assert.equal(state.writes[2].url_path, dashboard.path);
  const [view] = state.config.views;
  assert.equal(view.type, "panel");
  assert.equal(view.path, "biblioteca");
  const {dashboard: ignored, ...card} = p.cfg;
  assert.deepEqual(view.cards, [{type: "custom:ps5-connect-panel", ...card}]);
  assert.equal(p.q("#dashboard-link").href, "/dashboard-ps5-connect");
  await p.saveSwitch();
  assert.equal(state.writes.length, 3);
});

test("incomplete setup and an occupied dashboard path never write Lovelace data", async () => {
  const {p, state, dashboard} = dashboardWizard();
  p.ha.callService = async () => ({response: {switch_entity_id: "", dashboard_ready: false}});
  await p.saveSwitch();
  assert.deepEqual(state.writes, []);
  state.dashboards.push({url_path: dashboard.path, id: "other"});
  state.config = {views: [{cards: [{type: "custom:ps5-connect-panel", entry: "other"}]}]};
  await p.createDashboard();
  assert.match(p.q("#dashboard-status").textContent, /conservó/);
  assert.deepEqual(state.writes, []);
});

test("a failed library save can be retried without duplicating the dashboard or switch save", async () => {
  const {p, state} = dashboardWizard();
  state.failSave = true;
  await p.saveSwitch();
  assert.equal(p.setupStep, "summary");
  assert.equal(p.q("#retry-dashboard").hidden, false);
  assert.equal(p.q("#save-switch-status").textContent, "Enchufe guardado.");
  state.failSave = false;
  await p.createDashboard();
  assert.equal(state.writes.length, 4);
  assert.equal(state.writes[3].type, "lovelace/config/save");
  assert.equal(p.q("#dashboard-link").hidden, false);
});

function completedSetup() {
  const fixture = dashboardWizard();
  const {p} = fixture;
  p.setupActive = true;
  p.isConnected = true;
  p.online = true;
  p.ha.states = {[p.cfg.library]: {attributes: {console_power: true}}};
  p.bluetoothStartAvailable = true;
  const dialog = p.q("#setup-complete");
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  return {...fixture, dialog};
}

test("finish shows a single confirmation and waits for shutdown before opening the dashboard", async () => {
  const {p, dialog} = completedSetup();
  await p.saveSwitch();
  assert(dialog.open);
  assert.match(p.q("#complete-title").textContent, /todo listo/);
  assert.equal(p.q("#complete-shutdown").hidden, false);
  assert.equal(p.q("#complete-shutdown").disabled, false);
  const requests = [];
  let resolve;
  p.ha.callService = (...args) => {
    requests.push(args);
    return new Promise(ok => { resolve = ok; });
  };
  let navigated = false;
  p.openFinishedPanel = () => { dialog.close(); navigated = true; };
  const shutdown = p.shutdownAfterSetup();
  assert(p.q("#complete-shutdown").disabled);
  await p.shutdownAfterSetup();
  assert.deepEqual(requests, [["ps5_connect", "power", {action: "shutdown", entry_id: "test"}]]);
  assert(dialog.open && !navigated);
  resolve();
  await shutdown;
  assert(!dialog.open && navigated);
});

test("failed shutdown leaves the confirmation open, and offline panels cannot send the command", async () => {
  const {p, dialog} = completedSetup();
  await p.saveSwitch();
  let attempts = 0;
  p.ha.callService = async () => { attempts++; throw new Error("offline"); };
  await p.shutdownAfterSetup();
  assert(dialog.open);
  assert.match(p.q("#complete-error").textContent, /No se pudo confirmar/);
  assert.equal(p.q("#complete-shutdown").disabled, false);
  p.online = false;
  p.renderCompletion();
  assert.equal(p.q("#complete-shutdown").hidden, true);
  await p.shutdownAfterSetup();
  assert.equal(attempts, 1);
});

test("a USB-only controller is identified even on the daily panel and never advertised as ready to start", async () => {
  const {p} = completedSetup();
  p.updateStartStatus({controller_type: "dualshock4", usb_controller: "usb",
    controller_profiles: [{name: "usb", type: "dualshock4", has_record: false}],
    bluetooth_available: true, bluetooth_start_available: false});
  assert.match(p.startUnavailableReason(), /DualShock 4.*USB.*registro Bluetooth/);
  await p.saveSwitch();
  assert.doesNotMatch(p.q("#complete-title").textContent, /todo listo/);
  assert.match(p.q("#complete-note").textContent, /manualmente/);
  assert.equal(p.q("#complete-shutdown").hidden, false);
});

function standalonePowerPanel(withDashboard = false) {
  const {p} = completedSetup();
  if (!withDashboard) delete p.cfg.dashboard;
  p.online = p.setupActive = false;
  p.bluetoothStartAvailable = false;
  p.ha.language = "es";
  p.ha.states = {};
  const state = {host_connection: "ready", console_state: "unknown", bluetooth_start_available: true};
  const calls = [];
  p.ha.callService = async (domain, service, data) => {
    calls.push([domain, service, data]);
    if (service === "setup_status") return {response: {...state}};
    if (service === "start_bluetooth") return {response: {on: true, source: "bluetooth_wake"}};
    if (service === "wake_from_rest") return {response: {on: true}};
    throw new Error("Unexpected service");
  };
  p.button = (label, click) => ({label, click});
  p.node = (tag, text) => ({tag, text});
  const power = p.q("#power");
  power.replaceChildren = () => { power.items = []; };
  power.append = item => power.items.push(item);
  return {p, state, calls, power};
}

test("Encender only needs PS5 Connect with a verified controller and sends one request", async () => {
  const {p, calls, power} = standalonePowerPanel();
  await p.loadPanelPowerStatus(true);
  assert.equal(power.items[0].label, "Encender");
  assert.equal(power.items[0].disabled, false);
  const started = power.items[0].click();
  assert.equal(power.items[0].disabled, true);
  assert.equal(await p.startConsole(), false);
  assert.equal(await started, true);
  assert.equal(p.consoleState, "on");
  assert.equal(power.items[0].disabled, true);
  assert.deepEqual(calls.filter(row => row[1] !== "setup_status"),
    [["ps5_connect", "start_bluetooth", {entry_id: "test", language: "spa"}]]);
  // A later shutdown can happen outside Home Assistant.
  await p.loadPanelPowerStatus(true);
  assert.equal(power.items[0].disabled, false);
});

test("Encender becomes available in either panel when setup_status confirms Bluetooth and PS5 is off", async () => {
  for (const withDashboard of [false, true]) {
    const {p, calls, power} = standalonePowerPanel(withDashboard);
    await p.loadPanelPowerStatus(true);
    assert.equal(power.items[0].label, "Encender");
    assert.equal(power.items[0].disabled, false);
    assert.equal(p.consoleState, "unknown");
    assert.deepEqual(calls.map(row => row[1]), ["setup_status"]);
  }
});

test("failed startup rechecks power without sending a second wake or passing the full test", async () => {
  for (const observed of ["on", "unknown"]) {
    const {p, state, calls} = standalonePowerPanel();
    const service = p.ha.callService;
    p.ha.callService = async (...args) => {
      const result = await service(...args);
      if (args[1] === "start_bluetooth") {
        state.console_state = observed;
        throw new Error("Startup incomplete");
      }
      return result;
    };
    assert.equal(await p.startConsole(), observed === "on" ? "on_after_error" : false);
    assert.equal(p.powerTestVerified, false);
    assert.equal(p.consoleState, observed);
    assert.deepEqual(calls.map(row => row[1]), ["setup_status", "start_bluetooth", "setup_status"]);
  }
});

test("lost connection clears stale availability before a power request", async () => {
  const {p, state, calls, power} = standalonePowerPanel();
  await p.loadPanelPowerStatus(true);
  state.host_connection = "different_console";
  assert.equal(await p.startConsole(), false);
  assert.equal(power.items[0].disabled, true);
  assert.deepEqual(calls.map(row => row[1]), ["setup_status", "setup_status"]);
});

test("a fresh USB-only setup can wake from rest without claiming cold start", async () => {
  const {p, state, calls, power} = standalonePowerPanel();
  Object.assign(state, {bluetooth_start_available: false, rest_wake_available: true,
    controller_type: "dualshock4", usb_controller: "usb",
    controller_profiles: [{name: "usb", type: "dualshock4", has_record: false}]});
  await p.loadPanelPowerStatus(true);
  assert.equal(power.items[0].disabled, true);
  state.console_state = "rest";
  await p.loadPanelPowerStatus(true);
  assert.equal(power.items[0].disabled, false);
  assert.equal(await power.items[0].click(), "rest_wake");
  assert.equal(p.powerTestVerified, false);
  assert.deepEqual(calls.filter(row => row[1] !== "setup_status"),
    [["ps5_connect", "wake_from_rest", {entry_id: "test"}]]);
});

test("the daily Lovelace view has no tabs, the standalone wizard retains its navigation", () => {
  for (const standalone of [true, false]) {
    const {p} = dashboardWizard();
    if (!standalone) delete p.cfg.dashboard;
    p.setupActive = false;
    p.showView = view => { p.view = view; };
    p.syncAccess(true, true);
    assert.equal(p.view, "panel");
    assert.equal(p.q("#main-tabs").hidden, !standalone);
  }
});

test("saving equipment exposes the missing service error for diagnosis", async () => {
  const p = wizard();
  p.validateEquipment = () => {};
  p.q("#equipment-jailbreak").value = "yes";
  p.q("#equipment-controller").value = "dualshock4";
  p.ha.callService = async () => {
    throw new Error("Action ps5_connect.save_equipment not found.");
  };

  await p.saveEquipment();

  assert.match(p.q("#equipment-notice").textContent,
    /Action ps5_connect\.save_equipment not found/);
});

test("refreshing setup exposes the missing status service error for diagnosis", async () => {
  const p = wizard();
  p.validateSetup = () => {};
  p.ha.callService = async () => {
    throw new Error("Action ps5_connect.setup_status not found.");
  };

  await p.loadSetup(true);

  assert.match(p.q("#setup-notice").textContent,
    /Action ps5_connect\.setup_status not found/);
});

test("the plug picker prioritizes connected console switches and preserves the selection", () => {
  const panel = wizard();
  const select = panel.q("#setup-switch");
  panel.validateSetup = () => {};
  panel.setupOption = (value, label, disabled = false) => ({value, label, disabled});
  select.replaceChildren = (...options) => { select.options = options; };
  select.append = option => select.options.push(option);
  const item = (id, name, state) => ({
    entity_id: "switch." + id, attributes: {friendly_name: name}, state
  });
  panel.externalSwitchIds = [
    "switch.display", "switch.ps5_slim", "switch.light", "switch.ps5_pro_plug",
    "switch.play_station", "switch.console", "switch.room", "switch.tv"
  ];
  panel.ha.states = {
    screen: item("display", "Display", "on"),
    offline: item("ps5_slim", "A PS5", "unavailable"),
    light: item("light", "Luz", "unknown"),
    plug: item("ps5_pro_plug", "PS5 Pro Plug", "off"),
    socket: item("play_station", "Toma", "on"),
    console: item("console", "Mi pLaYsTaTiOn", "off"),
    room: item("room", "Sala PLEY", "on"),
    integration: item("bedroom_ps5_connect_power", "PS5 Connect PS5 power", "off"),
    tv: item("tv", "Sala Play", "on"),
    ignored: {entity_id: "light.ps5", state: "on"}
  };
  panel.renderSetupSwitches();
  assert.deepEqual(select.options.map(o => o.value), [
    "", "switch.console", "switch.ps5_pro_plug", "switch.tv", "switch.room", "switch.play_station",
    "switch.display", "switch.ps5_slim", "switch.light"
  ]);
  assert.equal(select.value, "");
  assert.equal(panel.setupSwitchCount, 6);
  assert.deepEqual(select.options.filter(o => o.disabled).map(o => o.value),
    ["switch.ps5_slim", "switch.light"]);
  panel.setupChoice.switch_entity_id = "switch.display";
  panel.ha.states.offline.state = "off";
  panel.renderSetupSwitches();
  assert.equal(select.options[0].label, "Sin enchufe");
  assert.equal(select.options[1].value, "switch.ps5_slim");
  assert.equal(select.value, "switch.display");
});

for (const route of [true, false]) {
  const next = route ? "application" : "library";
  test("pairing advances to " + next + " without opening a session", async () => {
    const panel = wizard(route);
    const calls = [];
    panel.ha.callService = async (_, service) => {
      calls.push(service);
      return {response: {paired: true, profile: route ? "user_7" : "player"}};
    };
    assert.equal(await panel.pairRemotePlay(), true);
    assert.deepEqual(calls, ["pair_remote_play"]);
    assert.equal(panel.setupStep, next);
    assert.equal(panel.remotePlaySessionVerified, false);
    assert.equal(panel.q("#rp-pin").hidden, true);
  });
}

test("optional session failure leaves the paired profile usable", async () => {
  const panel = wizard();
  Object.assign(panel, {remotePlayReady: true, remotePlayProfile: "user_7", rpPasscode: "0123"});
  const requests = [];
  panel.ha.callService = async (_, service, data) => {
    requests.push({service, data});
    if (service === "setup_status") return {response: {remote_play_ready: true,
      remote_play_profile: "user_7", has_jailbreak: true, uid: 7}};
    throw new Error("Uso a distancia: sin respuesta");
  };
  const status = panel.q("#rp-status");
  assert.equal(await panel.verifyExistingRemotePlay("user_7", status), false);
  assert.equal(status.textContent, "Uso a distancia: sin respuesta");
  assert.equal(panel.setupStep, "rp");
  await panel.continueRemotePlay();
  assert.equal(panel.setupStep, "application");
  assert.deepEqual(requests.map(r => r.service), ["verify_remote_play", "setup_status"]);
  assert.equal(requests[0].service, "verify_remote_play");
  assert.equal(requests[0].data.passcode, "0123");
  assert.equal("pin" in requests[0].data, false);
});

test("a different saved profile cannot advance the wizard", async () => {
  const panel = wizard();
  Object.assign(panel, {remotePlayReady: true, remotePlayProfile: "user_8"});
  await panel.continueRemotePlay();
  assert.equal(panel.q("#continue-remote-play").disabled, true);
  assert.equal(panel.suggestedSetupStep(), "rp");
});

test("a changed pairing is detected before continuing", async () => {
  const panel = wizard();
  Object.assign(panel, {remotePlayReady: true, remotePlayProfile: "user_7"});
  panel.ha.callService = async () => ({response: {remote_play_ready: false}});
  await panel.continueRemotePlay();
  assert.match(panel.q("#rp-status").textContent, /Actualizar datos/);
  assert.equal(panel.setupStep, "rp");
  assert.equal(panel.q("#continue-remote-play").disabled, false);
});

test("a generated PIN for a different account is not used", async () => {
  const panel = wizard();
  panel.online = true;
  panel.ha.callService = async (_, service, data) => {
    assert.equal(service, "generate_pin");
    assert.equal(data.check_account, true);
    return {response: {pin: "12345678", account_matches: false}};
  };
  assert.equal(await panel.generateSetupPin(), false);
  assert.equal(panel.q("#rp-pin").value, "");
  assert.match(panel.q("#rp-status").textContent, /otra cuenta/);
});

test("USB step waits for the configured model and preserves saved Bluetooth verification", async () => {
  global.document = {createElement: () => ({}), hidden: false};
  const panel = wizard();
  panel.setupActive = true;
  panel.setupStep = "controller";
  panel.equipmentStored.controller_type = "dualshock4";
  panel.renderControllerProfiles = () => {};
  for (const id of ["#setup-controller", "#lab-controller"]) {
    Object.assign(panel.q(id), {append() {}, replaceChildren() {}});
  }
  const loads = [];
  let models = [];
  panel.ha.callService = async (_, service) => {
    loads.push(service);
    if (service === "prepare_controller_usb") return {response: {prepared: true, profile: {
      name: "ds4-usb", type: "dualshock4", has_record: true, format: "ps5ctl"}}};
    return {response: {available: true, models}};
  };
  panel.renderSetupController();
  await new Promise(setImmediate);
  assert.equal(panel.q("#controller-saved").hidden, true);
  assert.equal(panel.q("#controller-usb").hidden, false);
  assert.match(panel.q("#usb-instructions").textContent, /DualShock 4.*USB/);
  assert.match(panel.q("#usb-status").textContent, /Esperando/);
  models = ["dualsense"];
  await panel.checkControllerUSB();
  assert.match(panel.q("#usb-status").textContent, /otro modelo/);
  const previous = panel.q("#usb-status").textContent;
  let writes = 0;
  Object.defineProperty(panel.q("#usb-status"), "textContent", {
    get() { return previous; }, set() { writes++; }, configurable: true
  });
  Object.defineProperty(panel.q("#retry-usb"), "disabled", {set() { writes++; }, configurable: true});
  await panel.checkControllerUSB();
  assert.equal(writes, 0, "background checks must not flash the button or repeat status announcements");
  delete panel.q("#retry-usb").disabled;
  delete panel.q("#usb-status").textContent;
  models = ["dualshock4"];
  await panel.checkControllerUSB();
  assert.equal(panel.setupStep, "bluetooth");
  assert.equal(panel.usbPrepared(), false);
  assert.equal(panel.hasDS4Record(), true);
  assert.equal(panel.controllerStepReady(), false);
  assert.equal(panel.controllerComplete(), false);
  assert.equal(panel.equipmentStored.controller_type, "dualshock4");
  assert(panel.setupSteps().some(([name]) => name === "bluetooth"));
  panel.setupStep = "controller";
  panel.renderSetupController();
  assert.equal(panel.q("#controller-usb").hidden, true);
  assert.equal(panel.q("#controller-saved").hidden, false);
  assert.equal(panel.q("#usb-completed").hidden, true);
  assert.equal(panel.controllerComplete(), false);
  panel.controllerProfiles = [{name: "pad", type: "dualshock4", has_record: true, format: "bridge"}];
  assert.equal(panel.controllerStepReady(), false);
  assert(panel.setupSteps().some(([name]) => name === "bluetooth"));
  panel.setupStep = "bluetooth";
  panel.renderSetupController();
  await panel.checkControllerUSB();
  assert.equal(panel.q("#controller-saved").hidden, false);
  assert.equal(panel.q("#controller-usb").hidden, true);
  assert.deepEqual(loads, [...Array(4).fill("controller_usb_status"), "prepare_controller_usb"]);
});

test("USB onboarding stays on the USB step when the PS5 Bluetooth record cannot be read", async () => {
  global.document = {createElement: () => ({}), hidden: false};
  const panel = wizard();
  panel.setupActive = true;
  panel.setupStep = "controller";
  panel.equipmentStored.controller_type = "dualshock4";
  const calls = [];
  panel.ha.callService = async (_, service) => {
    calls.push(service);
    if (service === "controller_usb_status")
      return {response: {available: true, models: ["dualshock4"]}};
    throw new Error("USB: No se pudo leer el registro Bluetooth de la PS5. Comprueba que esté liberada y vuelve a intentarlo.");
  };

  await panel.checkControllerUSB();

  assert.deepEqual(calls, ["controller_usb_status", "prepare_controller_usb"]);
  assert.equal(panel.setupStep, "controller");
  assert.match(panel.q("#usb-status").textContent, /registro Bluetooth de la PS5/);
  assert.equal(panel.q("#retry-usb").hidden, false);
  assert.equal(panel.q("#retry-usb").disabled, false);
});

test("Payload Manager loading needs an explicit confirmation before retrying USB identity extraction", async () => {
  global.document = {createElement: () => ({}), hidden: false};
  const panel = wizard();
  panel.setupActive = true;
  panel.setupStep = "controller";
  panel.equipmentStored.controller_type = "dualshock4";
  panel.renderControllerProfiles = () => {};
  const attempts = [];
  panel.ha.callService = async (_, service, data) => {
    if (service === "controller_usb_status")
      return {response: {available: true, models: ["dualshock4"]}};
    attempts.push(data.allow_temporary_cleanup);
    if (!data.allow_temporary_cleanup)
      throw new Error("USB_TEMPORARY_LOADER_APPROVAL_REQUIRED");
    return {response: {prepared: true, profile: {
      name: "ds4-usb", type: "dualshock4", has_record: true, format: "ps5ctl"}}};
  };

  await panel.checkControllerUSB();
  assert.equal(panel.setupStep, "controller");
  assert.match(panel.q("#usb-status").textContent, /Payload Manager/);
  assert.equal(panel.q("#authorize-usb-loader").hidden, false);
  assert.deepEqual(attempts, [false]);

  await panel.checkControllerUSB(true, true);
  assert.deepEqual(attempts, [false, true]);
  assert.equal(panel.setupStep, "bluetooth");
  assert.equal(panel.q("#authorize-usb-loader").hidden, true);
});

test("saved USB pad resumes at Bluetooth verification before switch and requires a matching profile", () => {
  const p = wizard();
  Object.assign(p, {equipmentStored: {controller_type: "dualshock4", has_jailbreak: true},
    setupCatalogComplete: true, titleNameSaved: true, setupTitles: [{title_id: "app"}],
    remotePlayProfile: "user_7", remotePlayReady: true, usbController: "ds4-usb",
    controllerProfiles: [{type: "dualshock4", name: "ds4-usb", has_record: false, format: "ps5ctl"}]});
  p.setupChoice.title_id = p.setupStored.title_id = "app";
  assert.equal(p.suggestedSetupStep(), "bluetooth");
  p.setupStored.switch_configured = true;
  assert.equal(p.suggestedSetupStep(), "bluetooth");
  p.renderSummaryPowerTest();
  assert(p.q("#setup-start").hidden);
  assert(p.q("#setup-test-instructions").hidden);
  assert.match(p.q("#setup-power-help").textContent, /falta verificar Bluetooth/);
  p.usbController = "different";
  assert.equal(p.suggestedSetupStep(), "controller");
  p.controllerProfiles[0].has_record = true;
  assert.equal(p.suggestedSetupStep(), "bluetooth");
});

test("USB-extracted identity is visible but cannot be verified without the PS5 link record", () => {
  const previousDocument = global.document;
  global.document = {createElement: () => ({})};
  try {
    const p = wizard();
    Object.assign(p, {setupStep: "bluetooth", setupActive: true,
      equipmentStored: {controller_type: "dualshock4"}, usbController: "ds4-usb",
      controllerProfilesAvailable: true, bluetoothAvailable: true,
      controllerProfiles: [{name: "ds4-usb", type: "dualshock4", format: "ps5ctl",
        has_record: false}], labControllerProfiles: []});
    for (const id of ["#setup-controller", "#lab-controller"]) {
      const select = p.q(id);
      select.items = [];
      select.replaceChildren = (...items) => { select.items = items; };
      select.append = item => select.items.push(item);
    }

    p.renderSetupController();

    const usbIdentity = p.q("#setup-controller").items.find(item => item.value === "ds4-usb");
    assert(usbIdentity, "the identity read from USB should be shown to the user");
    assert.equal(usbIdentity.disabled, true, "an incomplete identity must not be verifiable");
    assert.match(usbIdentity.textContent, /USB.*registro.*pendiente/i);
    assert.equal(p.q("#open-verify-controller").disabled, true);
    assert.match(p.q("#controller-empty-status").textContent, /clave.*PS5/i);
    assert.match(p.q("#controller-empty-status").textContent, /USB/i);
  } finally {
    global.document = previousDocument;
  }
});
