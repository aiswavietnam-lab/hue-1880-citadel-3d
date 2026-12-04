/**
 * Bộ mở rộng Đồ họa Thời gian thực UE5 WebGL2 (Mũi B - Chu kỳ 3)
 * - Chi tiết vi mô cận cảnh (Micro-Relief gạch vồ, đá Thanh, mạch vữa, men lưu ly & ánh kim thếp vàng)
 * - Tụ quang khúc xạ dưới đáy nước nông (Water Caustics) & Sương mù phân tầng buổi sớm trên Sông Hương
 * - Điều chỉnh Near-Plane động ở góc nhìn chim bay để tăng độ chính xác Depth Buffer, triệt tiêu Z-fighting tầm xa
 */

export const MASONRY_MICRO_RELIEF_GLSL = /* glsl */ `
    float microDist = length(cameraPosition - vHueWPos);
    float microMask = (1.0 - smoothstep(4.5, 28.0, microDist)) * step(0.55, uUe5Quality);
    if (microMask > 0.01) {
      float brickCourse = abs(fract(vHueWPos.y * 7.8) - 0.5);
      float courseIdx = floor(vHueWPos.y * 7.8);
      float brickRun = abs(fract((vHueWPos.x + vHueWPos.z) * 3.1 + mod(courseIdx, 2.0) * 0.5) - 0.5);
      float mortarWall = (1.0 - smoothstep(0.41, 0.48, max(brickCourse, brickRun))) * wallFactor;

      float paverX = abs(fract(vHueWPos.x * 2.15) - 0.5);
      float paverZ = abs(fract(vHueWPos.z * 2.15) - 0.5);
      float mortarFloor = (1.0 - smoothstep(0.455, 0.495, max(paverX, paverZ))) * smoothstep(0.80, 0.96, absNy);

      float grainA = hueValueNoise(vHueWPos.xz * 14.5 + vHueWPos.y * 9.5);
      float grainB = hueValueNoise(vHueWPos.xz * 29.0 - vHueWPos.y * 17.0);
      float microHeight = (grainA * 0.65 + grainB * 0.35 - 0.5);
      float jointDarken = max(mortarWall * 0.14, mortarFloor * 0.18) * microMask;

      diffuseColor.rgb *= (1.0 - jointDarken + microHeight * 0.055 * microMask);
      roughnessFactor = clamp(roughnessFactor + max(mortarWall, mortarFloor) * 0.12 * microMask - microHeight * 0.04 * microMask, 0.08, 1.0);
    }
`;

export const MASONRY_MICRO_NORMAL_GLSL = /* glsl */ `
    vec3 wnN = normalize(vHueWNorm);
    float absNyN = abs(wnN.y);
    float wallFactorN = smoothstep(0.76, 0.32, absNyN);
    float microDistN = length(cameraPosition - vHueWPos);
    float microMaskN = (1.0 - smoothstep(4.5, 28.0, microDistN)) * step(0.55, uUe5Quality);
    if (microMaskN > 0.01) {
      float grainAN = hueValueNoise(vHueWPos.xz * 14.5 + vHueWPos.y * 9.5);
      float grainBN = hueValueNoise(vHueWPos.xz * 29.0 - vHueWPos.y * 17.0);
      vec2 gradStepN = vec2(grainAN - 0.5, grainBN - 0.5) * (0.048 * microMaskN);
      vec3 worldPerturbN = vec3(gradStepN.x, 0.0, gradStepN.y) * absNyN + vec3(gradStepN.x, gradStepN.y, gradStepN.x) * wallFactorN * 0.55;
      normal = normalize(normal + mat3(viewMatrix) * worldPerturbN);
    }
`;

export const LACQUER_MICRO_RELIEF_GLSL = /* glsl */ `
    float microDist = length(cameraPosition - vHueWPos);
    float microMask = (1.0 - smoothstep(4.5, 24.0, microDist)) * step(0.55, uUe5Quality);
    if (microMask > 0.01) {
      float ribWave = sin((vHueWPos.x + vHueWPos.z) * 26.0 + vHueWPos.y * 6.0);
      float roofSlope = smoothstep(0.25, 0.85, abs(wn.y)) * (1.0 - smoothstep(0.95, 0.999, abs(wn.y)));
      float lacquerGrain = hueValueNoise(vHueWPos.xz * 11.0 + vHueWPos.y * 18.0) - 0.5;
      float tileCrown = clamp(0.5 + 0.5 * ribWave, 0.0, 1.0) * roofSlope;
      diffuseColor.rgb *= (1.0 + (tileCrown * 0.05 + lacquerGrain * 0.04) * microMask);
      roughnessFactor = clamp(
        roughnessFactor * mix(1.0, 0.84, tileCrown * microMask) + (1.0 - tileCrown) * roofSlope * 0.06 * microMask,
        0.05,
        1.0
      );
      if (metalness > 0.35) {
        diffuseColor.rgb *= mix(1.0, 1.06, microMask * (0.5 + lacquerGrain));
      }
    }
`;

export const WATER_CAUSTICS_GLSL = /* glsl */ `
  float caustMask = shallows * distanceFade * clamp(hueSkySunDir.y * 3.0 + 0.12, 0.0, 1.0) * step(0.5, hueDetail);
  if (caustMask > 0.005) {
    vec2 cp1 = vHueAirPos.xz * 0.85 + vec2(hueWaterTime * 0.18, -hueWaterTime * 0.13);
    vec2 cp2 = vHueAirPos.xz * 1.32 + vec2(-hueWaterTime * 0.15, hueWaterTime * 0.21);
    float c1 = abs(sin(cp1.x + sin(cp1.y * 1.4)) * cos(cp1.y - cos(cp1.x * 1.2)));
    float c2 = abs(sin(cp2.x * 1.1 - cos(cp2.y)) * cos(cp2.y * 1.3 + sin(cp2.x)));
    float causticNet = pow(clamp(1.0 - min(c1, c2) * 1.65, 0.0, 1.0), 4.2);
    outgoingLight += hueSkySunColor * (causticNet * caustMask * 0.16);
  }
`;

export const LAYERED_MIST_GLSL = /* glsl */ `
        float lowBandMist = exp(-max(vHueAirPos.y + 0.25, 0.0) * 0.42) * smoothstep(0.00055, 0.0018, hueMist.x);
        float mistWave = 0.78 + 0.22 * sin(vHueAirPos.x * 0.018 + hueWaterTime * 0.12) * cos(vHueAirPos.z * 0.021 - hueWaterTime * 0.09);
        tau += lowBandMist * mistWave * clamp(length(vViewPosition) * 0.0011, 0.0, 0.42);
`;

/**
 * Điều chỉnh camera.near động khi bay cao (bird mode) để tăng độ chính xác Depth Buffer và triệt tiêu sọc Z-fighting tầm xa.
 */
export function updateDynamicNearPlane(camera, controlsTarget, cameraMode, isQaMode, onProjectionChanged) {
  if (!camera || isQaMode || cameraMode !== "bird") return false;
  const targetY = controlsTarget ? controlsTarget.y : 0;
  const distToTarget = controlsTarget ? camera.position.distanceTo(controlsTarget) : Math.abs(camera.position.y);
  const altAboveTarget = Math.max(camera.position.y - targetY, 0);
  const effectiveSpan = Math.min(distToTarget, altAboveTarget * 1.4);

  let targetNear = 0.25;
  if (effectiveSpan > 48) {
    targetNear = Math.min(3.0, Math.max(0.35, effectiveSpan * 0.012));
  }

  if (Math.abs(camera.near - targetNear) > 0.08) {
    camera.near = targetNear;
    camera.updateProjectionMatrix();
    if (typeof onProjectionChanged === "function") {
      onProjectionChanged();
    }
    return true;
  }
  return false;
}
