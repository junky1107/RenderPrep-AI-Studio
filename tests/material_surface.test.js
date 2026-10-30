const assert = require("node:assert/strict");
const test = require("node:test");

const { mergeScannedMaterials } = require("../app/static/studio/material-persistence.js");
const { resolveSurface, setMode, setStrength } = require("../app/static/studio/material-surface.js");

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
  assert.equal(surface.normal_strength, 0.2);
  assert.equal(surface.height_amount, 0.2);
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
