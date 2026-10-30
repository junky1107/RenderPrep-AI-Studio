import * as THREE from "three";
import { DenoiseMaterial, WebGLPathTracer } from "three-gpu-pathtracer";

const clamp = (value, minimum, maximum, fallback) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? Math.max(minimum, Math.min(maximum, parsed)) : fallback;
};

function makeTextureLoader(renderer) {
  const loader = new THREE.TextureLoader();
  loader.setCrossOrigin("anonymous");
  const maxAnisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());

  return (url, { color = false, scalar = false, scaleU = 1, scaleV = 1 } = {}) => new Promise(resolve => {
    if (!url) {
      resolve(null);
      return;
    }

    loader.load(url, source => {
      let texture = source;
      if (scalar) {
        const width = source.image?.naturalWidth || source.image?.width || 0;
        const height = source.image?.naturalHeight || source.image?.height || 0;
        if (width > 0 && height > 0 && width * height <= 16_777_216) {
          try {
            const canvas = document.createElement("canvas");
            canvas.width = width;
            canvas.height = height;
            const context = canvas.getContext("2d", { willReadFrequently: true });
            context.drawImage(source.image, 0, 0, width, height);
            const pixels = context.getImageData(0, 0, width, height);
            const data = pixels.data;
            for (let i = 0; i < data.length; i += 4) {
              const luminance = Math.round(data[i] * 0.2126 + data[i + 1] * 0.7152 + data[i + 2] * 0.0722);
              data[i] = luminance;
              data[i + 1] = luminance;
              data[i + 2] = luminance;
            }
            context.putImageData(pixels, 0, 0);
            texture = new THREE.CanvasTexture(canvas);
            source.dispose();
          } catch (error) {
            console.warn("Path tracer could not convert a data map to grayscale; using the source map.", error);
          }
        }
      }

      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.RepeatWrapping;
      texture.repeat.set(scaleU, scaleV);
      texture.anisotropy = maxAnisotropy;
      texture.generateMipmaps = true;
      texture.minFilter = THREE.LinearMipmapLinearFilter;
      texture.magFilter = THREE.LinearFilter;
      texture.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace;
      texture.needsUpdate = true;
      resolve(texture);
    }, undefined, error => {
      console.warn("Path tracer texture could not be loaded:", url, error);
      resolve(null);
    });
  });
}

function makeEnvironment(preset) {
  const canvas = document.createElement("canvas");
  canvas.width = 1024;
  canvas.height = 512;
  const ctx = canvas.getContext("2d");
  const palettes = {
    window_sun: ["#8993a0", "#3e4857", "#171d27", "#ffe2bd"],
    softbox_clean: ["#e0e7ee", "#aeb8c5", "#667384", "#ffffff"],
    dark_luxury: ["#3c3440", "#171722", "#080a10", "#ffc58a"]
  };
  const colors = palettes[preset] || palettes.window_sun;
  const gradient = ctx.createLinearGradient(0, 0, 0, canvas.height);
  gradient.addColorStop(0, colors[0]);
  gradient.addColorStop(0.48, colors[1]);
  gradient.addColorStop(1, colors[2]);
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const windowColor = colors[3];
  const windows = preset === "dark_luxury"
    ? [[180, 95, 90, 250, 0.55], [700, 130, 160, 190, 0.42]]
    : [[155, 60, 130, 330, 0.95], [720, 90, 190, 270, 0.72], [480, 45, 70, 210, 0.45]];
  windows.forEach(([x, y, width, height, alpha]) => {
    ctx.globalAlpha = alpha;
    ctx.fillStyle = windowColor;
    ctx.fillRect(x, y, width, height);
  });
  ctx.globalAlpha = 1;

  // three-gpu-pathtracer reads the environment's CPU pixels directly and does
  // not apply the texture's sRGB transfer function before building its HDR map.
  // Decode Canvas 2D's sRGB bytes here, then mark the Float32 DataTexture as
  // linear so Three.js and the path tracer do not decode the values a second time.
  const srgbPixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const pixels = new Float32Array(srgbPixels.length);
  for (let i = 0; i < srgbPixels.length; i += 4) {
    for (let channel = 0; channel < 3; channel += 1) {
      const srgb = srgbPixels[i + channel] / 255;
      pixels[i + channel] = srgb <= 0.04045
        ? srgb / 12.92
        : ((srgb + 0.055) / 1.055) ** 2.4;
    }
    pixels[i + 3] = srgbPixels[i + 3] / 255;
  }
  const texture = new THREE.DataTexture(
    pixels,
    canvas.width,
    canvas.height,
    THREE.RGBAFormat,
    THREE.FloatType
  );
  texture.flipY = true;
  texture.mapping = THREE.EquirectangularReflectionMapping;
  texture.colorSpace = THREE.NoColorSpace;
  texture.needsUpdate = true;
  return texture;
}

function addPreviewFixture(scene, material, modelType, sceneSpec = {}) {
  const room = sceneSpec.room || {};
  const sphereSpec = sceneSpec.sphere || {};
  const floorY = Number(room.floor_y ?? 0.795);
  const radius = Number(sphereSpec.radius ?? 0.48);
  const spherePosition = Array.isArray(sphereSpec.position) ? sphereSpec.position : [0, floorY + radius, 0];
  if (modelType === "box") {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.92, 0.92), material);
    mesh.name = "Material Preview Beveled Box";
    mesh.position.set(0, floorY + 0.46, 0);
    return [mesh];
  }
  if (modelType === "plank") {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.18, 0.78), material);
    mesh.name = "Material Preview Wood Plank";
    mesh.position.set(0, floorY + 0.18, 0);
    return [mesh];
  }

  const sphere = new THREE.Mesh(new THREE.SphereGeometry(radius, 128, 80), material);
  sphere.name = modelType === "shader_ball" ? "Material Preview Shader Ball" : "Material Preview Sphere";
  sphere.position.set(Number(spherePosition[0] || 0), Number(spherePosition[1] ?? floorY + radius), Number(spherePosition[2] || 0));
  const objects = [sphere];
  if (room.support_ring) {
    const torus = new THREE.Mesh(new THREE.TorusGeometry(0.61, 0.095, 32, 160), material);
    torus.name = "Material Preview Wood Support";
    torus.rotation.x = Math.PI / 2;
    torus.position.set(0, floorY + 0.145, 0);
    objects.push(torus);
  }
  return objects;
}

function buildScene(modelType = "sphere", sceneSpec = {}) {
  const room = sceneSpec.room || {};
  const lights = sceneSpec.lights || {};
  const floorY = Number(room.floor_y ?? 0.795);
  const wallZ = Number(room.wall_z ?? -2.2);
  const wallWidth = Number(room.wall_width ?? 10);
  const wallHeight = Number(room.wall_height ?? 5);
  const wallY = Number(room.wall_center_y ?? 2.5);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x101722);
  scene.environment = makeEnvironment("window_sun");
  scene.environmentIntensity = 1.0;

  const material = new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    roughness: 0.3,
    metalness: 0,
    ior: 1.52,
    clearcoat: 0,
    side: THREE.FrontSide
  });
  const roomMaterial = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.62,
    metalness: 0
  });
  const floorMaterial = roomMaterial.clone();
  const neutralMaterial = new THREE.MeshStandardMaterial({
    color: 0x4a5058,
    roughness: 0.7,
    metalness: 0.02
  });

  const fixtureObjects = addPreviewFixture(scene, material, modelType, sceneSpec);
  fixtureObjects.forEach(object => scene.add(object));

  let tabletop = null;
  if (room.table) {
    tabletop = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.045, 1.2), floorMaterial);
    tabletop.name = "Material Studio Table";
    tabletop.position.set(0, floorY + 0.025, 0);
    scene.add(tabletop);
  }

  const floorSize = Number(room.floor_size ?? 14);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(floorSize, floorSize), floorMaterial);
  floor.name = "Material Studio Floor";
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = floorY;
  scene.add(floor);

  const wall = new THREE.Mesh(new THREE.PlaneGeometry(wallWidth, wallHeight), roomMaterial);
  wall.name = "Material Studio Wood Wall";
  wall.position.set(0, wallY, wallZ);
  scene.add(wall);

  let backWall = null;
  if (sceneSpec.preset_id !== "wood_corner") {
    backWall = new THREE.Mesh(new THREE.PlaneGeometry(14, 7), neutralMaterial);
    backWall.name = "Material Studio Neutral Backdrop";
    backWall.position.set(0, 3.5, wallZ - 0.05);
    backWall.material.side = THREE.BackSide;
    scene.add(backWall);
  }

  let baseboard = null;
  if (room.baseboard_height) {
    baseboard = new THREE.Mesh(
      new THREE.BoxGeometry(Number(room.baseboard_width ?? wallWidth), Number(room.baseboard_height), Number(room.baseboard_depth ?? 0.06)),
      roomMaterial
    );
    baseboard.name = "Wood Corner Baseboard";
    baseboard.position.set(0, floorY + Number(room.baseboard_height) / 2, Number(room.baseboard_z ?? wallZ + 0.03));
    scene.add(baseboard);
  }

  const keyLight = new THREE.DirectionalLight(0xffe3c1, 2.6);
  keyLight.name = "Window Key Light";
  keyLight.position.fromArray(lights.key_position || [2.8, 3.8, 2.8]);
  keyLight.target.position.fromArray(lights.key_target || [0, 1.2, 0]);
  scene.add(keyLight, keyLight.target);

  const fillPower = Math.max(0, Number(lights.fill_power ?? 450));
  const fillLight = new THREE.PointLight(0xdce8ff, fillPower * (85 / 450), 12, 2);
  fillLight.name = "Soft Fill Light";
  fillLight.position.fromArray(lights.fill_position || [-2.8, 2.7, 2.2]);
  scene.add(fillLight);

  const rimPower = Math.max(0, Number(lights.rim_power ?? 700));
  const rimLight = new THREE.PointLight(0xffd3a4, rimPower * (105 / 700), 10, 2);
  rimLight.name = "Warm Rim Light";
  rimLight.position.fromArray(lights.rim_position || [-0.6, 3.5, -1.4]);
  scene.add(rimLight);

  return { scene, material, roomMaterial, floorMaterial, fixtureObjects, modelType, sceneSpec, tabletop, floor, wall, baseboard, backWall, keyLight, fillLight, rimLight };
}

function makeCamera(sceneSpec = {}) {
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  const cameraSpec = sceneSpec.camera || {};
  camera.fov = Number(cameraSpec.fov || 32);
  camera.position.fromArray(cameraSpec.position || [0, 1.25, 2.15]);
  camera.lookAt(...(cameraSpec.target || [0, 1.28, 0]));
  camera.updateMatrixWorld(true);
  return camera;
}

function create(canvas, modelType = "sphere", sceneSpec = {}) {
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: false,
    alpha: false,
    powerPreference: "high-performance",
    preserveDrawingBuffer: false
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.setSize(Math.max(1, canvas.clientWidth), Math.max(1, canvas.clientHeight), false);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.AgXToneMapping;
  renderer.toneMappingExposure = 1.0;

  let built = buildScene(modelType, sceneSpec);
  const camera = makeCamera(sceneSpec);
  const pathTracer = new WebGLPathTracer(renderer);
  const maxSamples = 1024;
  const denoiseCheckpoints = [4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, maxSamples];
  const denoiseMaterial = new DenoiseMaterial({ sigma: 2.6, threshold: 0.04, kSigma: 1.0 });
  // Keep this intermediate linear so the path tracer's output material applies ACES and sRGB once.
  denoiseMaterial.fragmentShader = denoiseMaterial.fragmentShader.replace(
    /\s*#include <tonemapping_fragment>\s*#include <colorspace_fragment>/,
    ""
  );
  denoiseMaterial.toneMapped = false;
  denoiseMaterial.needsUpdate = true;
  const denoisedTarget = new THREE.WebGLRenderTarget(1, 1, {
    format: THREE.RGBAFormat,
    type: THREE.HalfFloatType,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    depthBuffer: false,
    stencilBuffer: false
  });
  denoisedTarget.texture.generateMipmaps = false;
  pathTracer.tiles.set(3, 3);
  pathTracer.renderScale = 1.0;
  pathTracer.renderDelay = 80;
  pathTracer.minSamples = 4;
  pathTracer.fadeDuration = 350;
  pathTracer.dynamicLowRes = true;
  pathTracer.lowResScale = 0.25;
  pathTracer.bounces = 8;
  pathTracer.transmissiveBounces = 8;
  pathTracer.setScene(built.scene, camera);
  const renderPathTracerOutput = pathTracer.renderToCanvasCallback;
  let lastDenoisedSamples = 0;
  let denoisingUnavailable = false;
  pathTracer.renderToCanvasCallback = (target, currentRenderer, quad) => {
    const samples = pathTracer.samples;
    if (samples < lastDenoisedSamples) lastDenoisedSamples = 0;
    const nextCheckpoint = denoiseCheckpoints.find(checkpoint => checkpoint > lastDenoisedSamples);
    if (!denoisingUnavailable && nextCheckpoint !== undefined && samples >= nextCheckpoint) {
      const previousMaterial = quad.material;
      const previousTarget = currentRenderer.getRenderTarget();
      const previousAutoClear = currentRenderer.autoClear;
      try {
        const width = Math.max(1, target.width || currentRenderer.domElement.width || 1);
        const height = Math.max(1, target.height || currentRenderer.domElement.height || 1);
        if (denoisedTarget.width !== width || denoisedTarget.height !== height) {
          denoisedTarget.setSize(width, height);
        }
        denoiseMaterial.uniforms.map.value = target.texture;
        denoiseMaterial.uniforms.sigma.value = samples < 64 ? 2.6 : samples < 256 ? 2.0 : 1.2;
        denoiseMaterial.uniforms.threshold.value = samples < 64 ? 0.04 : samples < 256 ? 0.025 : 0.015;
        currentRenderer.setRenderTarget(denoisedTarget);
        currentRenderer.autoClear = true;
        currentRenderer.clear(true, true, true);
        quad.material = denoiseMaterial;
        quad.render(currentRenderer);
        lastDenoisedSamples = samples;
      } catch (error) {
        denoisingUnavailable = true;
        lastDenoisedSamples = 0;
        console.warn("Realtime edge-aware denoising is unavailable; showing accumulated raw samples.", error);
      } finally {
        quad.material = previousMaterial;
        currentRenderer.setRenderTarget(previousTarget);
        currentRenderer.autoClear = previousAutoClear;
      }
    }

    // Keep the latest denoised frame on screen between checkpoints instead of flashing raw noise.
    quad.material.map = lastDenoisedSamples > 0 ? denoisedTarget.texture : target.texture;
    renderPathTracerOutput(target, currentRenderer, quad);
  };

  let disposed = false;
  let activeTextures = [];
  let activeSourceTextures = { base: null, bump: null, normal: null, noise: null };
  let roomTextures = {
    wall: { base: null, bump: null, normal: null, noise: null },
    floor: { base: null, bump: null, normal: null, noise: null }
  };
  let textureKey = "";
  let materialUpdateToken = 0;
  let lastCamera = null;
  let lastMaterialConfig = null;
  const loadTexture = makeTextureLoader(renderer);

  function updateCamera(source) {
    if (disposed || !source?.position || !source?.quaternion) return false;
    camera.position.fromArray(source.position);
    camera.quaternion.fromArray(source.quaternion);
    camera.fov = clamp(source.fov, 10, 100, 32);
    camera.near = clamp(source.near, 0.01, 10, 0.1);
    camera.far = clamp(source.far, 10, 1000, 100);
    camera.aspect = clamp(source.aspect, 0.25, 4, 1);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);

    const signature = [
      ...source.position.map(value => Number(value).toFixed(4)),
      ...source.quaternion.map(value => Number(value).toFixed(4)),
      camera.fov.toFixed(3), camera.aspect.toFixed(3)
    ].join(":");
    if (signature === lastCamera) return false;
    lastCamera = signature;
    pathTracer.pausePathTracing = false;
    pathTracer.setCamera(camera);
    return true;
  }

  async function updateMaterial(config) {
    if (disposed) return [];
    lastMaterialConfig = config;
    const updateToken = ++materialUpdateToken;
    const params = config?.params || {};
    const textureScale = clamp(params.texture_scale, 1, 3, 1);
    const tilingU = clamp(params.tiling_u ?? params.tilingU, 0.1, 12, 1) / textureScale;
    const tilingV = clamp(params.tiling_v ?? params.tilingV, 0.1, 12, 1) / textureScale;
    const bumpKind = config.bumpKind === "normal" ? "normal" : "height";
    const bumpDistanceMm = clamp(params.bump_distance_mm ?? params.bumpDistanceMm, 0, 2, 0.8);
    const noiseTarget = ["refraction", "roughness", "ior", "displacement", "opacity", "none"].includes(params.noise_target)
      ? params.noise_target
      : "refraction";

    const nextTextureKey = JSON.stringify([config.baseColorUrl || "", config.bumpUrl || "", config.normalUrl || "", config.noiseUrl || "", bumpKind]);
    if (nextTextureKey !== textureKey) {
      const [baseTexture, bumpTexture, normalTexture, noiseTexture] = await Promise.all([
        loadTexture(config.baseColorUrl, { color: true, scaleU: tilingU, scaleV: tilingV }),
        loadTexture(config.bumpUrl, { scalar: bumpKind === "height", scaleU: tilingU, scaleV: tilingV }),
        loadTexture(config.normalUrl, { scaleU: tilingU, scaleV: tilingV }),
        loadTexture(config.noiseUrl, { scalar: true, scaleU: tilingU, scaleV: tilingV })
      ]);
      if (disposed || updateToken !== materialUpdateToken) {
        [baseTexture, bumpTexture, normalTexture, noiseTexture].filter(Boolean).forEach(texture => texture.dispose());
        return [];
      }

      activeTextures.forEach(texture => texture.dispose());
      activeSourceTextures = { base: baseTexture, bump: bumpTexture, normal: normalTexture, noise: noiseTexture };
      roomTextures = {
        wall: { base: null, bump: null, normal: null, noise: null },
        floor: { base: null, bump: null, normal: null, noise: null }
      };
      activeTextures = [baseTexture, bumpTexture, normalTexture, noiseTexture].filter(Boolean);
      textureKey = nextTextureKey;
    }

    const baseTexture = activeSourceTextures.base;
    const bumpTexture = activeSourceTextures.bump;
    const normalTexture = activeSourceTextures.normal || (bumpKind === "normal" ? bumpTexture : null);
    const noiseTexture = activeSourceTextures.noise;
    [baseTexture, bumpTexture, normalTexture, noiseTexture].filter(Boolean).forEach(texture => {
      texture.repeat.set(tilingU, tilingV);
      texture.needsUpdate = true;
    });

    const level = clamp(params.level, 0, 1, 1);
    const bumpAmount = clamp(params.bump, 0, 1, 0.35);
    const heightAmount = bumpAmount * clamp(params.height_amount, 0, 1, 1);
    const normalStrength = bumpAmount * clamp(params.normal_strength, 0, 1, 1);
    built.material.color.setScalar(level);
    built.material.map = baseTexture;
    built.material.roughness = clamp(params.roughness, 0, 1, 0.3);
    built.material.ior = clamp(params.ior, 0, 3, 1.52);
    built.material.metalness = clamp(params.metalness, 0, 1, 0);
    built.material.clearcoat = clamp(params.clearcoat, 0, 1, 0);
    built.material.clearcoatRoughness = clamp(params.clearcoat_rough, 0, 1, 0.2);
    built.material.bumpMap = bumpKind === "height" ? bumpTexture : null;
    built.material.bumpScale = bumpKind === "height" ? heightAmount * bumpDistanceMm * 0.001 : 1;
    built.material.normalMap = normalTexture;
    built.material.normalScale.set(normalStrength, normalStrength);
    built.material.transmission = clamp(params.refract_amount, 0, 1, 0);
    built.material.transmissionMap = noiseTarget === "refraction" ? noiseTexture : null;
    built.material.roughnessMap = noiseTarget === "roughness" ? noiseTexture : null;
    built.material.alphaMap = noiseTarget === "opacity" ? noiseTexture : null;
    built.material.opacity = clamp(params.opacity, 0, 1, 1);
    built.material.transparent = built.material.opacity < 1 || noiseTarget === "opacity";
    built.material.displacementMap = null;
    built.material.needsUpdate = true;

    const roomRepeatU = Number(built.sceneSpec.room?.room_repeat_u ?? 5);
    const roomRepeatV = Number(built.sceneSpec.room?.room_repeat_v ?? 3);
    const configureRoomSurface = (surface, textureSet, rotation = 0) => {
      const roomTexture = (key, source) => {
        if (!source) return null;
        if (!textureSet[key]) {
          textureSet[key] = source.clone();
          activeTextures.push(textureSet[key]);
        }
        const texture = textureSet[key];
        texture.repeat.set(roomRepeatU * tilingU, roomRepeatV * tilingV);
        texture.center.set(0.5, 0.5);
        texture.rotation = rotation;
        texture.needsUpdate = true;
        return texture;
      };
      surface.map = roomTexture("base", baseTexture);
      surface.bumpMap = bumpKind === "height" ? roomTexture("bump", bumpTexture) : null;
      surface.bumpScale = heightAmount * bumpDistanceMm * 0.001;
      surface.normalMap = roomTexture("normal", normalTexture);
      surface.normalScale.set(normalStrength, normalStrength);
      surface.roughnessMap = noiseTarget === "roughness" ? roomTexture("noise", noiseTexture) : null;
      surface.color.setScalar(baseTexture ? level : 0.55);
      surface.roughness = clamp(params.roughness, 0, 1, 0.3);
      surface.metalness = clamp(params.metalness, 0, 1, 0);
      surface.needsUpdate = true;
    };
    configureRoomSurface(built.roomMaterial, roomTextures.wall, 0);
    configureRoomSurface(built.floorMaterial, roomTextures.floor, Math.PI / 2);
    pathTracer.updateMaterials();
    pathTracer.pausePathTracing = false;

    const warnings = [];
    if (noiseTexture && noiseTarget === "ior") warnings.push("Map Noise→IOR được giữ trong Corona/Cycles; preview GPU chưa hỗ trợ IOR map theo từng điểm ảnh.");
    if (noiseTexture && noiseTarget === "displacement") warnings.push("Noise → Displacement được giữ cho Cycles/Corona; GPU preview không mô phỏng displacement thật.");
    if (config.model === "legacy") warnings.push("Corona Legacy được quy đổi sang PBR IOR trong preview; Cycles và Corona exporter giữ loại Legacy đã chọn.");
    return warnings;
  }

  function updateLighting(angleDegrees, preset) {
    if (disposed) return;
    const lightSpec = built.sceneSpec.lights || {};
    const referenceAngle = Number(lightSpec.reference_angle_degrees ?? 75);
    const angle = Number.isFinite(Number(angleDegrees)) ? Number(angleDegrees) : referenceAngle;
    const delta = (angle - referenceAngle) * Math.PI / 180;
    const rotateY = position => {
      const [x, y, z] = position;
      const cosine = Math.cos(delta);
      const sine = Math.sin(delta);
      return [x * cosine + z * sine, y, -x * sine + z * cosine];
    };
    built.keyLight.position.fromArray(rotateY(lightSpec.key_position || [2.8, 3.8, 2.8]));
    built.keyLight.target.position.fromArray(rotateY(lightSpec.key_target || [0, 1.2, 0]));
    built.fillLight.position.fromArray(rotateY(lightSpec.fill_position || [-2.8, 2.7, 2.2]));
    built.rimLight.position.fromArray(rotateY(lightSpec.rim_position || [-0.6, 3.5, -1.7]));
    const energy = preset === "dark_luxury" ? 1.2 : preset === "softbox_clean" ? 2.0 : 2.6;
    built.keyLight.intensity = energy;
    const color = preset === "dark_luxury" ? 0xffc58a : preset === "softbox_clean" ? 0xffffff : 0xffe3c1;
    built.keyLight.color.setHex(color);
    built.scene.environment?.dispose();
    built.scene.environment = makeEnvironment(preset);
    pathTracer.updateEnvironment();
    pathTracer.updateLights();
    pathTracer.pausePathTracing = false;
    pathTracer.reset();
  }

  function resize(width, height) {
    if (disposed) return;
    const w = Math.max(1, Math.round(width));
    const h = Math.max(1, Math.round(height));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    lastCamera = null;
    pathTracer.pausePathTracing = false;
    pathTracer.setCamera(camera);
    pathTracer.reset();
  }

  function updateModel(nextModelType) {
    if (disposed || !["sphere", "shader_ball", "box", "plank"].includes(nextModelType) || nextModelType === built.modelType) return;
    built.fixtureObjects.forEach(object => {
      built.scene.remove(object);
      object.geometry?.dispose();
    });
    built.fixtureObjects = addPreviewFixture(built.scene, built.material, nextModelType, built.sceneSpec);
    built.fixtureObjects.forEach(object => built.scene.add(object));
    built.modelType = nextModelType;
    pathTracer.setScene(built.scene, camera);
    pathTracer.updateMaterials();
    pathTracer.pausePathTracing = false;
    pathTracer.reset();
  }

  function updateScenePreset(nextSceneSpec) {
    if (disposed || !nextSceneSpec || !["wood_corner", "studio"].includes(nextSceneSpec.preset_id)) return;
    if (built.sceneSpec?.preset_id === nextSceneSpec.preset_id) return;

    const previous = built;
    const oldRoomTextures = Object.values(roomTextures)
      .flatMap(surface => Object.values(surface))
      .filter(Boolean);
    oldRoomTextures.forEach(texture => {
      texture.dispose();
      const index = activeTextures.indexOf(texture);
      if (index >= 0) activeTextures.splice(index, 1);
    });
    roomTextures = {
      wall: { base: null, bump: null, normal: null, noise: null },
      floor: { base: null, bump: null, normal: null, noise: null }
    };
    previous.scene.traverse(object => {
      if (object.geometry) object.geometry.dispose();
      (Array.isArray(object.material) ? object.material : [object.material])
        .filter(Boolean)
        .forEach(material => material.dispose());
    });

    built = buildScene(previous.modelType, nextSceneSpec);
    pathTracer.setScene(built.scene, camera);
    pathTracer.updateMaterials();
    lastCamera = null;
    if (lastMaterialConfig) void updateMaterial(lastMaterialConfig);
    pathTracer.pausePathTracing = false;
    pathTracer.reset();
  }

  return {
    updateCamera,
    updateMaterial,
    updateModel,
    updateScenePreset,
    updateLighting,
    reset() {
      if (!disposed) {
        pathTracer.pausePathTracing = false;
        pathTracer.reset();
      }
    },
    resize,
    renderSample() {
      if (!disposed && pathTracer.samples < maxSamples) pathTracer.renderSample();
      if (pathTracer.samples >= maxSamples) pathTracer.pausePathTracing = true;
      return pathTracer.samples;
    },
    get targetSamples() {
      return maxSamples;
    },
    get samples() {
      return pathTracer.samples;
    },
    get isCompiling() {
      return pathTracer.isCompiling;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      materialUpdateToken += 1;
      activeTextures.forEach(texture => texture.dispose());
      built.scene.environment?.dispose();
      built.scene.traverse(object => {
        if (object.geometry) object.geometry.dispose();
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        materials.filter(Boolean).forEach(material => material.dispose());
      });
      pathTracer.dispose();
      denoisedTarget.dispose();
      denoiseMaterial.dispose();
      renderer.dispose();
    }
  };
}

export { create };
