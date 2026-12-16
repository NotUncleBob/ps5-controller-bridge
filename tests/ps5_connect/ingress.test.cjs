const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const script = fs.readFileSync(path.join(__dirname, "../../ps5_connect/host/navigation.js"), "utf8");
const ip = "192.168.1.50", panel = "ps5-connect-dashboard";

async function ingress({admin = true, on = true, entries = [], panels = {}, abort = false,
  fail = false, delay = false} = {}) {
  const posts = [], visits = [], serviceCalls = [];
  const el = {instructions: {}, "open-panel": {hidden: true}};
  if (on) {
    el.detected = {dataset: {ip}, setAttribute() {}, removeAttribute() {}};
    el["console-action"] = {};
  }
  const ha = {
    connected: true, user: {is_admin: admin}, panels: {config: {}, ...panels},
    callWS: async () => entries.map(([entry_id, console]) => ({
      entry_id, domain: "ps5_connect", title: "PS5 Connect · " + console, state: "loaded"
    })),
    callService: async (_, service, {entry_id}) => {
      serviceCalls.push(service);
      return {response: {console: entries.find(([id]) => id === entry_id)[1]}};
    },
    async callApi(method, url, data) {
      posts.push([method, url, data.console || data.handler]);
      if (fail) throw new Error("offline");
      if (data.handler) return {type: "form", flow_id: "flow", step_id: "user", data_schema: [{name: "console"}]};
      if (abort) return {type: "abort", reason: "already_configured"};
      const publish = () => { ha.panels[panel + "-new"] = {config: {entry: "new"}}; };
      if (delay) queueMicrotask(() => queueMicrotask(publish));
      else publish();
      return {type: "create_entry", result: {entry_id: "new"}};
    }
  };
  const top = {document: {querySelector: () => ({hass: ha})}, location: {pathname: "/ingress"},
    history: {replaceState: (_, __, route) => visits.push(["auto", route]),
      pushState: (_, __, route) => visits.push(["tap", route])},
    CustomEvent: class {}, dispatchEvent() {}};
  vm.runInNewContext(script, {document: {getElementById: id => el[id]},
    window: {top, frameElement: {isConnected: true}}, setTimeout: fn => queueMicrotask(fn)});
  await new Promise(setImmediate);
  return {posts, visits, serviceCalls, el};
}

test("a new awake console opens its own wizard even if another panel exists", async () => {
  const {posts, visits} = await ingress({entries: [["old", "192.168.1.55"]],
    panels: {[panel]: {config: {entry: "old"}}}, delay: true});
  assert.deepEqual(posts, [
    ["POST", "config/config_entries/flow", "ps5_connect"],
    ["POST", "config/config_entries/flow/flow", ip]
  ]);
  assert.deepEqual(visits, [["auto", "/" + panel + "-new"]]);
});

test("configured consoles open on tap only, matching the entry even with a port", async () => {
  const {posts, visits, el} = await ingress({entries: [["old", ip + ":9120"]],
    panels: {[panel]: {config: {entry: "other"}}, [panel + "-old"]: {config: {entry: "old"}}}});
  assert.deepEqual(visits, []);
  await el.detected.onclick();
  assert.deepEqual(visits, [["tap", "/" + panel + "-old"]]);
  assert.deepEqual(posts, []);
});

test("an existing pending entry opens its panel without requiring setup_status", async () => {
  const entry = "pending-entry";
  const {visits, serviceCalls, el} = await ingress({
    entries: [[entry, ip]],
    panels: {[panel]: {config: {entry}}}
  });
  await el.detected.onclick();
  assert.deepEqual(visits, [["tap", "/" + panel]]);
  assert.deepEqual(serviceCalls, []);
});

test("no setup for rest, non-admin, or an existing console with its panel hidden", async () => {
  for (const options of [{on: false}, {admin: false}, {entries: [["current", ip]]}]) {
    const {posts, visits, el} = await ingress(options);
    if (el.detected) await el.detected.onclick();
    assert.deepEqual(posts, []);
    assert.deepEqual(visits, []);
  }
});

test("manual setup remains reachable on failure or concurrent registration", async () => {
  for (const options of [{fail: true}, {abort: true}]) {
    const {visits, el} = await ingress(options);
    assert.equal(el["open-panel"].hidden, false);
    el["open-panel"].onclick();
    assert.deepEqual(visits, [["tap", "/config/integrations"]]);
  }
});
