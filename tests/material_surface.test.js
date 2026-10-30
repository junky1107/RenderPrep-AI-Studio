const assert = require("node:assert/strict");
const test = require("node:test");

const { mergeScannedMaterials } = require("../app/static/studio/material-persistence.js");
const { resolveSurface, resolveMapUV, setMode, setStrength } = require("../app/static/studio/material-surface.js");

test("legacy documents keep combined height and normal maps enabled", () => {
  const surface = resolveSurface({
    id: "21386",
    bump: { path: "height.jpg", map_kind: "height" },
    normal: { path: "normal.png", map_kind: "normal" },
    params: { bump: 0.2, bump_distance_mm: 0.8 },
  });
  assert.equal(surface.mode, "combined");
  assert.equal(surface.maps.height.enabled, true);
  assert.equal(surface.maps.normal.enabled, true);
  assert.equal(surface.normal_strength, 1);
  assert.equal(surface.height_amount, 1);
  assert.equal(surface.maps.base_color.color_space, "srgb");
  assert.equal(surface.maps.normal.color_space, "non_color");
  assert.equal(surface.maps.normal.normal_convention, "unknown");
});

test("a saved height-only choice survives discovery of a normal map", () => {
  const [material] = mergeScannedMaterials(
    [{ id: "21386", bump: { path: "height.jpg" }, normal: { path: "new-normal.png" } }],
    [{
      id: "21386",
      surface: {
        schema_version: 2,
        mode: "height",
        normal_strength: 0.35,
        height_amount: 0.2,
        height_distance_mm: 0.8,
        maps: { height: { enabled: true }, normal: { enabled: false } },
      },
    }],
  );
  assert.equal(material.surface.mode, "height");
  assert.equal(resolveSurface(material).maps.normal.enabled, false);
});

test("fresh materials can resolve a shared bump as part of their initial map set", () => {
  const [material] = mergeScannedMaterials(
    [{ id: "21386", normal: { path: "normal.png" } }],
    [],
    { sharedBump: { path: "shared-height.jpg", map_kind: "height" } },
  );
  const surface = resolveSurface(material, { path: "shared-height.jpg", map_kind: "height" });
  assert.equal(surface.mode, "combined");
  assert.equal(surface.maps.height.source_role, "shared_bump");
});

test("surface map modes and strength values are validated", () => {
  assert.throws(() => resolveSurface({
    id: "bad", surface: { schema_version: 2, mode: "unknown" },
  }));
  assert.throws(() => resolveSurface({
    id: "bad", surface: { schema_version: 2, mode: "flat", normal_strength: Infinity },
  }));
});

test("all map modes reconnect only their selected surface inputs", () => {
  const material = {
    id: "21386",
    bump: { path: "height.jpg", map_kind: "height" },
    normal: { path: "normal.png", map_kind: "normal" },
    params: { bump: 0.26 },
  };
  for (const mode of ["flat", "height", "normal", "combined"]) {
    const surface = setMode(material, mode);
    assert.equal(surface.mode, mode);
    assert.equal(surface.maps.height.enabled, ["height", "combined"].includes(mode));
    assert.equal(surface.maps.normal.enabled, ["normal", "combined"].includes(mode));
  }
});

test("a strength edit is stored synchronously before render snapshot creation", () => {
  const material = {
    id: "21386",
    bump: { path: "height.jpg" },
    normal: { path: "normal.png" },
    params: { bump: 0.26 },
  };
  setStrength(material, "height_amount", 0.26);
  setStrength(material, "height_amount", 0.2);
  const snapshot = JSON.parse(JSON.stringify(material));
  assert.equal(snapshot.surface.height_amount, 0.2);
  assert.equal(resolveSurface(snapshot).height_amount, 0.2);
});

test("an enabled shared map choice survives serialization before asset discovery", () => {
  const saved = {
    id: "21386",
    surface: {
      schema_version: 2,
      mode: "height",
      normal_strength: 0.35,
      height_amount: 0.2,
      height_distance_mm: 0.8,
      maps: { height: { enabled: true } },
    },
    params: {},
  };
  const [material] = mergeScannedMaterials([{ id: "21386", params: {} }], [saved]);
  const surface = resolveSurface(material, { path: "shared-height.jpg", map_kind: "height" });
  assert.equal(material.surface.maps.height.enabled, true);
  assert.equal(surface.maps.height.enabled, true);
});

test("map interpretation and per-map UV settings survive serialization", () => {
  const material = {
    id: "directx",
    normal: { path: "normal.png", map_kind: "normal" },
    surface: {
      schema_version: 2,
      mode: "normal",
      maps: { normal: {
        enabled: true,
        color_space: "non_color",
        normal_convention: "directx",
        uv: { repeat_u: 5, repeat_v: 5 },
      } },
    },
  };
  const resolved = resolveSurface(material);
  assert.equal(resolved.maps.normal.normal_convention, "directx");
  assert.deepEqual(material.surface.maps.normal.uv, { repeat_u: 5, repeat_v: 5 });
});

test("map UV resolution applies inherited globals and explicit map overrides", () => {
  const surface = resolveSurface({
    id: "uv-contract",
    base_color: { path: "wood.jpg" },
    bump: { path: "height.jpg" },
    normal: { path: "normal.png", map_kind: "normal" },
    params: { tiling_u: 1, tiling_v: 1, texture_scale: 1 },
    surface: {
      schema_version: 2,
      mode: "combined",
      maps: {
        height: { enabled: true, uv: {
          repeat_u: 2, repeat_v: 3, rotation_degrees: 90,
          crop_center_u: 0.3, crop_center_v: 0.65,
          crop_size_u: 0.5, crop_size_v: 0.4, uv_channel: 2,
        } },
        normal: { enabled: true, uv: { repeat_u: 5, repeat_v: 5 } },
      },
    },
  });
  assert.deepEqual(resolveMapUV(surface, "base_color", "material"), {
    repeat_u: 1, repeat_v: 1, rotation_degrees: 0,
    crop_center_u: 0.5, crop_center_v: 0.5, crop_size_u: 1, crop_size_v: 1, uv_channel: 1,
  });
  assert.deepEqual(resolveMapUV(surface, "height", "material"), {
    repeat_u: 2, repeat_v: 3, rotation_degrees: 90,
    crop_center_u: 0.3, crop_center_v: 0.65, crop_size_u: 0.5, crop_size_v: 0.4, uv_channel: 2,
  });
  assert.deepEqual(resolveMapUV(surface, "normal", "material").repeat_u, 5);
  const withGeometry = { ...surface, geometry_uv_defaults: {
    room_floor: { repeat_u: 5, repeat_v: 3, rotation_degrees: 90 },
  } };
  assert.deepEqual(resolveMapUV(withGeometry, "height", "room_floor").repeat_u, 10);
  assert.deepEqual(resolveMapUV(withGeometry, "height", "room_floor").rotation_degrees, 180);
});
