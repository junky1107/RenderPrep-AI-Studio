(function (root) {
  "use strict";

  function finiteNumber(value, fallback) {
    const number = Number(value);
    return Number.isFinite(number) ? number : fallback;
  }

  function clamp(value, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, value));
  }

  function createProductRingGeometry(three, radius = 0.48, openingRadius = 0.205, latitudeSegments = 128, longitudeSegments = 256) {
    if (!three?.BufferGeometry || !three?.Float32BufferAttribute) {
      throw new TypeError("A Three.js BufferGeometry implementation is required.");
    }
    if (!(radius > 0) || !(openingRadius > 0 && openingRadius < radius)
      || !Number.isInteger(latitudeSegments) || latitudeSegments < 2
      || !Number.isInteger(longitudeSegments) || longitudeSegments < 3) {
      throw new RangeError("Product ring dimensions and segment counts must be positive.");
    }

    const geometry = new three.BufferGeometry();
    const thetaStart = Math.asin(openingRadius / radius);
    const thetaSpan = Math.PI - thetaStart;
    const positions = [];
    const uvs = [];
    const indices = [];
    const rowWidth = longitudeSegments + 1;

    for (let latitudeIndex = 0; latitudeIndex <= latitudeSegments; latitudeIndex++) {
      const theta = thetaStart + thetaSpan * latitudeIndex / latitudeSegments;
      const sinTheta = Math.sin(theta);
      const cosTheta = Math.cos(theta);
      for (let longitudeIndex = 0; longitudeIndex <= longitudeSegments; longitudeIndex++) {
        const phi = Math.PI / 2 + 2 * Math.PI * longitudeIndex / longitudeSegments;
        const x = radius * sinTheta * Math.cos(phi);
        const y = radius * sinTheta * Math.sin(phi);
        const z = radius * cosTheta;
        positions.push(x, y, z);
        // Bitmap V follows vertical meridians; the U seam stays on the hidden back.
        const longitude = longitudeIndex === 0
          ? (theta > Math.PI / 2 ? 0 : 0.5)
          : longitudeIndex === longitudeSegments
            ? (theta > Math.PI / 2 ? 1 : 0.5)
            : Math.atan2(x, z) / (2 * Math.PI) + 0.5;
        uvs.push(longitude, Math.acos(clamp(y / radius, -1, 1)) / Math.PI);
      }
    }

    for (let latitudeIndex = 0; latitudeIndex < latitudeSegments; latitudeIndex++) {
      for (let longitudeIndex = 0; longitudeIndex < longitudeSegments; longitudeIndex++) {
        const a = latitudeIndex * rowWidth + longitudeIndex;
        const b = a + rowWidth;
        const d = a + 1;
        const c = b + 1;
        indices.push(a, b, d, b, c, d);
      }
    }

    geometry.setAttribute("position", new three.Float32BufferAttribute(positions, 3));
    geometry.setAttribute("uv", new three.Float32BufferAttribute(uvs, 2));
    geometry.setIndex(indices);
    geometry.computeVertexNormals();
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();
    return geometry;
  }

  const MATERIAL_UV_PRESETS = Object.freeze({
    long_grain_21006: Object.freeze({
      tiling_u: 2.5,
      tiling_v: 1,
      rotation: 0,
      uv_crop_center_u: 0.68,
      uv_crop_center_v: 0.56,
      uv_crop_size_u: 0.14,
      uv_crop_size_v: 0.3,
      bump_distance_mm: 0.12,
    }),
  });

  function applyMaterialUvTransform(texture, params = {}, basis = {}) {
    if (!texture) return texture;
    const hasResolvedRepeat = Number.isFinite(Number(params.repeat_u)) && Number.isFinite(Number(params.repeat_v));
    const textureScale = clamp(finiteNumber(basis.textureScale ?? params.texture_scale ?? params.textureScale, 1), 1, 3);
    const tilingU = hasResolvedRepeat ? 1 : clamp(finiteNumber(params.tiling_u ?? params.tilingU, 1), 0.1, 12);
    const tilingV = hasResolvedRepeat ? 1 : clamp(finiteNumber(params.tiling_v ?? params.tilingV, 1), 0.1, 12);
    const repeatU = finiteNumber(basis.repeatU, 1);
    const repeatV = finiteNumber(basis.repeatV, 1);
    const cropSizeU = clamp(finiteNumber(params.crop_size_u ?? params.uv_crop_size_u ?? params.uvCropSizeU, 1), 0.05, 1);
    const cropSizeV = clamp(finiteNumber(params.crop_size_v ?? params.uv_crop_size_v ?? params.uvCropSizeV, 1), 0.05, 1);
    const centerU = clamp(
      finiteNumber(params.crop_center_u ?? params.uv_crop_center_u ?? params.uvCropCenterU, 0.5), cropSizeU / 2, 1 - cropSizeU / 2
    );
    const centerV = clamp(
      finiteNumber(params.crop_center_v ?? params.uv_crop_center_v ?? params.uvCropCenterV, 0.5), cropSizeV / 2, 1 - cropSizeV / 2
    );
    const rotation = finiteNumber(params.rotation_degrees ?? params.rotation, 0);
    const scaleU = (hasResolvedRepeat ? Number(params.repeat_u) : repeatU * tilingU / textureScale) * cropSizeU;
    const scaleV = (hasResolvedRepeat ? Number(params.repeat_v) : repeatV * tilingV / textureScale) * cropSizeV;
    const angle = rotation * Math.PI / 180;
    const cosine = Math.cos(angle);
    const sine = Math.sin(angle);
    const locationU = centerU - (cosine * scaleU * 0.5 - sine * scaleV * 0.5);
    const locationV = centerV - (sine * scaleU * 0.5 + cosine * scaleV * 0.5);

    texture.repeat.set(scaleU, scaleV);
    texture.center.set(0.5, 0.5);
    texture.offset.set(centerU - 0.5, centerV - 0.5);
    texture.rotation = angle;
    const uvChannel = Number(params.uv_channel ?? 1);
    if (Number.isInteger(uvChannel) && uvChannel >= 1) {
      if ("channel" in texture && uvChannel === 1) texture.channel = 0;
      else if ("channel" in texture && uvChannel > 1) {
        texture.channel = 0;
        console.warn(`UV channel ${uvChannel} requested, but this preview geometry only guarantees channel 1.`);
      } else if (uvChannel !== 1) {
        console.warn(`UV channel ${uvChannel} is not supported by this preview texture API.`);
      }
    }
    if (texture.matrix?.set) {
      texture.matrix.set(
        cosine * scaleU, -sine * scaleV, locationU,
        sine * scaleU, cosine * scaleV, locationV,
        0, 0, 1
      );
      texture.matrixAutoUpdate = false;
    }
    texture.needsUpdate = true;
    return texture;
  }

  root.applyMaterialUvTransform = applyMaterialUvTransform;
  root.createProductRingGeometry = createProductRingGeometry;
  root.MATERIAL_UV_PRESETS = MATERIAL_UV_PRESETS;
  if (typeof module === "object" && module.exports) {
    module.exports = { applyMaterialUvTransform, createProductRingGeometry, MATERIAL_UV_PRESETS };
  }
})(typeof window !== "undefined" ? window : globalThis);
