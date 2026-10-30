(function installMaterialSurface(root, factory) {
  const api = factory();
  root.MaterialSurfaceState = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis, function createMaterialSurfaceModule() {
  const VERSION = 2;
  const MODES = new Set(["flat", "height", "normal", "combined"]);
  const ROLES = ["base_color", "height", "normal", "noise"];
  const COLOR_SPACES = new Set(["srgb", "linear", "non_color"]);
  const NORMAL_CONVENTIONS = new Set(["unknown", "opengl", "directx"]);

  function interpretation(role, item) {
    const colorSpace = item.color_space || (role === "base_color" ? "srgb" : "non_color");
    if (!COLOR_SPACES.has(colorSpace)) throw new TypeError(`Color space for ${role} is not supported.`);
    let normalConvention = item.normal_convention ?? null;
    if (role === "normal") {
      normalConvention = normalConvention || "unknown";
      if (!NORMAL_CONVENTIONS.has(normalConvention)) throw new TypeError("Normal map convention is not supported.");
    } else if (normalConvention !== null) {
      throw new TypeError("Normal convention only applies to the normal map.");
    }
    return { color_space: colorSpace, normal_convention: normalConvention };
  }

  function number(value, name, fallback, minimum, maximum) {
    const result = value === undefined || value === null ? fallback : Number(value);
    if (!Number.isFinite(result) || result < minimum || result > maximum) {
      throw new TypeError(`${name} must be a finite number between ${minimum} and ${maximum}.`);
    }
    return result;
  }

  function hasPath(asset) {
    return Boolean(asset && typeof asset.path === "string" && asset.path.trim());
  }

  function availableAssets(material, sharedBump) {
    const bump = hasPath(material.bump) ? material.bump : sharedBump;
    const bumpKind = String(bump?.map_kind || "height").toLowerCase();
    const normal = hasPath(material.normal) ? material.normal : null;
    const height = bump && bumpKind !== "normal" ? bump : null;
    const normalSource = normal || (bump && bumpKind === "normal" ? bump : null);
    const normalRole = normal ? "normal" : normalSource ? (normalSource === sharedBump ? "shared_bump" : "bump") : null;
    const heightRole = height ? (height === sharedBump ? "shared_bump" : "bump") : null;
    return {
      base_color: ["base_color", hasPath(material.base_color) ? material.base_color : null],
      height: [heightRole, height],
      normal: [normalRole, normalSource],
      noise: ["noise", hasPath(material.noise) ? material.noise : null],
    };
  }

  function resolveSurface(material, sharedBump = null) {
    if (!material || typeof material !== "object" || Array.isArray(material)) {
      throw new TypeError("Material must be an object.");
    }
    const params = material.params && typeof material.params === "object" ? material.params : {};
    const assets = availableAssets(material, sharedBump);
    const supplied = material.surface;
    let surface;
    if (supplied === undefined || supplied === null) {
      const hasHeight = Boolean(assets.height[1]);
      const hasNormal = Boolean(assets.normal[1]);
      const mode = hasHeight && hasNormal ? "combined" : hasHeight ? "height" : hasNormal ? "normal" : "flat";
      const bumpAmount = number(params.bump, "bump", 0.35, 0, 1);
      surface = {
        schema_version: VERSION,
        mode,
        normal_strength: number(params.normal_strength, "normal_strength", bumpAmount, 0, 1),
        height_amount: number(params.height_amount, "height_amount", bumpAmount, 0, 1),
        height_distance_mm: number(params.bump_distance_mm, "height_distance_mm", 0.8, 0, 2),
        maps: {
          base_color: { enabled: Boolean(assets.base_color[1]), uv: {}, color_space: "srgb" },
          height: { enabled: hasHeight, uv: {}, color_space: "non_color" },
          normal: { enabled: hasNormal, uv: {}, color_space: "non_color", normal_convention: "unknown" },
          noise: { enabled: Boolean(assets.noise[1]), uv: {}, color_space: "non_color" },
        },
      };
    } else {
      if (!supplied || supplied.schema_version !== VERSION || !MODES.has(supplied.mode)) {
        throw new TypeError("Surface schema or map mode is not supported.");
      }
      const settings = supplied.maps || {};
      if (typeof settings !== "object" || Array.isArray(settings) || Object.keys(settings).some(key => !ROLES.includes(key))) {
        throw new TypeError("Surface map settings are invalid.");
      }
      const normalizedMaps = {};
      for (const role of ROLES) {
        const item = settings[role] || {};
        if (!item || typeof item !== "object" || Array.isArray(item) ||
            (item.enabled !== undefined && typeof item.enabled !== "boolean") ||
            (item.uv !== undefined && (!item.uv || typeof item.uv !== "object" || Array.isArray(item.uv)))) {
          throw new TypeError(`Surface settings for ${role} are invalid.`);
        }
        normalizedMaps[role] = {
          enabled: item.enabled ?? null,
          uv: structuredClone(item.uv || {}),
          ...interpretation(role, item),
        };
      }
      surface = {
        schema_version: VERSION,
        mode: supplied.mode,
        normal_strength: number(supplied.normal_strength, "normal_strength", 0.35, 0, 1),
        height_amount: number(supplied.height_amount, "height_amount", 0.35, 0, 1),
        height_distance_mm: number(supplied.height_distance_mm, "height_distance_mm", 0.8, 0, 2),
        maps: normalizedMaps,
      };
    }

    const effectiveMaps = {};
    for (const role of ROLES) {
      const [sourceRole, asset] = assets[role];
      const item = surface.maps[role];
      let requested = item.enabled === null ? Boolean(asset) : item.enabled;
      if (role === "height" && !["height", "combined"].includes(surface.mode)) requested = false;
      if (role === "normal" && !["normal", "combined"].includes(surface.mode)) requested = false;
      const enabled = Boolean(requested && asset);
      effectiveMaps[role] = {
        enabled,
        requested_enabled: Boolean(requested),
        available: Boolean(asset),
        source_role: sourceRole,
        asset: enabled ? asset : null,
        uv: structuredClone(item.uv),
        color_space: item.color_space,
        normal_convention: item.normal_convention,
      };
    }
    return { ...surface, maps: effectiveMaps };
  }

  function serializeSurface(surface) {
    return {
      schema_version: VERSION,
      mode: surface.mode,
      normal_strength: surface.normal_strength,
      height_amount: surface.height_amount,
      height_distance_mm: surface.height_distance_mm,
      maps: Object.fromEntries(ROLES.map(role => [role, {
        enabled: Boolean(surface.maps?.[role]?.requested_enabled ?? surface.maps?.[role]?.enabled),
        uv: structuredClone(surface.maps?.[role]?.uv || {}),
        color_space: surface.maps?.[role]?.color_space || (role === "base_color" ? "srgb" : "non_color"),
        normal_convention: role === "normal" ? (surface.maps?.[role]?.normal_convention || "unknown") : null,
      }])),
    };
  }

  function setMode(material, mode, sharedBump = null) {
    if (!MODES.has(mode)) throw new TypeError("Surface map mode is not supported.");
    const surface = resolveSurface(material, sharedBump);
    const assets = availableAssets(material, sharedBump);
    if ((mode === "height" && !assets.height[1]) || (mode === "normal" && !assets.normal[1]) ||
        (mode === "combined" && (!assets.height[1] || !assets.normal[1]))) {
      throw new TypeError("The selected surface mode needs map inputs that are not available.");
    }
    const maps = {};
    for (const role of ROLES) {
      const enabled = role === "base_color" || role === "noise"
        ? surface.maps[role].enabled
        : mode === "combined" ? Boolean(assets[role][1])
          : mode === role ? Boolean(assets[role][1]) : false;
      maps[role] = {
        enabled,
        uv: structuredClone(surface.maps[role].uv),
        color_space: surface.maps[role].color_space,
        normal_convention: surface.maps[role].normal_convention,
      };
    }
    material.surface = serializeSurface({ ...surface, mode, maps });
    return resolveSurface(material, sharedBump);
  }

  function setStrength(material, field, value, sharedBump = null) {
    if (!["normal_strength", "height_amount"].includes(field)) {
      throw new TypeError("Surface strength field is not supported.");
    }
    const strength = number(value, field, 0.35, 0, 1);
    const surface = resolveSurface(material, sharedBump);
    material.surface = serializeSurface({ ...surface, [field]: strength });
    return resolveSurface(material, sharedBump);
  }

  return { resolveSurface, serializeSurface, setMode, setStrength, modes: Array.from(MODES) };
});
