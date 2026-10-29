const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { fitSceneCamera } = require("../app/static/studio/material-camera-framing.js");
const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/static/studio/scene-presets.json"), "utf8"));

function subtract(a, b) { return a.map((value, index) => value - b[index]); }
function dot(a, b) { return a.reduce((sum, value, index) => sum + value * b[index], 0); }
function normalize(a) {
  const length = Math.sqrt(dot(a, a));
  return a.map(value => value / length);
}
function cross(a, b) {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

test("preset camera framing keeps both material models inside common output aspects", () => {
  for (const presetId of ["wood_corner", "studio"]) {
    const scene = manifest.presets[presetId];
    const frame = scene.camera.aspect_fit;
    const focus = frame.focus === "sphere"
      ? scene.sphere
      : { position: frame.position, radius: frame.radius };
    for (const aspect of [1, 4 / 3, 16 / 9, 9 / 16]) {
      const camera = fitSceneCamera(scene.camera, scene.sphere, aspect);
      const forward = normalize(subtract(camera.target, camera.position));
      const right = normalize(cross(forward, [0, 1, 0]));
      const up = normalize(cross(right, forward));
      const toFocus = subtract(focus.position, camera.position);
      const depth = dot(toFocus, forward);
      const tanVertical = Math.tan(camera.fov * Math.PI / 360);
      const tangentRadius = focus.radius / Math.sqrt(depth * depth - focus.radius ** 2);
      const centerX = dot(toFocus, right) / depth / (tanVertical * aspect);
      const centerY = dot(toFocus, up) / depth / tanVertical;
      const extentX = tangentRadius / (tanVertical * aspect);
      const extentY = tangentRadius / tanVertical;

      assert.ok(Math.abs(centerX) + extentX <= 0.92, `${presetId} horizontal crop at ${aspect}`);
      assert.ok(Math.abs(centerY) + extentY <= 0.92, `${presetId} vertical crop at ${aspect}`);
    }
  }
});

test("camera framing leaves unrelated presets and missing framing rules untouched", () => {
  const camera = { position: [1, 2, 3], target: [0, 1, 0], fov: 35 };
  assert.deepEqual(fitSceneCamera(camera, { position: [0, 1, 0], radius: 0.5 }, 9 / 16), camera);
});
