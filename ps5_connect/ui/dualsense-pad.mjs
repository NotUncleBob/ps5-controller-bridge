const CODE_DIGITS = Object.freeze({
  left: "1", up: "2", right: "3", down: "4",
  r1: "5", r2: "6", l1: "7", l2: "8",
  triangle: "9", square: "0",
});

const SYMBOLS = Object.freeze({
  left: "←", up: "↑", right: "→", down: "↓",
  l1: "L1", l2: "L2", r1: "R1", r2: "R2",
  triangle: "△", square: "□", circle: "○", cross: "×",
  create: "Create", options: "Options", ps: "PS",
});

const DEFAULT_LABELS = Object.freeze({
  codeTitle: "Código de acceso del perfil",
  liveTitle: "Mando de la consola",
  codeHint: "Se escribe aquí. Estos botones no pulsan el mando de la consola.",
  liveHint: "Cada toque envía una pulsación a la consola.",
  close: "Cerrar",
  codeInput: "Código de cuatro dígitos",
  codeSlots: "Botones elegidos",
  typeCode: "También puedes escribir los cuatro dígitos",
  undo: "Deshacer",
  clear: "Limpiar",
  dpad: "Cruceta",
  face: "Botones de acción",
  empty: "Vacío",
  states: {
    disconnected: "Sin conexión",
    connecting: "Conectando",
    ready: "Listo",
    sending: "Enviando",
    closing: "Cerrando",
    error: "Error de conexión",
  },
  buttons: {
    left: "Izquierda", up: "Arriba", right: "Derecha", down: "Abajo",
    l1: "L1", l2: "L2", r1: "R1", r2: "R2",
    triangle: "Triángulo", square: "Cuadrado",
    circle: "Círculo", cross: "Cruz",
    create: "Create", options: "Options", ps: "PS",
  },
});

function element(tag, className, textValue) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (textValue !== undefined) node.textContent = textValue;
  return node;
}

export class Ps5ConnectPad extends HTMLElement {
  static get observedAttributes() {
    return ["mode", "state", "remaining-seconds", "disabled"];
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._value = "";
    this._labels = DEFAULT_LABELS;
    this._timers = new Set();
    this._controls = [];
  }

  connectedCallback() {
    this._render();
  }

  disconnectedCallback() {
    for (const timer of this._timers) clearTimeout(timer);
    this._timers.clear();
    this._value = "";
  }

  attributeChangedCallback(name) {
    if (!this.isConnected) return;
    if (name === "mode") this._render();
    else this._sync();
  }

  get mode() {
    return this.getAttribute("mode") === "live" ? "live" : "code";
  }

  set mode(value) {
    this.setAttribute("mode", value === "live" ? "live" : "code");
  }

  get state() {
    const value = this.getAttribute("state");
    return Object.prototype.hasOwnProperty.call(DEFAULT_LABELS.states, value) ? value : "disconnected";
  }

  set state(value) {
    this.setAttribute("state", value);
  }

  get value() {
    return this._value;
  }

  set value(value) {
    this._setValue(value, false);
  }

  get labels() {
    return this._labels;
  }

  set labels(value) {
    this._labels = {
      ...DEFAULT_LABELS,
      ...value,
      states: { ...DEFAULT_LABELS.states, ...value?.states },
      buttons: { ...DEFAULT_LABELS.buttons, ...value?.buttons },
    };
    if (this.isConnected) this._render();
  }

  _setValue(value, emit) {
    const next = String(value ?? "").replace(/[^0-9]/g, "").slice(0, 4);
    if (this._input && this._input.value !== next) this._input.value = next;
    if (next === this._value) return;
    this._value = next;
    this._renderSlots();
    if (emit) {
      this.dispatchEvent(new CustomEvent("ps5-code-change", {
        detail: { value: next },
        bubbles: true,
        composed: true,
      }));
    }
  }

  _button(id) {
    const button = element("button", "pad-button pad-button--" + id);
    button.type = "button";
    button.dataset.button = id;
    const label = this._labels.buttons[id] || id;
    const symbol = element("span", "pad-symbol", SYMBOLS[id]);
    button.append(symbol);
    if (this.mode === "code") {
      const digit = CODE_DIGITS[id];
      if (!digit) return null;
      button.append(element("small", "pad-digit", digit));
      button.setAttribute("aria-label", label + ": " + digit);
    } else {
      button.setAttribute("aria-label", label);
    }
    button.addEventListener("click", () => this._activate(id, button));
    this._controls.push(button);
    return button;
  }

  _activate(id, button) {
    if (this.hasAttribute("disabled") || this.state === "closing") return;
    button.classList.add("is-pressed");
    const timer = setTimeout(() => {
      button.classList.remove("is-pressed");
      this._timers.delete(timer);
    }, 170);
    this._timers.add(timer);
    if (this.mode === "code") {
      if (this._value.length < 4) this._setValue(this._value + CODE_DIGITS[id], true);
      return;
    }
    this.dispatchEvent(new CustomEvent("ps5-button-press", {
      detail: { button: id },
      bubbles: true,
      composed: true,
    }));
  }

  _cluster(kind, positions) {
    const cluster = element("div", "pad-cluster pad-cluster--" + kind);
    cluster.setAttribute("role", "group");
    cluster.setAttribute("aria-label", kind === "dpad" ? this._labels.dpad : this._labels.face);
    for (const id of positions) {
      const button = id && this._button(id);
      cluster.append(button || element("span", "pad-gap"));
    }
    return cluster;
  }

  _render() {
    this._controls = [];
    this._input = null;
    this._slots = null;
    const root = this.shadowRoot;
    root.replaceChildren();

    const style = element("link");
    style.rel = "stylesheet";
    style.href = new URL("./dualsense-pad.css?v=0.1.2", import.meta.url).href;
    root.append(style);

    const wrapper = element("section", "pad");
    wrapper.dataset.mode = this.mode;
    const header = element("div", "pad-header");
    const heading = element("h2", "pad-title", this.mode === "code" ? this._labels.codeTitle : this._labels.liveTitle);
    const close = element("button", "pad-close", this._labels.close);
    close.type = "button";
    close.setAttribute("aria-label", this._labels.close);
    close.addEventListener("click", () => {
      this.dispatchEvent(new CustomEvent("ps5-pad-close", { bubbles: true, composed: true }));
    });
    header.append(heading, close);
    wrapper.append(header);

    const hint = element("p", "pad-hint", this.mode === "code" ? this._labels.codeHint : this._labels.liveHint);
    wrapper.append(hint);

    if (this.mode === "live") {
      this._status = element("p", "pad-status");
      this._status.setAttribute("role", "status");
      this._status.setAttribute("aria-live", "polite");
      wrapper.append(this._status);
    } else {
      this._status = null;
    }

    const shell = element("div", "pad-shell");
    shell.setAttribute("role", "group");
    shell.setAttribute("aria-label", this.mode === "code" ? this._labels.codeTitle : this._labels.liveTitle);

    const shoulders = element("div", "pad-shoulders");
    const leftShoulder = element("div", "pad-shoulder-side");
    leftShoulder.append(this._button("l2"), this._button("l1"));
    const rightShoulder = element("div", "pad-shoulder-side");
    rightShoulder.append(this._button("r1"), this._button("r2"));
    shoulders.append(leftShoulder, rightShoulder);
    shell.append(shoulders);

    const body = element("div", "pad-body");
    body.append(
      this._cluster("dpad", [null, "up", null, "left", null, "right", null, "down", null]),
      this._cluster("face", [
        null, "triangle", null,
        "square", null, this.mode === "live" ? "circle" : null,
        null, this.mode === "live" ? "cross" : null, null,
      ]),
    );
    shell.append(body);

    if (this.mode === "live") {
      const center = element("div", "pad-center");
      center.append(this._button("create"), this._button("ps"), this._button("options"));
      shell.append(center);
    }
    wrapper.append(shell);

    if (this.mode === "code") {
      const entry = element("div", "pad-entry");
      const slotsTitle = element("p", "pad-entry-title", this._labels.codeSlots);
      this._slots = element("div", "pad-slots");
      this._slots.setAttribute("role", "group");
      this._slots.setAttribute("aria-label", this._labels.codeSlots);
      const label = element("label", "pad-input-label", this._labels.typeCode);
      this._input = element("input", "pad-input");
      this._input.type = "text";
      this._input.inputMode = "numeric";
      this._input.maxLength = 4;
      this._input.autocomplete = "off";
      this._input.spellcheck = false;
      this._input.setAttribute("aria-label", this._labels.codeInput);
      this._input.value = this._value;
      this._input.addEventListener("input", () => this._setValue(this._input.value, true));
      label.append(this._input);
      const actions = element("div", "pad-entry-actions");
      const undo = element("button", "pad-action", this._labels.undo);
      undo.type = "button";
      undo.addEventListener("click", () => this._setValue(this._value.slice(0, -1), true));
      const clear = element("button", "pad-action", this._labels.clear);
      clear.type = "button";
      clear.addEventListener("click", () => this._setValue("", true));
      actions.append(undo, clear);
      const entryHeader = element("div", "pad-entry-header");
      entryHeader.append(slotsTitle, actions);
      this._controls.push(undo, clear, this._input);
      entry.append(entryHeader, this._slots, label);
      wrapper.append(entry);
      this._renderSlots();
    }

    root.append(wrapper);
    this._sync();
  }

  _renderSlots() {
    if (!this._slots) return;
    const digitToId = Object.fromEntries(Object.entries(CODE_DIGITS).map(([id, digit]) => [digit, id]));
    this._slots.replaceChildren();
    for (let index = 0; index < 4; index++) {
      const digit = this._value[index];
      const slot = element("span", "pad-slot");
      slot.setAttribute("aria-label", digit
        ? String(index + 1) + ": " + this._labels.buttons[digitToId[digit]]
        : String(index + 1) + ": " + this._labels.empty);
      slot.append(
        element("strong", "", digit ? SYMBOLS[digitToId[digit]] : "·"),
        element("small", "", digit || ""),
      );
      this._slots.append(slot);
    }
  }

  _sync() {
    if (this._status) {
      const state = this.state;
      const remaining = Number(this.getAttribute("remaining-seconds"));
      let value = this._labels.states[state];
      if (state === "ready" && Number.isFinite(remaining) && remaining >= 0 && this.hasAttribute("remaining-seconds")) {
        value += " · " + Math.ceil(remaining) + " s";
      }
      this._status.textContent = value;
      this._status.dataset.state = state;
    }
    const disableControls = this.hasAttribute("disabled") || (this.mode === "live" && this.state === "closing");
    for (const node of this._controls) node.disabled = disableControls;
  }
}

if (!customElements.get("ps5-connect-pad")) {
  customElements.define("ps5-connect-pad", Ps5ConnectPad);
}
