(function installMaterialRenderSettings(root) {
  const STORAGE_PREFIX = "upgrade4k.materialStudio.renderSettings.v1.";
  const COLOR_FIELDS = [
    ["key_color", "renderKeyColor"],
    ["fill_color", "renderFillColor"],
    ["rim_color", "renderRimColor"],
    ["world_color", "renderWorldColor"],
  ];
  const NUMBER_FIELDS = [
    ["key_power", "renderKeyPower", 0, 3000],
    ["key_size", "renderKeySize", 0.2, 12],
    ["fill_power", "renderFillPower", 0, 1000],
    ["fill_size", "renderFillSize", 0.2, 12],
    ["rim_power", "renderRimPower", 0, 1000],
    ["rim_size", "renderRimSize", 0.2, 12],
    ["world_strength", "renderWorldStrength", 0, 1.5],
    ["angle_degrees", "renderLightAngle", 0, 360],
  ];
  let manifest = null;
  let presetId = null;
  let defaults = null;
  let current = null;
  let onChange = () => {};
  const editedColorIds = new Set();

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function expandPreset(id) {
    const selected = manifest && manifest.presets && manifest.presets[id];
    if (!selected) throw new Error("Preset cảnh render không hợp lệ.");
    if (!selected.extends) return clone(selected);
    const result = expandPreset(selected.extends);
    for (const [key, value] of Object.entries(selected)) {
      if (key === "extends") continue;
      if (value && typeof value === "object" && !Array.isArray(value) && result[key] && typeof result[key] === "object") {
        result[key] = { ...result[key], ...clone(value) };
      } else {
        result[key] = clone(value);
      }
    }
    return result;
  }

  function srgbChannelToLinear(value) {
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  }

  function linearChannelToSrgb(value) {
    const channel = Math.max(0, Math.min(1, Number(value) || 0));
    return channel <= 0.0031308 ? channel * 12.92 : 1.055 * channel ** (1 / 2.4) - 0.055;
  }

  function colorToHex(color) {
    return "#" + color.map(channel => Math.round(linearChannelToSrgb(channel) * 255).toString(16).padStart(2, "0")).join("");
  }

  function hexToColor(hex) {
    const match = /^#([0-9a-f]{6})$/i.exec(String(hex || ""));
    if (!match) throw new Error("Màu ánh sáng không hợp lệ.");
    const values = [0, 2, 4].map(offset => parseInt(match[1].slice(offset, offset + 2), 16) / 255);
    return values.map(srgbChannelToLinear);
  }

  function presetDefaults(id) {
    const scene = expandPreset(id);
    const lights = scene.lights || {};
    const colorDefaults = id === "wood_product_v1"
      ? { key_color: [1, 1, 1], fill_color: [1, 1, 1], rim_color: [1, 1, 1] }
      : { key_color: [1, 0.83, 0.68], fill_color: [0.78, 0.86, 1], rim_color: [1, 0.9, 0.78] };
    return {
      schema_version: 1,
      lighting: {
        key_power: Number(lights.key_power === undefined ? 1100 : lights.key_power),
        key_size: Number(lights.key_size === undefined ? 3 : lights.key_size),
        key_color: clone(lights.key_color || colorDefaults.key_color),
        fill_power: Number(lights.fill_power === undefined ? 450 : lights.fill_power),
        fill_size: Number(lights.fill_size === undefined ? 2.8 : lights.fill_size),
        fill_color: clone(lights.fill_color || colorDefaults.fill_color),
        rim_power: Number(lights.rim_power === undefined ? 700 : lights.rim_power),
        rim_size: Number(lights.rim_size === undefined ? 2 : lights.rim_size),
        rim_color: clone(lights.rim_color || colorDefaults.rim_color),
        world_color: clone(lights.world_color || [0.32, 0.34, 0.38]),
        world_strength: Number(lights.world_strength === undefined ? 0.28 : lights.world_strength),
        angle_degrees: Number(lights.reference_angle_degrees === undefined ? 75 : lights.reference_angle_degrees),
      },
      color_management: {
        view_transform: scene.color_management && scene.color_management.view_transform || "AgX",
        look: scene.color_management && scene.color_management.look || "AgX - Medium High Contrast",
        exposure: Number(scene.color_management && scene.color_management.exposure !== undefined ? scene.color_management.exposure : 0),
      },
      room_uv: {
        repeat_u: Number(scene.room && scene.room.room_repeat_u !== undefined ? scene.room.room_repeat_u : 5),
        repeat_v: Number(scene.room && scene.room.room_repeat_v !== undefined ? scene.room.room_repeat_v : 3),
      },
    };
  }

  function readControls() {
    if (!current) throw new Error("Chưa nạp thiết lập render.");
    const result = clone(current);
    for (const [key, id, minimum, maximum] of NUMBER_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      const value = element ? Number(element.value) : Number(result.lighting[key]);
      if (!Number.isFinite(value) || value < minimum || value > maximum) {
        throw new Error(key + " phải nằm trong khoảng " + minimum + "–" + maximum + ".");
      }
      result.lighting[key] = value;
    }
    for (const [key, id] of COLOR_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      if (element && element.value && editedColorIds.has(id)) result.lighting[key] = hexToColor(element.value);
    }
    for (const [key, id] of [["repeat_u", "renderRoomRepeatU"], ["repeat_v", "renderRoomRepeatV"]]) {
      const element = root.document && root.document.getElementById(id);
      const value = element ? Number(element.value) : Number(result.room_uv[key]);
      if (!Number.isFinite(value) || value < 0.1 || value > 12) {
        throw new Error(key + " phải nằm trong khoảng 0.1–12.");
      }
      result.room_uv[key] = value;
    }
    const exposureElement = root.document && root.document.getElementById("renderExposure");
    const exposure = Number(exposureElement ? exposureElement.value : result.color_management.exposure);
    if (!Number.isFinite(exposure) || exposure < -3 || exposure > 3) {
      throw new Error("Exposure phải nằm trong khoảng -3–3 EV.");
    }
    result.color_management.exposure = exposure;
    const view = root.document && root.document.getElementById("renderViewTransform");
    const look = root.document && root.document.getElementById("renderLook");
    result.color_management.view_transform = view && view.value || result.color_management.view_transform;
    result.color_management.look = look && look.value || result.color_management.look;
    if (result.color_management.view_transform === "Standard") result.color_management.look = "None";
    return result;
  }

  function writeControls(value) {
    current = clone(value);
    editedColorIds.clear();
    for (const [key, id] of NUMBER_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      if (element) element.value = String(current.lighting[key]);
    }
    for (const [key, id] of COLOR_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      if (element) element.value = colorToHex(current.lighting[key]);
    }
    for (const [key, id] of [["repeat_u", "renderRoomRepeatU"], ["repeat_v", "renderRoomRepeatV"]]) {
      const element = root.document && root.document.getElementById(id);
      if (element) element.value = String(current.room_uv[key]);
    }
    const exposure = root.document && root.document.getElementById("renderExposure");
    if (exposure) exposure.value = String(current.color_management.exposure);
    const view = root.document && root.document.getElementById("renderViewTransform");
    if (view) view.value = current.color_management.view_transform;
    const look = root.document && root.document.getElementById("renderLook");
    if (look) {
      look.disabled = current.color_management.view_transform === "Standard";
      look.value = current.color_management.look;
    }
  }

  function saveAndNotify() {
    try {
      current = readControls();
      if (root.localStorage) root.localStorage.setItem(STORAGE_PREFIX + presetId, JSON.stringify(current));
      const status = root.document && root.document.getElementById("renderSettingsError");
      if (status) status.textContent = "";
      onChange(clone(current));
    } catch (error) {
      const status = root.document && root.document.getElementById("renderSettingsError");
      if (status) status.textContent = error.message || "Thông số render không hợp lệ.";
    }
  }

  function configure(nextManifest, nextPresetId) {
    manifest = nextManifest;
    return setPreset(nextPresetId, false);
  }

  function setPreset(nextPresetId, notify) {
    presetId = nextPresetId;
    defaults = presetDefaults(presetId);
    let stored = null;
    try {
      stored = JSON.parse(root.localStorage && root.localStorage.getItem(STORAGE_PREFIX + presetId) || "null");
    } catch (_) {}
    if (presetId === "wood_reference_v1" && stored && typeof stored === "object") {
      stored = clone(stored);
      const legacyLighting = { key_power: 400, key_size: 3.5, fill_power: 85, world_strength: 0.15 };
      if (stored.lighting && typeof stored.lighting === "object") {
        for (const [key, oldValue] of Object.entries(legacyLighting)) {
          if (Number(stored.lighting[key]) === oldValue) stored.lighting[key] = defaults.lighting[key];
        }
        if (Number(stored.lighting.world_strength) === 0.07) {
          stored.lighting.world_strength = defaults.lighting.world_strength;
        }
        if (Number(stored.lighting.key_size) === 4.0) {
          stored.lighting.key_size = defaults.lighting.key_size;
        }
      }
      const color = stored.color_management;
      if (color && color.view_transform === "AgX" && color.look === "AgX - Medium High Contrast" && Number(color.exposure) === 0) {
        stored.color_management = clone(defaults.color_management);
      }
    }
    const value = stored && typeof stored === "object" ? {
      ...clone(defaults), ...stored,
      lighting: { ...defaults.lighting, ...(stored.lighting || {}) },
      color_management: { ...defaults.color_management, ...(stored.color_management || {}) },
      room_uv: { ...defaults.room_uv, ...(stored.room_uv || {}) },
    } : defaults;
    writeControls(value);
    if (notify !== false) saveAndNotify();
    return clone(current);
  }

  function applyEnvironmentPalette(environmentId) {
    if (!current) return;
    const palettes = {
      window_sun: { key_color: [1, 0.83, 0.68], fill_color: [0.78, 0.86, 1], rim_color: [1, 0.9, 0.78] },
      softbox_clean: { key_color: [1, 1, 1], fill_color: [0.82, 0.9, 1], rim_color: [1, 1, 1] },
      dark_luxury: { key_color: [0.72, 0.78, 1], fill_color: [0.55, 0.68, 1], rim_color: [1, 0.62, 0.32] },
    };
    const palette = palettes[environmentId];
    if (!palette) return;
    current.lighting = { ...current.lighting, ...clone(palette) };
    writeControls(current);
    saveAndNotify();
  }

  function bind(callback) {
    onChange = typeof callback === "function" ? callback : () => {};
    for (const [, id] of NUMBER_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      if (element) {
        element.addEventListener("input", saveAndNotify);
        element.addEventListener("change", saveAndNotify);
      }
    }
    for (const [, id] of COLOR_FIELDS) {
      const element = root.document && root.document.getElementById(id);
      if (element) {
        const saveEditedColor = () => {
          editedColorIds.add(id);
          saveAndNotify();
        };
        element.addEventListener("input", saveEditedColor);
        element.addEventListener("change", saveEditedColor);
      }
    }
    for (const id of ["renderRoomRepeatU", "renderRoomRepeatV", "renderExposure", "renderViewTransform", "renderLook"]) {
      const element = root.document && root.document.getElementById(id);
      if (element) {
        element.addEventListener("input", saveAndNotify);
        element.addEventListener("change", saveAndNotify);
      }
    }
    const reset = root.document && root.document.getElementById("btnResetRenderSettings");
    if (reset) reset.addEventListener("click", () => {
      writeControls(defaults);
      saveAndNotify();
    });
    saveAndNotify();
  }

  root.MaterialRenderSettings = {
    configure,
    setPreset,
    get: readControls,
    bind,
    applyEnvironmentPalette,
  };
})(typeof window !== "undefined" ? window : globalThis);
