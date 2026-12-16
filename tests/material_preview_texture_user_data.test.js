const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const runtimeRoot = process.env.UPGRADE4K_TEST_ROOT || path.join(__dirname, "..", "Upgrade4K_Portable");
const source = fs.readFileSync(path.join(runtimeRoot, "app", "static", "app.js"), "utf8");
const functionMatch = source.match(/function syncWoodCornerRoomMaterials\s*\([^)]*\)\s*\{/);
const functionStart = functionMatch ? functionMatch.index : -1;
assert.notEqual(functionStart, -1, "material preview synchronization function must exist");

const bodyStart = source.indexOf("{", functionStart);
let depth = 0;
let functionEnd = -1;
for (let index = bodyStart; index < source.length; index += 1) {
  if (source[index] === "{") depth += 1;
  if (source[index] === "}") depth -= 1;
  if (depth === 0) {
    functionEnd = index + 1;
    break;
  }
}
assert.notEqual(functionEnd, -1, "material preview synchronization function must be complete");

function makeTextureClone() {
  return {
    repeat: { set() {} },
    center: { set() {} },
    needsUpdate: false,
  };
}

const material = () => ({
  color: { setScalar() {} },
  normalScale: { set() {} },
  bumpScale: 0,
});
const floorMaterial = material();
const wallMaterial = material();
const context = {
  mat3dSceneState: {
    woodCornerFloorMaterial: floorMaterial,
    woodCornerWallMaterial: wallMaterial,
    params: {
      textureScale: 1,
      tilingU: 1,
      tilingV: 1,
      rotation: 0,
      level: 1,
      roughness: 0.5,
      bumpAmount: 0.2,
      metalness: 0,
      ior: 1.52,
      transmission: 0,
    },
    currentTexture: { clone: makeTextureClone },
    currentBumpMap: null,
    currentNormalMap: null,
    currentNoiseMap: null,
    sceneSpec: { room: {} },
  },
  studioMatState: {
    activeIdx: 0,
    materials: [{ params: {} }],
    sharedBump: null,
  },
  materialBumpDistanceMeters: () => 0.0008,
  resolveMaterialMapUV: () => null,
  THREE: { RepeatWrapping: 1000 },
};

vm.runInNewContext(`${source.slice(functionStart, functionEnd)}\nsyncWoodCornerRoomMaterials();`, context);

for (const [surface, targetMaterial] of [["floor", floorMaterial], ["wall", wallMaterial]]) {
  const texture = targetMaterial.map;
  assert.ok(texture, `${surface} must receive a cloned base-color texture`);
  assert.equal(typeof texture.userData?.studioSignature, "string", `${surface} clone must safely store its texture signature`);
  assert.equal(targetMaterial.bumpScale, 0.00016, `${surface} bump uses the shared distance helper`);
}

console.log("Preview synchronization supports texture clones without preinitialized userData.");
