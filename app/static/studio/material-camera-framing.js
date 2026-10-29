(function initializeMaterialSceneCameraFraming(root) {
  "use strict";

  function dot(a, b) {
    return a.reduce((sum, value, index) => sum + value * b[index], 0);
  }

  function subtract(a, b) {
    return a.map((value, index) => value - b[index]);
  }

  function cross(a, b) {
    return [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0]
    ];
  }

  function normalize(value) {
    const length = Math.sqrt(dot(value, value));
    if (!Number.isFinite(length) || length < 1e-9) return null;
    return value.map(component => component / length);
  }

  function fitSceneCamera(camera, sphere, aspect) {
    const frame = camera?.aspect_fit;
    const focus = frame?.focus === "sphere"
      ? sphere
      : frame?.focus === "model"
        ? { position: frame.position, radius: frame.radius }
        : null;
    if (!frame || !focus || !Array.isArray(camera.position)
      || camera.position.length !== 3 || !Array.isArray(camera.target) || camera.target.length !== 3
      || !Array.isArray(focus.position) || focus.position.length !== 3) {
      return camera;
    }
    const aspectValue = Number(aspect);
    const position = camera.position.map(Number);
    const target = camera.target.map(Number);
    const focusPosition = focus.position.map(Number);
    const radius = Number(focus.radius);
    const fov = Math.max(10, Math.min(100, Number(camera.fov) || 32));
    const framePosition = Array.isArray(frame.screen_position) ? frame.screen_position.map(Number) : [0, 0];
    const margin = Math.max(0, Math.min(0.25, Number(frame.margin ?? 0.08)));
    if (!Number.isFinite(aspectValue) || aspectValue < 0.25 || aspectValue > 4
      || ![...position, ...target, ...focusPosition, radius, ...framePosition, margin].every(Number.isFinite)
      || radius <= 0 || framePosition.length !== 2) {
      return camera;
    }

    const forward = normalize(subtract(target, position));
    if (!forward) return camera;
    const right = normalize(cross(forward, [0, 1, 0]));
    if (!right) return camera;
    const up = normalize(cross(right, forward));
    if (!up) return camera;
    const toFocus = subtract(focusPosition, position);
    const depth = dot(toFocus, forward);
    if (!Number.isFinite(depth) || depth <= radius) return camera;

    const tanVertical = Math.tan(fov * Math.PI / 360);
    const tanHorizontal = tanVertical * aspectValue;
    const tangentRadius = radius / Math.sqrt(depth * depth - radius * radius);
    const maxCenterX = Math.max(0, 1 - margin - tangentRadius / tanHorizontal);
    const maxCenterY = Math.max(0, 1 - margin - tangentRadius / tanVertical);
    const screenX = Math.max(-maxCenterX, Math.min(maxCenterX, framePosition[0]));
    const screenY = Math.max(-maxCenterY, Math.min(maxCenterY, framePosition[1]));
    const availableX = Math.max(1e-6, 1 - margin - Math.abs(screenX));
    const availableY = Math.max(1e-6, 1 - margin - Math.abs(screenY));
    const requiredDepthX = Math.sqrt(radius * radius + (radius / (tanHorizontal * availableX)) ** 2);
    const requiredDepthY = Math.sqrt(radius * radius + (radius / (tanVertical * availableY)) ** 2);
    const fittedDepth = Math.max(depth, requiredDepthX, requiredDepthY);
    const fittedTarget = focusPosition.map((value, index) =>
      value - right[index] * screenX * fittedDepth * tanHorizontal
        - up[index] * screenY * fittedDepth * tanVertical);
    const fittedPosition = fittedTarget.map((value, index) => value - forward[index] * fittedDepth);
    return { ...camera, position: fittedPosition, target: fittedTarget, fov };
  }

  const api = Object.freeze({ fitSceneCamera });
  root.MaterialSceneCameraFraming = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
