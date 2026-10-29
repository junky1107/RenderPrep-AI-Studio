const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

function createElement(value = "") {
  const listeners = new Map();
  return {
    value,
    disabled: false,
    checked: false,
    textContent: "",
    addEventListener(type, callback) {
      const callbacks = listeners.get(type) || [];
      callbacks.push(callback);
      listeners.set(type, callbacks);
    },
    dispatch(type) {
      for (const callback of listeners.get(type) || []) callback({ target: this });
    },
  };
}

function loadController() {
  const ids = [
    "renderKeyPower", "renderKeySize", "renderFillPower", "renderFillSize", "renderRimPower", "renderRimSize",
    "renderWorldStrength", "renderLightAngle", "renderKeyColor", "renderFillColor", "renderRimColor",
    "renderWorldColor", "renderRoomRepeatU", "renderRoomRepeatV", "renderExposure", "renderViewTransform",
    "renderLook", "renderSettingsError", "btnResetRenderSettings",
  ];
  const elements = new Map(ids.map((id) => [id, createElement()]));
  const values = new Map();
  const fakeWindow = {
    document: { getElementById: (id) => elements.get(id) || null },
    localStorage: {
      getItem: (key) => values.has(key) ? values.get(key) : null,
      setItem: (key, value) => values.set(key, String(value)),
    },
  };
  const modulePath = path.resolve(__dirname, "../app/static/studio/render-settings.js");
  const source = fs.readFileSync(modulePath, "utf8");
  const vm = require("node:vm");
  vm.runInNewContext(source, { window: fakeWindow, globalThis: fakeWindow });
  return { controller: fakeWindow.MaterialRenderSettings, elements, values };
}

test("scene controls load preset defaults, persist edits by preset, and reject invalid values", () => {
  const { controller, elements, values } = loadController();
  const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../app/static/studio/scene-presets.json"), "utf8"));
  const notifications = [];
  controller.configure(manifest, "wood_product_v1");
  controller.bind((settings) => notifications.push(settings));

  assert.equal(controller.get().lighting.key_power, 700);
  assert.equal(controller.get().lighting.fill_power, 50);
  assert.deepEqual(Array.from(controller.get().lighting.world_color), [0.18, 0.18, 0.18]);
  assert.equal(controller.get().color_management.exposure, 0);

  elements.get("renderKeyColor").value = "#ff0000";
  elements.get("renderKeyColor").dispatch("input");
  assert.deepEqual(Array.from(controller.get().lighting.key_color), [1, 0, 0]);

  elements.get("renderKeyPower").value = "900";
  elements.get("renderKeyPower").dispatch("input");
  assert.equal(controller.get().lighting.key_power, 900);
  assert.equal(JSON.parse(values.get("upgrade4k.materialStudio.renderSettings.v1.wood_product_v1")).lighting.key_power, 900);

  elements.get("renderExposure").value = "-0.5";
  elements.get("renderExposure").dispatch("input");
  assert.equal(controller.get().color_management.exposure, -0.5);

  controller.setPreset("wood_corner", false);
  assert.equal(controller.get().lighting.key_power, 2200);
  controller.setPreset("wood_product_v1", false);
  assert.equal(controller.get().lighting.key_power, 900);
  assert.equal(controller.get().color_management.exposure, -0.5);

  elements.get("renderKeyPower").value = "3001";
  elements.get("renderKeyPower").dispatch("change");
  assert.match(elements.get("renderSettingsError").textContent, /3000/);
  assert.equal(notifications.at(-1).lighting.key_power, 900);

  elements.get("btnResetRenderSettings").dispatch("click");
  assert.equal(controller.get().lighting.key_power, 700);
  assert.equal(controller.get().color_management.exposure, 0);
  assert.deepEqual(Array.from(controller.get().lighting.key_color), [1, 1, 1]);
});
