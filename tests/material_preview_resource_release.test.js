const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const runtimeRoot = process.env.UPGRADE4K_TEST_ROOT || path.join(__dirname, "..", "Upgrade4K_Portable");
const appJs = path.join(runtimeRoot, "app", "static", "app.js");
const source = fs.readFileSync(appJs, "utf8");
const functionMatch = source.match(/function releaseMaterialPreviewGpuResources\s*\([^)]*\)\s*\{/);
const functionStart = functionMatch ? functionMatch.index : -1;
assert.notEqual(functionStart, -1, "final rendering must release the interactive path tracer");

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
assert.notEqual(functionEnd, -1, "resource release function must be complete");

const events = [];
const baseTexture = { isTexture: true, dispose: () => events.push("dispose-base") };
const bumpTexture = { isTexture: true, dispose: () => events.push("dispose-bump") };
const envTexture = { isTexture: true, dispose: () => events.push("dispose-env") };
const previewMaterial = { map: baseTexture, bumpMap: bumpTexture, roughness: 0.3, needsUpdate: false };
const scene = {
  environment: envTexture,
  traverse: (callback) => callback({ material: previewMaterial }),
};
const runtimeState = {
  enabled: false,
  pathTracer: { dispose: () => events.push("dispose") },
  pathTracerUpdateTimer: 17,
  pathTracerLightingTimer: 23,
  suspendForFinalRender: false,
};
const context = {
  mat3dSceneState: {
    realtimeEngine: runtimeState,
    scene,
    envTexture,
    envRenderTarget: { dispose: () => events.push("dispose-env-target") },
    currentTexture: baseTexture,
    currentBumpMap: bumpTexture,
    currentNormalMap: null,
    currentNoiseMap: null,
    pathTracerCanvas: { style: { display: "block" } },
    renderer: { domElement: { style: { visibility: "hidden" } } },
  },
  clearTimeout: (timer) => events.push(`clear-${timer}`),
  toggleRealtimeRender: () => { throw new Error("inactive path tracer should not toggle"); },
  console,
};

vm.runInNewContext(`${source.slice(functionStart, functionEnd)}\nreleaseMaterialPreviewGpuResources();`, context);

assert.deepEqual(events, ["clear-17", "clear-23", "dispose", "dispose-base", "dispose-bump", "dispose-env-target"]);
assert.equal(runtimeState.pathTracer, null);
assert.equal(runtimeState.suspendForFinalRender, true);
assert.equal(runtimeState.pathTracerUpdateTimer, null);
assert.equal(runtimeState.pathTracerLightingTimer, null);
assert.equal(context.mat3dSceneState.pathTracerCanvas.style.display, "none");
assert.equal(context.mat3dSceneState.renderer.domElement.style.visibility, "visible");
assert.equal(previewMaterial.map, null);
assert.equal(previewMaterial.bumpMap, null);
assert.equal(scene.environment, null);
assert.equal(context.mat3dSceneState.currentTexture, null);
assert.equal(context.mat3dSceneState.currentBumpMap, null);
assert.ok(events.includes("dispose-base"));
assert.ok(events.includes("dispose-bump"));
assert.ok(events.includes("dispose-env-target"));

const renderMatch = source.match(/async function renderMaterialCycles\s*\([^)]*\)\s*\{/);
const renderStart = renderMatch ? renderMatch.index : -1;
const renderEnd = source.indexOf("\n// Tên cũ được giữ", renderStart);
assert.notEqual(renderStart, -1);
assert.notEqual(renderEnd, -1);
assert.match(source.slice(renderStart, renderEnd), /releaseMaterialPreviewGpuResources\(\)/);
assert.match(source.slice(renderStart, renderEnd), /restoreMaterialPreviewGpuResources\(/);

console.log("Interactive path-tracing and material textures are released before final Cycles rendering and restored after.");
