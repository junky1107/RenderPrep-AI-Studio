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
  const UV_KEYS = new Set([
    "repeat_u", "repeat_v", "rotation_degrees", "crop_center_u", "crop_center_v",
    "crop_size_u", "crop_size_v", "uv_channel",
  ]);

  function normalizeUv(uv, role) {
    if (Object.keys(uv).some(key => !UV_KEYS.has(key))) throw new TypeError(`UV settings for ${role} contain unsupported fields.`);
    const result = structuredClone(uv);
    const ranges = {
      repeat_u: [0.1, 12], repeat_v: [0.1, 12], rotation_degrees: [-180, 180],
      crop_center_u: [0, 1], crop_center_v: [0, 1], crop_size_u: [0.05, 1], crop_size_v: [0.05, 1],
    };
    for (const [key, [minimum, maximum]] of Object.entries(ranges)) {
      if (Object.hasOwn(result, key)) result[key] = number(result[key], `${role}.${key}`, 1, minimum, maximum);
    }
    if (Object.hasOwn(result, "uv_channel") &&
        (!Number.isInteger(result.uv_channel) || result.uv_channel < 1 || result.uv_channel > 99)) {
      throw new TypeError(`UV channel for ${role} must be an integer from 1 to 99.`);
    }
    return result;
  }

  function globalUv(params) {
    const values = {
      tiling_u: number(params.tiling_u ?? params.tilingU, "tiling_u", 1, 0.1, 12),
      tiling_v: number(params.tiling_v ?? params.tilingV, "tiling_v", 1, 0.1, 12),
      rotation_degrees: number(params.rotation, "rotation", 0, -180, 180),
      crop_center_u: number(params.uv_crop_center_u ?? params.uvCropCenterU, "crop_center_u", 0.5, 0, 1),
      crop_center_v: number(params.uv_crop_center_v ?? params.uvCropCenterV, "crop_center_v", 0.5, 0, 1),
      crop_size_u: number(params.uv_crop_size_u ?? params.uvCropSizeU, "crop_size_u", 1, 0.05, 1),
      crop_size_v: number(params.uv_crop_size_v ?? params.uvCropSizeV, "crop_size_v", 1, 0.05, 1),
      texture_scale: number(params.texture_scale ?? params.textureScale, "texture_scale", 1, 1, 3),
    };
    const channel = params.uv_channel ?? 1;
    if (!Number.isInteger(channel) || channel < 1 || channel > 99) throw new TypeError("UV channel must be an integer from 1 to 99.");
    values.uv_channel = channel;
    return values;
  }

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
    const defaultUv = globalUv(params);
    let surface;
    if (supplied === undefined || supplied === null) {
      const hasHeight = Boolean(assets.height[1]);
      const hasNormal = Boolean(assets.normal[1]);
      const mode = hasHeight && hasNormal ? "combined" : hasHeight ? "height" : hasNormal ? "normal" : "flat";
      surface = {
        schema_version: VERSION,
        mode,
        normal_strength: number(params.normal_strength, "normal_strength", 1, 0, 1),
        height_amount: number(params.height_amount, "height_amount", 1, 0, 1),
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
          uv: normalizeUv(item.uv || {}, role),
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
    return { ...surface, maps: effectiveMaps, default_uv: defaultUv };
  }

  function resolveMapUV(surface, role, geometryRole) {
    if (!ROLES.includes(role)) throw new TypeError(`Map role ${role} is not supported.`);
    const defaults = surface.default_uv || globalUv({});
    const override = surface.maps?.[role]?.uv || {};
    const geometry = surface.geometry_uv_defaults?.[geometryRole] || {};
    if (!geometry || typeof geometry !== "object" || Array.isArray(geometry)) {
      throw new TypeError(`Geometry UV defaults for ${geometryRole} are invalid.`);
    }
    const repeatU = number(override.repeat_u ?? defaults.tiling_u, `${role}.repeat_u`, 1, 0.1, 12);
    const repeatV = number(override.repeat_v ?? defaults.tiling_v, `${role}.repeat_v`, 1, 0.1, 12);
    const geometryRepeatU = number(geometry[`${role}_repeat_u`] ?? geometry.repeat_u, `${geometryRole}.${role}_repeat_u`, 1, 0.1, 1000);
    const geometryRepeatV = number(geometry[`${role}_repeat_v`] ?? geometry.repeat_v, `${geometryRole}.${role}_repeat_v`, 1, 0.1, 1000);
    const rotation = number(override.rotation_degrees ?? defaults.rotation_degrees, `${role}.rotation_degrees`, 0, -180, 180)
      + number(geometry.rotation_degrees, `${geometryRole}.rotation_degrees`, 0, -360, 360);
    const cropCenterU = number(override.crop_center_u ?? defaults.crop_center_u, `${role}.crop_center_u`, 0.5, 0, 1);
    const cropCenterV = number(override.crop_center_v ?? defaults.crop_center_v, `${role}.crop_center_v`, 0.5, 0, 1);
    const cropSizeU = number(override.crop_size_u ?? defaults.crop_size_u, `${role}.crop_size_u`, 1, 0.05, 1);
    const cropSizeV = number(override.crop_size_v ?? defaults.crop_size_v, `${role}.crop_size_v`, 1, 0.05, 1);
    if (cropCenterU < cropSizeU / 2 || cropCenterU > 1 - cropSizeU / 2 ||
        cropCenterV < cropSizeV / 2 || cropCenterV > 1 - cropSizeV / 2) {
      throw new TypeError(`Crop window for ${role} lies outside the map bounds.`);
    }
    const uvChannel = override.uv_channel ?? defaults.uv_channel;
    if (!Number.isInteger(uvChannel) || uvChannel < 1 || uvChannel > 99) throw new TypeError(`UV channel for ${role} is invalid.`);
    return {
      repeat_u: geometryRepeatU * repeatU / defaults.texture_scale,
      repeat_v: geometryRepeatV * repeatV / defaults.texture_scale,
      rotation_degrees: rotation,
      crop_center_u: cropCenterU,
      crop_center_v: cropCenterV,
      crop_size_u: cropSizeU,
      crop_size_v: cropSizeV,
      uv_channel: uvChannel,
    };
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

  return { resolveSurface, resolveMapUV, serializeSurface, setMode, setStrength, modes: Array.from(MODES) };
});
