const test = require("node:test");
const assert = require("node:assert/strict");

let Panel;
global.HTMLElement = class {};
global.customElements = {get() {}, define(name, component) { Panel = component; }};
require("../../custom_components/ps5_connect/ps5-connect-panel.js");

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
      if (!fields.has(id)) fields.set(id, {value: "", classList: {toggle() {}}});
      return fields.get(id);
    }
  });
  panel.q("#rp-profile").value = "player";
  panel.q("#rp-account").value = user.account_id_b64;
  panel.q("#rp-pin").value = "12345678";
  return panel;
}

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
    throw new Error("Uso a distancia: sin respuesta");
  };
  const status = panel.q("#rp-status");
  assert.equal(await panel.verifyExistingRemotePlay("user_7", status), false);
  assert.equal(status.textContent, "Uso a distancia: sin respuesta");
  assert.equal(panel.setupStep, "rp");
  await panel.continueRemotePlay();
  assert.equal(panel.setupStep, "application");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].service, "verify_remote_play");
  assert.equal(requests[0].data.passcode, "0123");
  assert.equal("pin" in requests[0].data, false);
});

test("a different saved profile cannot advance the wizard", () => {
  const panel = wizard();
  Object.assign(panel, {remotePlayReady: true, remotePlayProfile: "user_8"});
  panel.continueRemotePlay();
  assert.equal(panel.q("#continue-remote-play").disabled, true);
  assert.equal(panel.suggestedSetupStep(), "rp");
});
