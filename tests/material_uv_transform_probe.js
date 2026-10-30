const assert = require("node:assert/strict");
const THREE = require("../app/static/libs/three.min.js");
const {
  applyMaterialUvTransform,
  createProductRingGeometry,
  MATERIAL_UV_PRESETS,
} = require("../app/static/studio/material-uv-mapping.js");

const mapped = new THREE.Texture();
const initialTextureVersion = mapped.version;
applyMaterialUvTransform(mapped, {
  tiling_u: 2,
  tiling_v: 0.5,
  rotation: 30,
  texture_scale: 2,
  uv_crop_center_u: 0.3,
  uv_crop_center_v: 0.65,
  uv_crop_size_u: 0.25,
  uv_crop_size_v: 0.4,
}, { repeatU: 5, repeatV: 3, textureScale: 2 });

assert.ok(Math.abs(mapped.repeat.x - 1.25) < 1e-12);
assert.ok(Math.abs(mapped.repeat.y - 0.3) < 1e-12);
assert.deepEqual([mapped.center.x, mapped.center.y], [0.5, 0.5]);
assert.ok(Math.abs(mapped.offset.x + 0.2) < 1e-12);
assert.ok(Math.abs(mapped.offset.y - 0.15) < 1e-12);
assert.ok(Math.abs(mapped.rotation - Math.PI / 6) < 1e-12);
const cosine = Math.cos(Math.PI / 6);
const sine = Math.sin(Math.PI / 6);
const locationU = 0.3 - (cosine * 1.25 * 0.5 - sine * 0.3 * 0.5);
const locationV = 0.65 - (sine * 1.25 * 0.5 + cosine * 0.3 * 0.5);
assert.equal(mapped.matrixAutoUpdate, false);
const testU = 0.25;
const testV = 0.75;
const transformedUv = new THREE.Vector3(testU, testV, 1).applyMatrix3(mapped.matrix);
assert.ok(Math.abs(transformedUv.x - (cosine * 1.25 * testU - sine * 0.3 * testV + locationU)) < 1e-12);
assert.ok(Math.abs(transformedUv.y - (sine * 1.25 * testU + cosine * 0.3 * testV + locationV)) < 1e-12);
assert.equal(mapped.version, initialTextureVersion + 1);

const legacy = new THREE.Texture();
applyMaterialUvTransform(legacy, {}, { repeatU: 1, repeatV: 1, textureScale: 1 });
assert.deepEqual([legacy.repeat.x, legacy.repeat.y], [1, 1]);
assert.deepEqual([legacy.offset.x, legacy.offset.y], [0, 0]);
const identityUv = new THREE.Vector3(0.37, 0.82, 1).applyMatrix3(legacy.matrix);
assert.ok(Math.abs(identityUv.x - 0.37) < 1e-12);
assert.ok(Math.abs(identityUv.y - 0.82) < 1e-12);
assert.equal(legacy.rotation, 0);

const resolved = new THREE.Texture();
applyMaterialUvTransform(resolved, {
  repeat_u: 2,
  repeat_v: 3,
  rotation_degrees: 90,
  crop_center_u: 0.3,
  crop_center_v: 0.65,
  crop_size_u: 0.5,
  crop_size_v: 0.4,
  uv_channel: 1,
});
assert.ok(Math.abs(resolved.repeat.x - 1) < 1e-12);
assert.ok(Math.abs(resolved.repeat.y - 1.2) < 1e-12);
assert.ok(Math.abs(resolved.rotation - Math.PI / 2) < 1e-12);
const resolvedCenter = new THREE.Vector3(0, 0, 1).applyMatrix3(resolved.matrix);
assert.ok(Math.abs(resolvedCenter.x - 0.9) < 1e-12);
assert.ok(Math.abs(resolvedCenter.y - 0.15) < 1e-12);

const productRingGeometry = createProductRingGeometry(THREE, 0.48, 0.16, 4, 8);
const productRingUv = productRingGeometry.attributes.uv;
const productRingPositions = productRingGeometry.attributes.position;
const longitudeSteps = 8;
assert.ok(Math.abs(productRingPositions.getX(0)) < 1e-6);
assert.ok(Math.abs(productRingPositions.getY(0) - 0.16) < 1e-6);
assert.ok(Math.abs(productRingPositions.getZ(0) - Math.sqrt(0.48 ** 2 - 0.16 ** 2)) < 1e-6);
assert.equal(productRingUv.getX(0), 0.5);
assert.ok(Math.abs(productRingUv.getY(0) - Math.acos(0.16 / 0.48) / Math.PI) < 1e-6);
const nextLatitude = longitudeSteps + 1;
assert.ok(Math.abs(productRingUv.getY(nextLatitude) - Math.acos(productRingPositions.getY(nextLatitude) / 0.48) / Math.PI) < 1e-6);
assert.ok(Math.abs(productRingUv.getX(1) - (Math.atan2(productRingPositions.getX(1), productRingPositions.getZ(1)) / (2 * Math.PI) + 0.5)) < 1e-6);
productRingGeometry.computeBoundingBox();
assert.ok(productRingGeometry.boundingBox.min.x < -0.47);
assert.ok(productRingGeometry.boundingBox.min.y < -0.47);
assert.ok(Math.abs(productRingGeometry.boundingBox.max.z - Math.sqrt(0.48 ** 2 - 0.16 ** 2)) < 1e-6);
assert.ok(productRingGeometry.index.count > 0);

assert.deepEqual(MATERIAL_UV_PRESETS.long_grain_21006, {
  tiling_u: 2.5,
  tiling_v: 1,
  rotation: 0,
  uv_crop_center_u: 0.68,
  uv_crop_center_v: 0.56,
  uv_crop_size_u: 0.14,
  uv_crop_size_v: 0.3,
  bump_distance_mm: 0.12,
});

console.log("MATERIAL_UV_TRANSFORM_OK");
