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
  const fs = require("node:fs");
  const dashboard = fs.readFileSync("custom_components/ps5_connect/dashboard.py", "utf8");
  const panelSource = fs.readFileSync("custom_components/ps5_connect/ps5-connect-panel.js", "utf8");
  assert.match(dashboard, new RegExp(`PANEL_VERSION = "${version}"`));
  assert.doesNotMatch(panelSource, /PS5Upload/);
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
    avaOnline: true,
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

function setupRecoveryPanel(serviceCall) {
  const fields = new Map();
  const panel = Object.assign(Object.create(Panel.prototype), {
    cfg: {entry: "test", player: "media_player.ps5", library: "sensor.ps5_library",
      recent: "sensor.ps5_recent", setup: "sensor.ps5_setup"},
    setupActive: true, setupLoaded: false, setupLoading: false,
    setupRefreshPending: false, avaOnline: true, avaGeneration: 4,
    equipmentStored: {has_jailbreak: true, controller_type: "dualshock4"},
    renderSetup() {}, renderSetupSteps() {}, renderSetupSwitches() {},
    renderSetupDiagnostics() {}, renderEquipment() {}, renderControllerProfiles() {},
    renderRemotePlayProfiles() {}, updateStartStatus() {}, validateSetup() {},
    suggestedSetupStep() { return "profile"; }, syncAccess() {}, renderPin() {},
    renderPower() {}, renderRelease() {}, updateHistory() {}, grid() {},
    node(_tag, text = "") { return {textContent: text}; },
    loadPanelPowerStatus() {}, loadUsers() {}, loadPinStatus() {},
    q(id) {
      if (!fields.has(id)) fields.set(id, {value: "", textContent: "", disabled: false,
        hidden: false, tabIndex: -1,
        classList: {toggle() {}, add() {}, remove() {}},
        setAttribute() {}, replaceChildren() {}, append() {}, close() {}, showModal() {}, focus() {}});
      return fields.get(id);
    }
  });
  const makeHass = (online, setupState = "pending") => ({
    user: {is_admin: true}, language: "en",
    states: {
      "media_player.ps5": {state: "on", attributes: {}},
      "sensor.ps5_library": {state: "on", attributes: {ava_online: online,
        profiles_available: online}},
      "sensor.ps5_recent": {state: "unknown", attributes: {}},
      "sensor.ps5_setup": {state: setupState, attributes: {}}
    },
    callService: serviceCall
  });
  panel.hass = makeHass(true);
  panel.reportAva = (online, setupState = "pending") => {
    panel.hass = makeHass(online, setupState);
  };
  return panel;
}

function pendingSetupStatus({avaOnline = false, paired = false} = {}) {
  return {response: {has_jailbreak: true, controller_type: "dualshock4",
    ava_paired: paired, ava_online: avaOnline, host_connection: "ready",
    uid: 7, title_id: "PPSA00001", switch_entity_id: "switch.ps5_power",
    switch_configured: true, external_switch_ids: [], controller_profiles: [],
    lab_controller_profiles: []}};
}

function readySetupStatus({avaOnline = true} = {}) {
  return {response: {has_jailbreak: true, controller_type: "dualshock4",
    ava_paired: true, ava_online: avaOnline, host_connection: "ready",
    uid: 7, title_id: "PPSA00001", switch_entity_id: "switch.ps5_power",
    switch_configured: true, external_switch_ids: [], controller_profiles: [],
    lab_controller_profiles: []}};
}

test("release update offers a direct ELF update and confirms the installed version", async () => {
  const fields = new Map();
  const calls = [];
  const p = Object.assign(Object.create(Panel.prototype), {
    cfg: {entry: "entry-1"}, online: true,
    ha: {user: {is_admin: true}, callService: async (...args) => {
      calls.push(args);
      return {response: {updated: true, version: "13.1.39"}};
    }},
    q(id) {
      if (!fields.has(id)) fields.set(id, {textContent: "", hidden: false,
        disabled: false, classList: {add() {}, remove() {}}});
      return fields.get(id);
    }
  });

  p.renderRelease({update_available: true, latest_version: "13.1.39",
    console_version: "13.1.38"});
  assert.equal(p.q("#release-title").textContent, "Actualización disponible · v13.1.39");
  assert.equal(p.q("#update-console-elf").hidden, false);

  await p.updateConsoleElf();

  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], "ps5_connect");
  assert.equal(calls[0][1], "update_console_elf");
  assert.deepEqual(calls[0][2], {entry_id: "entry-1", confirmed: true});
  assert.equal(p.q("#release-title").textContent, "Consola actualizada · v13.1.39");
  assert.equal(p.q("#release-detail").textContent, "Versión instalada: v13.1.39");
  assert.equal(p.q("#update-console-elf").hidden, true);
});

test("release update action is unavailable to non-admin users", async () => {
  const calls = [];
  const p = Object.assign(Object.create(Panel.prototype), {
    cfg: {entry: "entry-1"}, online: true, ha: {user: {is_admin: false},
      callService: async (...args) => calls.push(args)},
    q() { return {textContent: "", hidden: false, disabled: false,
      classList: {add() {}, remove() {}}}; }
  });
  await p.updateConsoleElf();
  assert.deepEqual(calls, []);
});

test("loading setup while AVA1 is offline keeps saved choices and does not query users", async () => {
  const p = wizard();
  const calls = [];
  const elements = new Map();
  p.q = id => {
    if (!elements.has(id)) elements.set(id, {value: "", textContent: "", disabled: false});
    return elements.get(id);
  };
  p.ha.callService = async (_domain, service) => {
    calls.push(service);
    if (service !== "setup_status") throw new Error("Unexpected offline AVA1 read");
    return {response: {has_jailbreak: true, controller_type: "dualshock4",
      ava_paired: true, ava_online: false, host_connection: "ready",
      uid: 7, title_id: "PPSA00001", switch_entity_id: "switch.ps5_power",
      switch_configured: true, external_switch_ids: [], controller_profiles: [],
      lab_controller_profiles: []}};
  };
  p.renderControllerProfiles = () => {};
  p.updateStartStatus = () => {};
  p.renderRemotePlayProfiles = () => {};
  p.renderEquipment = () => {};
  p.renderSetup = () => {};
  p.renderSetupSteps = () => {};
  p.validateSetup = () => {};
  p.suggestedSetupStep = () => "profile";

  await p.loadSetup(true);

  assert.deepEqual(calls, ["setup_status"]);
  assert.equal(p.setupLoaded, true);
  assert.equal(p.hostConnection, "ready");
  assert.deepEqual(p.setupStored, {uid: 7, title_id: "PPSA00001",
    switch_entity_id: "switch.ps5_power", switch_configured: true});
  assert.deepEqual(p.setupChoice, p.setupStored);
  assert.match(p.q("#setup-notice").textContent, /cuando.+conect/i);
});

test("setup status arriving after AVA1 disconnect recovers saved choices without reading users", async () => {
  let resolveStatus;
  const calls = [];
  const p = setupRecoveryPanel((_domain, service) => {
    calls.push(service);
    if (service !== "setup_status") throw new Error("Unexpected AVA1 read: " + service);
    return new Promise(resolve => { resolveStatus = resolve; });
  });

  const loading = p.loadSetup(true);
  p.reportAva(false);
  resolveStatus(readySetupStatus({avaOnline: true}));
  await loading;

  assert.deepEqual(calls, ["setup_status"]);
  assert.equal(p.avaOnline, false);
  assert.equal(p.setupLoaded, true);
  assert.equal(p.setupStored.uid, 7);
  assert.deepEqual(p.setupChoice, p.setupStored);
  assert.match(p.q("#setup-notice").textContent, /cuando.+conect/i);
});

test("failed setup status after an AVA1 drop retries local settings once while pending", async () => {
  let rejectStatus;
  let calls = 0;
  const p = setupRecoveryPanel((_domain, service) => {
    assert.equal(service, "setup_status");
    calls++;
    if (calls === 1) return new Promise((_resolve, reject) => { rejectStatus = reject; });
    return Promise.resolve(pendingSetupStatus());
  });

  const loading = p.loadSetup(true);
  p.reportAva(false);
  rejectStatus(new Error("AVA1 disconnected"));
  await loading;
  await new Promise(resolve => setImmediate(resolve));

  assert.equal(calls, 2);
  assert.equal(p.avaOnline, false);
  assert.equal(p.setupStep, "equipment");
  assert.equal(p.setupLoaded, false);
  assert.match(p.q("#setup-notice").textContent, /emparejamiento de la consola/i);
  assert.equal(p.setupStatusRetryPending, false);
});

test("failed users read after AVA1 drops restores the saved offline setup steps", async () => {
  let rejectUsers;
  const calls = [];
  const p = setupRecoveryPanel((_domain, service) => {
    calls.push(service);
    if (service === "setup_status") return Promise.resolve(readySetupStatus());
    if (service === "users") return new Promise((_resolve, reject) => { rejectUsers = reject; });
    throw new Error("Unexpected service " + service);
  });

  const loading = p.loadSetup(true);
  await new Promise(resolve => setImmediate(resolve));
  p.reportAva(false);
  rejectUsers(new Error("AVA1 disconnected"));
  await loading;

  assert.deepEqual(calls, ["setup_status", "users"]);
  assert.equal(p.avaOnline, false);
  assert.equal(p.setupLoaded, true);
  assert.equal(p.setupStored.uid, 7);
  assert.match(p.q("#setup-notice").textContent, /cuando.+conect/i);
  assert.equal(p.setupRefreshPending, false);
});

test("opening Configuration after a panel disconnect reloads local setup and clears stale AVA controls", async () => {
  const calls = [];
  const p = setupRecoveryPanel((_domain, service) => {
    calls.push(service);
    if (service !== "setup_status") throw new Error("Unexpected AVA1 read: " + service);
    return Promise.resolve(readySetupStatus({avaOnline: false}));
  });
  p.setupActive = false;
  p.setupLoaded = true;
  p.setupStored = {uid: 7, title_id: "PPSA00001", switch_entity_id: "switch.ps5_power",
    switch_configured: true};
  p.setupChoice = {...p.setupStored};
  p.setupUsers = [{uid: 7, name: "Old profile"}];
  p.setupTitles = [{title_id: "PPSA99999", title_name: "Old catalog"}];
  p.setupCatalogComplete = true;
  p.catalogLoaded = true;
  p.profileOnline = true;
  p.avaOnline = true;
  p.reportAva(false, "ready");

  assert.equal(p.setupLoaded, false);
  assert.equal(p.setupStatusRetryPending, true);
  p.showView("setup");
  await new Promise(resolve => setImmediate(resolve));

  assert.deepEqual(calls, ["setup_status"]);
  assert.equal(p.setupLoaded, true);
  assert.equal(p.avaOnline, false);
  assert.deepEqual(p.setupStored, {uid: 7, title_id: "PPSA00001",
    switch_entity_id: "switch.ps5_power", switch_configured: true});
  assert.deepEqual(p.setupUsers, []);
  assert.deepEqual(p.setupTitles, []);
  assert.equal(p.profileOnline, false);
});

test("a ready offline setup can navigate through saved steps while pending setup stays gated", () => {
  const p = wizard();
  p.equipmentStored = {has_jailbreak: true, controller_type: "dualshock4"};
  p.jailbreakReady = true;
  p.setupUsers = [];
  p.avaOnline = false;
  p.setupChoice = {uid: 7};
  p.setupStored = {uid: 7};
  p.remotePlayReady = true;
  p.remotePlayProfile = "user_7";
  p.ha.states = {"sensor.setup": {state: "ready"}};
  p.cfg.setup = "sensor.setup";

  assert.equal(p.suggestedSetupStep(), "profile");
  assert.equal(p.setupNavigationLimit(), p.setupSteps().length - 1);

  p.ha.states["sensor.setup"] = {state: "pending"};
  assert.equal(p.setupNavigationLimit(), p.setupSteps().findIndex(([name]) =>
    name === p.suggestedSetupStep()));
});

test("late user and PIN responses from a previous AVA connection are discarded", async () => {
  const p = wizard();
  p.avaGeneration = 4;
  p.profileOnline = true;
  p.profilesLoading = false;
  p.pinPolling = false;
  p.pin = null;
  p.node = (_tag, text) => ({text});
  p.renderUsers = () => { p.renderedUsers = true; };
  const target = {replaceChildren(...children) { this.children = children; }};
  p.q = id => id === "#users" ? target : {replaceChildren() {}};
  let resolveUsers, resolvePin;
  p.ha.callService = (_domain, service) => new Promise(resolve => {
    if (service === "users") resolveUsers = resolve;
    else if (service === "pin_status") resolvePin = resolve;
    else throw new Error("Unexpected service " + service);
  });

  const users = p.loadUsers();
  const pin = p.loadPinStatus();
  p.avaGeneration++;
  p.profileOnline = false;
  resolveUsers({response: {available: true, users: [{uid: 7}]}});
  resolvePin({response: {available: true, state: "waiting", pin: "12345678"}});
  await Promise.all([users, pin]);

  assert.equal(p.profiles, undefined);
  assert.equal(p.renderedUsers, undefined);
  assert.equal(p.pin, null);
});

test("reconnection during setup loading schedules one fresh read instead of losing recovery", async () => {
  const p = wizard();
  const fields = new Map();
  p.q = id => {
    if (!fields.has(id)) fields.set(id, {value: "", textContent: "", hidden: false,
      disabled: false, classList: {toggle() {}, add() {}, remove() {}}});
    return fields.get(id);
  };
  p.setupLoaded = true;
  p.setupLoading = false;
  p.setupActive = true;
  p.avaOnline = false;
  p.avaGeneration = 1;
  p.setupRefreshPending = false;
  p.validateSetup = () => {};
  let resolveFirst, calls = 0;
  p.ha.callService = () => {
    calls++;
    if (calls === 1) return new Promise(resolve => { resolveFirst = resolve; });
    return Promise.reject(new Error("second read observed"));
  };

  const loading = p.loadSetup(true);
  p.avaGeneration++;
  p.avaOnline = true;
  p.setupRefreshPending = true;
  resolveFirst({response: {ava_online: false}});
  await loading;
  await new Promise(resolve => setTimeout(resolve, 0));

  assert.equal(calls, 2);
  assert.equal(p.setupRefreshPending, false);
});

test("returning to Configuration consumes its pending recovery refresh once", () => {
  const p = wizard();
  const fields = new Map();
  p.q = id => {
    if (!fields.has(id)) fields.set(id, {value: "", hidden: false, tabIndex: -1,
      classList: {toggle() {}}, setAttribute() {}, close() {}});
    return fields.get(id);
  };
  p.setupLoaded = true;
  p.setupLoading = false;
  p.setupActive = false;
  p.setupRefreshPending = true;
  p.avaOnline = true;
  p.renderSetupSwitches = () => {};
  p.loadSetup = (...args) => { p.refreshes = (p.refreshes || 0) + 1; p.refreshArgs = args; };

  p.showView("setup");
  p.showView("setup");

  assert.equal(p.refreshes, 1);
  assert.deepEqual(p.refreshArgs, [true]);
  assert.equal(p.setupRefreshPending, false);
});

test("initial AVA1 availability does not schedule a duplicate pending setup load", () => {
  const p = wizard();
  const fields = new Map();
  p.cfg = {entry: "test", player: "media_player.ps5", library: "sensor.games",
    recent: "sensor.recent", setup: "sensor.setup", start_button: null};
  p.q = id => {
    if (!fields.has(id)) fields.set(id, {value: "", textContent: "", hidden: false,
      disabled: false, tabIndex: -1, classList: {toggle() {}}, setAttribute() {}, close() {}});
    return fields.get(id);
  };
  p.renderSetupSteps = () => {};
  p.renderSetupSwitches = () => {};
  p.validateSetup = () => {};
  p.loadSetup = () => { p.loadCalls = (p.loadCalls || 0) + 1; p.setupLoading = true; };
  delete p.avaOnline;
  p.ha = {user: {is_admin: true, id: "admin"}, states: {
    "media_player.ps5": {state: "off", attributes: {source_list: []}},
    "sensor.games": {state: "0", attributes: {ava_online: true}},
    "sensor.recent": {state: ""},
    "sensor.setup": {state: "pending"},
  }};

  p.hass = p.ha;

  assert.equal(p.setupActive, true);
  assert.equal(p.loadCalls, 1);
  assert.equal(p.setupRefreshPending, undefined);
});

test("returning from Configuration to Panel reloads users and PIN after AVA1 recovers", () => {
  const p = wizard();
  const fields = new Map();
  p.q = id => {
    if (!fields.has(id)) fields.set(id, {value: "", hidden: false, tabIndex: -1,
      classList: {toggle() {}}, setAttribute() {}, close() {}});
    return fields.get(id);
  };
  p.setupActive = true;
  p.panelReady = true;
  p.profileOnline = true;
  p.profilesLoaded = false;
  p.profilesLoading = false;
  p.pinLoaded = false;
  p.pinPolling = false;
  p.loadPanelPowerStatus = () => {};
  p.loadUsers = () => { p.userReads = (p.userReads || 0) + 1; p.profilesLoaded = true; };
  p.loadPinStatus = () => { p.pinReads = (p.pinReads || 0) + 1; p.pinLoaded = true; };

  p.showView("panel");

  assert.equal(p.userReads, 1);
  assert.equal(p.pinReads, 1);
});

test("PIN timer discards a response after Configuration opens", async () => {
  const p = wizard();
  p.setupActive = false;
  p.profileOnline = true;
  p.pin = {state: "waiting", pin: "11111111"};
  p.pinPolling = false;
  p.lastPinPoll = 0;
  p.avaGeneration = 2;
  p.renderPin = () => {};
  global.document = {hidden: false};
  let resolve;
  p.ha.callService = () => new Promise(ok => { resolve = ok; });

  p.tickPin();
  p.setupActive = true;
  resolve({response: {state: "waiting", pin: "22222222"}});
  await new Promise(done => setTimeout(done, 0));

  assert.equal(p.pin.pin, "11111111");
});

test("PIN polling does not query AVA1 while Configuration is open", () => {
  const p = wizard();
  p.setupActive = true;
  p.profileOnline = true;
  p.pin = {state: "waiting", pin: "12345678"};
  let calls = 0;
  p.ha.callService = () => { calls++; };

  p.tickPin();

  assert.equal(calls, 0);
});

test("setup PIN response from a disconnected AVA generation is neither displayed nor retained", async () => {
  let resolvePin;
  const p = setupRecoveryPanel(() => new Promise(resolve => { resolvePin = resolve; }));
  p.validateRemotePlay = () => {};
  p.setupStored = {uid: 7};
  p.q("#rp-pin").value = "87654321";

  const generating = p.generateSetupPin();
  assert.equal(p.q("#rp-pin").value, "");
  p.reportAva(false);
  resolvePin({response: {state: "waiting", pin: "12345678", account_matches: true}});
  const result = await generating;

  assert.equal(result, false);
  assert.equal(p.q("#rp-pin").value, "");
  assert.doesNotMatch(p.q("#rp-status").textContent, /PIN recibido/i);
});

test("setup PIN polling stops after disconnect during the wait before a status request", async () => {
  const calls = [];
  const p = setupRecoveryPanel((_domain, service) => {
    calls.push(service);
    if (service === "generate_pin") return Promise.resolve({response: {state: "starting"}});
    throw new Error("pin_status must not run after the disconnect");
  });
  p.validateRemotePlay = () => {};
  p.setupStored = {uid: 7};
  p.q("#rp-pin").value = "87654321";
  const originalSetTimeout = global.setTimeout;
  let finishWait;
  global.setTimeout = callback => { finishWait = callback; return 1; };
  try {
    const generating = p.generateSetupPin();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(typeof finishWait, "function");
    p.reportAva(false);
    finishWait();
    const result = await generating;

    assert.equal(result, false);
    assert.deepEqual(calls, ["generate_pin"]);
    assert.equal(p.q("#rp-pin").value, "");
  } finally {
    global.setTimeout = originalSetTimeout;
  }
});

test("daily PIN generation discards a response from the previous AVA generation", async () => {
  let resolvePin;
  const p = setupRecoveryPanel(() => new Promise(resolve => { resolvePin = resolve; }));
  p.setupActive = false;
  p.profileOnline = true;
  p.wasProfileOnline = true;
  p.pin = null;
  p.q("#generate-pin").disabled = false;
  p.reportAva(true, "ready");
  const generating = p.generatePin();
  p.reportAva(false, "ready");
  resolvePin({response: {state: "waiting", pin: "12345678"}});
  await generating;

  assert.equal(p.pin, null);
  assert.doesNotMatch(p.q("#notice").textContent, /PIN de Remote Play generado/i);
});

test("an AVA1 transport failure does not trigger PS5Upload bootstrap", async () => {
  const p = wizard();
  const fields = new Map();
  p.q = id => {
    if (!fields.has(id)) fields.set(id, {value: "", textContent: "", hidden: false,
      disabled: false, classList: {add() {}, remove() {}}});
    return fields.get(id);
  };
  const calls = [];
  p.ha.callService = async (_domain, service) => {
    calls.push(service);
    if (service === "check_direct") return {response: {reachable: false,
      available: false, reason: "ava_unreachable"}};
    throw new Error("PS5Upload must not be started for a transient AVA1 failure");
  };

  await p.confirmJailbreakReady();

  assert.deepEqual(calls, ["check_direct"]);
  assert.match(p.q("#jailbreak-ready-status").textContent, /no responde por AVA1/i);
});

test("daily panel does not auto-read users or PIN from a paired but offline AVA1 engine", () => {
  const p = wizard();
  const elements = new Map();
  p.q = id => {
    if (!elements.has(id)) elements.set(id, {value: "", classList: {toggle() {}},
      replaceChildren() {}, append() {}, textContent: ""});
    return elements.get(id);
  };
  p.cfg = {entry: "test", player: "media_player.ps5", library: "sensor.ps5_library",
    recent: "sensor.ps5_recent", setup: "sensor.ps5_setup"};
  p.syncAccess = () => {};
  p.loadPanelPowerStatus = () => {};
  p.loadUsers = () => { p.autoReads.push("users"); };
  p.loadPinStatus = () => { p.autoReads.push("pin_status"); };
  p.renderSetupSwitches = () => {};
  p.renderRelease = () => {};
  p.renderPower = () => {};
  p.updateHistory = () => {};
  p.grid = () => {};
  p.node = (tag, text) => ({tag, text});
  p.autoReads = [];
  p.ha = {user: {is_admin: true, id: "admin"}, states: {
    "media_player.ps5": {state: "idle", attributes: {source_list: []}},
    "sensor.ps5_library": {state: "92", attributes: {profiles_available: true,
      ava_paired: true, ava_online: false}},
    "sensor.ps5_recent": {state: ""},
    "sensor.ps5_setup": {state: "ready"},
  }};

  p.hass = p.ha;

  assert.equal(p.online, true);
  assert.equal(p.profileOnline, false);
  assert.deepEqual(p.autoReads, []);

  p.ha.states["sensor.ps5_library"] = {state: "92", attributes: {
    profiles_available: true, ava_paired: true, ava_online: true}};
  p.hass = p.ha;
  assert.equal(p.profileOnline, true);
  assert.deepEqual(p.autoReads, ["users", "pin_status"]);
});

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
