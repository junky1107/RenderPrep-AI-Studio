import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";

const projectRoot = new URL("../", import.meta.url);
const entryPath = fileURLToPath(new URL("tools/material_pathtracer_entry.js", projectRoot));

function buildEnvironmentFromSource(imagePixels) {
  const source = readFileSync(entryPath, "utf8");
  const match = source.match(/^function makeEnvironment\(preset\) \{([\s\S]*?)^\}/m);
  assert.ok(match, "makeEnvironment should be present in the path-tracer entry");

  const gradient = { addColorStop() {} };
  const context = {
    createLinearGradient() { return gradient; },
    fillRect() {},
    getImageData() { return { data: imagePixels }; }
  };
  const canvas = { width: 0, height: 0, getContext() { return context; } };
  const document = { createElement() { return canvas; } };
  const THREE = {
    DataTexture: class {
      constructor(data, width, height, format, type) {
        this.image = { data, width, height };
        this.format = format;
        this.type = type;
      }
    },
    RGBAFormat: "rgba",
    UnsignedByteType: "ubyte",
    FloatType: "float",
    EquirectangularReflectionMapping: "equirectangular",
    SRGBColorSpace: "srgb",
    NoColorSpace: "linear"
  };
  const makeEnvironment = new Function(
    "THREE",
    "document",
    `return function makeEnvironment(preset) {${match[1]}\n}`
  )(THREE, document);
  return makeEnvironment("window_sun");
}

test("environment pixels are converted from sRGB to linear before path tracing", () => {
  const texture = buildEnvironmentFromSource(new Uint8ClampedArray([128, 128, 128, 255]));
  const pixels = texture.image.data;
  const expectedLinearMidGray = ((128 / 255 + 0.055) / 1.055) ** 2.4;

  assert.ok(pixels instanceof Float32Array, "environment must retain linear precision");
  assert.ok(Math.abs(pixels[0] - expectedLinearMidGray) < 0.00001);
  assert.equal(texture.colorSpace, "linear", "linearized data must not be decoded as sRGB again");
  assert.equal(texture.type, "float");
});
