/**
 * Bộ mở rộng Đồ họa Thời gian thực UE5 WebGL2 (Mũi B - Chu kỳ 3)
 * - Chi tiết vi mô cận cảnh (Micro-Relief gạch vồ, đá Thanh, mạch vữa, men lưu ly & ánh kim thếp vàng)
 * - Tụ quang khúc xạ dưới đáy nước nông (Water Caustics) & Sương mù phân tầng buổi sớm trên Sông Hương
 * - Điều chỉnh Near-Plane động ở góc nhìn chim bay để tăng độ chính xác Depth Buffer, triệt tiêu Z-fighting tầm xa
 */

export const MASONRY_MICRO_RELIEF_GLSL = /* glsl */ `
    float microDist = length(cameraPosition - vHueWPos);
    float microQual = step(0.55, uUe5Quality);
    float tileVarMask = (1.0 - smoothstep(28.0, 145.0, microDist)) * microQual;
    if (tileVarMask > 0.01) {
      vec2 floorTileId = floor(vHueWPos.xz * 2.15);
      vec2 wallTileId = floor(vec2(vHueWPos.x + vHueWPos.z, vHueWPos.y * 2.2));
      float floorHash = hueHash21(floorTileId);
      float floorToneHash = hueHash21(floorTileId + vec2(37.2, 19.7));
      float wallHash = hueHash21(wallTileId);
      float wallToneHash = hueHash21(wallTileId + vec2(11.4, 53.8));

      float tileFloorW = smoothstep(0.82, 0.96, absNy);
      float tileSurfaceW = max(tileFloorW, wallFactor);
      float tileVal = mix(wallHash, floorHash, tileFloorW);
      float tileWarm = mix(wallToneHash, floorToneHash, tileFloorW) - 0.5;
      float tileShift = (tileVal - 0.5) * 0.17 * tileVarMask * tileSurfaceW;
      vec3 tileHueTint = vec3(1.0 + tileWarm * 0.055, 1.0 + tileWarm * 0.012, 1.0 - tileWarm * 0.045);

      diffuseColor.rgb *= mix(vec3(1.0), tileHueTint * (1.0 + tileShift), tileVarMask * tileSurfaceW);
      roughnessFactor = clamp(roughnessFactor + tileWarm * 0.11 * tileVarMask * tileSurfaceW, 0.08, 1.0);

      // Vệt mòn lối đi trục giữa nhẹ nhàng tự nhiên (Trục Thần Đạo quanh x = 0)
      float axisWander = (hueValueNoise(vec2(vHueWPos.z * 0.085, 3.7)) - 0.5) * 2.1;
      float axisDist = abs(vHueWPos.x + axisWander);
      float axisSpanZ = smoothstep(-260.0, -210.0, vHueWPos.z) * (1.0 - smoothstep(460.0, 540.0, vHueWPos.z));
      float axisBand = (1.0 - smoothstep(1.8, 6.4, axisDist)) * tileFloorW * axisSpanZ;
      float axisPatch = 0.65 + 0.35 * hueValueNoise(vHueWPos.xz * 0.38);
      float axisWear = axisBand * axisPatch * (0.45 + 0.55 * tileVarMask);
      diffuseColor.rgb *= (1.0 + axisWear * 0.042);
      roughnessFactor = clamp(roughnessFactor - axisWear * 0.10, 0.08, 1.0);
    }

    float microMask = (1.0 - smoothstep(10.0, 34.0, microDist)) * microQual;
    if (microMask > 0.01) {
      float brickCourse = abs(fract(vHueWPos.y * 7.8) - 0.5);
      float courseIdx = floor(vHueWPos.y * 7.8);
      float brickRun = abs(fract((vHueWPos.x + vHueWPos.z) * 3.1 + mod(courseIdx, 2.0) * 0.5) - 0.5);
      float mortarWall = smoothstep(0.40, 0.47, max(brickCourse, brickRun)) * wallFactor;

      float paverX = abs(fract(vHueWPos.x * 2.15) - 0.5);
      float paverZ = abs(fract(vHueWPos.z * 2.15) - 0.5);
      float mortarFloor = smoothstep(0.438, 0.484, max(paverX, paverZ)) * smoothstep(0.80, 0.96, absNy);

      float grainA = hueValueNoise(vHueWPos.xz * 14.5 + vHueWPos.y * 9.5);
      float grainB = hueValueNoise(vHueWPos.xz * 29.0 - vHueWPos.y * 17.0);
      float microHeight = (grainA * 0.65 + grainB * 0.35 - 0.5);
      float mortarMask = max(mortarWall, mortarFloor);
      float jointDarken = max(mortarWall * 0.22, mortarFloor * 0.25) * microMask;

      diffuseColor.rgb *= (1.0 - jointDarken + microHeight * (1.0 - mortarMask * 0.6) * 0.06 * microMask);
      roughnessFactor = clamp(
        roughnessFactor + mortarMask * 0.18 * microMask - microHeight * 0.045 * microMask,
        0.08,
        1.0
      );
    }
`;

export const MASONRY_MICRO_NORMAL_GLSL = /* glsl */ `
    vec3 wnN = normalize(vHueWNorm);
    float absNyN = abs(wnN.y);
    float wallFactorN = smoothstep(0.76, 0.32, absNyN);
    float microDistN = length(cameraPosition - vHueWPos);
    float microMaskN = (1.0 - smoothstep(10.0, 34.0, microDistN)) * step(0.55, uUe5Quality);
    if (microMaskN > 0.01) {
      float grainAN = hueValueNoise(vHueWPos.xz * 14.5 + vHueWPos.y * 9.5);
      float grainBN = hueValueNoise(vHueWPos.xz * 29.0 - vHueWPos.y * 17.0);
      vec2 gradStepN = vec2(grainAN - 0.5, grainBN - 0.5) * (0.052 * microMaskN);

      float fxN = fract(vHueWPos.x * 2.15) - 0.5;
      float fzN = fract(vHueWPos.z * 2.15) - 0.5;
      float bevelFloorX = -sign(fxN) * smoothstep(0.435, 0.482, abs(fxN)) * (1.0 - smoothstep(0.482, 0.50, abs(fxN)));
      float bevelFloorZ = -sign(fzN) * smoothstep(0.435, 0.482, abs(fzN)) * (1.0 - smoothstep(0.482, 0.50, abs(fzN)));
      vec3 mortarBevelN = vec3(bevelFloorX, 0.0, bevelFloorZ) * (0.085 * smoothstep(0.80, 0.96, absNyN) * microMaskN);

      vec3 worldPerturbN = vec3(gradStepN.x, 0.0, gradStepN.y) * absNyN
        + vec3(gradStepN.x, gradStepN.y, gradStepN.x) * wallFactorN * 0.58
        + mortarBevelN;
      normal = normalize(normal + mat3(viewMatrix) * worldPerturbN);
    }
    float farFlatMaskN = smoothstep(110.0, 420.0, microDistN) * smoothstep(0.82, 0.96, absNyN);
    if (farFlatMaskN > 0.01) {
      vec3 geoViewN = normalize(mat3(viewMatrix) * wnN);
      normal = normalize(mix(normal, geoViewN, farFlatMaskN * 0.78));
    }
`;

export const LACQUER_MICRO_RELIEF_GLSL = /* glsl */ `
    float microDist = length(cameraPosition - vHueWPos);
    float microQual = step(0.55, uUe5Quality);
    float roofRibMask = (1.0 - smoothstep(26.0, 85.0, microDist)) * microQual;
    float microMask = (1.0 - smoothstep(8.0, 28.0, microDist)) * microQual;
    float lacquerGrain = hueValueNoise(vHueWPos.xz * 11.0 + vHueWPos.y * 18.0) - 0.5;

    if (roofRibMask > 0.01) {
      float useZSlope = step(abs(wn.x), abs(wn.z));
      float roofAcross = mix(vHueWPos.z, vHueWPos.x, useZSlope);
      float ribPhase = roofAcross * 26.0;
      float ribWave = sin(ribPhase);
      float ribGrad = cos(ribPhase);
      float tileJoint = smoothstep(0.82, 0.98, abs(sin(vHueWPos.y * 14.5)));
      float roofSlope = smoothstep(0.25, 0.85, abs(wn.y)) * (1.0 - smoothstep(0.95, 0.999, abs(wn.y)));
      float tileCrown = clamp(0.5 + 0.5 * ribWave, 0.0, 1.0) * roofSlope;
      float tileValley = (1.0 - clamp(0.5 + 0.5 * ribWave, 0.0, 1.0)) * roofSlope;
      float glazeTileHash = hueHash21(floor(vec2(roofAcross * 4.14, vHueWPos.y * 4.6))) - 0.5;

      vec3 glazeSun = normalize(uUe5SunDir);
      float sunLateral = mix(glazeSun.z, glazeSun.x, useZSlope);
      float sunHeightVis = clamp(glazeSun.y * 3.2, 0.0, 1.0);
      float ribDirectionalLit = (-ribGrad * sunLateral) * roofSlope * sunHeightVis;

      diffuseColor.rgb *= (
        1.0
        + tileCrown * 0.075 * roofRibMask
        - tileValley * 0.14 * roofRibMask
        - tileJoint * roofSlope * 0.07 * roofRibMask
        + ribDirectionalLit * 0.11 * roofRibMask
        + glazeTileHash * 0.065 * roofSlope * roofRibMask
        + lacquerGrain * 0.035 * microMask
      );

      roughnessFactor = clamp(
        roughnessFactor * mix(1.0, 0.62, tileCrown * roofRibMask)
        + tileValley * 0.21 * roofRibMask
        + tileJoint * roofSlope * 0.08 * roofRibMask,
        0.05,
        1.0
      );
    }

    // Ánh kim thếp vàng quỳ & sơn son cung đình góc nghiêng (Grazing Fresnel Gold Glint)
    vec3 glintSun = hueSafeNorm(uUe5SunDir, vec3(0.0, 1.0, 0.0));
    vec3 glintView = hueSafeNorm(cameraPosition - vHueWPos, vec3(0.0, 1.0, 0.0));
    float glintNdv = clamp(abs(dot(wn, glintView)), 0.0, 1.0);
    float grazingFresnel = pow(max(1.0 - glintNdv, 1e-4), 3.4);
    float sunWrap = clamp(dot(wn, glintSun) * 0.5 + 0.5, 0.0, 1.0);
    float sunDayVis = smoothstep(-0.08, 0.24, glintSun.y);
    float goldWarmBand = smoothstep(0.75, 0.08, max(glintSun.y, 0.02));
    float glintRange = (1.0 - smoothstep(18.0, 95.0, microDist)) * microQual;

    if (metalness > 0.35 && (microMask > 0.01 || roofRibMask > 0.01 || glintRange > 0.01)) {
      float goldFoilMask = smoothstep(0.76, 0.94, metalness);
      float foilSheetVar = hueValueNoise(vHueWPos.xz * 7.4 + vHueWPos.y * 9.2);
      float foilBeatMicro = (hueValueNoise(vHueWPos.xz * 24.0 + vHueWPos.y * 28.0) - 0.5) * microMask;
      float glintWeight = max(max(microMask, roofRibMask * 0.45), glintRange * 0.72);

      vec3 royalGoldTint = mix(vec3(1.04, 0.99, 0.90), vec3(1.12, 1.00, 0.76), goldFoilMask);
      diffuseColor.rgb *= mix(vec3(1.0), royalGoldTint * (1.0 + (foilSheetVar - 0.5) * 0.09 * microMask + foilBeatMicro * 0.06), glintWeight);

      vec3 imperialGoldGlint = mix(vec3(0.11, 0.075, 0.025), vec3(0.24, 0.165, 0.045), goldFoilMask);
      float glintLobe = grazingFresnel * (0.38 + 0.62 * sunWrap) * (0.35 + 0.65 * sunDayVis) * glintRange;
      diffuseColor.rgb += uUe5SunColor * imperialGoldGlint * (glintLobe + 0.28 * sunWrap * goldWarmBand * glintWeight);

      roughnessFactor = clamp(
        roughnessFactor * mix(1.0, 0.76 - 0.10 * goldFoilMask, grazingFresnel * glintRange) + foilBeatMicro * 0.035,
        0.06,
        1.0
      );
    } else if (metalness <= 0.35 && glintRange > 0.01) {
      // Sơn son cung đình: ánh hổ phách ấm dịu ở góc nhìn nghiêng trên cột và kèo gỗ son
      float isRedLacquer = smoothstep(0.06, 0.24, diffuseColor.r - max(diffuseColor.g, diffuseColor.b)) * (1.0 - smoothstep(0.35, 0.75, abs(wn.y)));
      if (isRedLacquer > 0.01) {
        float lacquerSheen = grazingFresnel * (0.30 + 0.70 * sunWrap) * sunDayVis * isRedLacquer * glintRange;
        diffuseColor.rgb += uUe5SunColor * vec3(0.085, 0.028, 0.008) * lacquerSheen;
        roughnessFactor = clamp(roughnessFactor * mix(1.0, 0.82, grazingFresnel * isRedLacquer * 0.65), 0.06, 1.0);
      }
    }
`;

export const FOLIAGE_MULTI_GUST_GLSL = /* glsl */ `
  float hueCanopyMask = smoothstep(0.55, 5.0, hueWorldRaw.y);
  float hueLotusMask = smoothstep(0.08, 0.45, hueWorldRaw.y) * (1.0 - smoothstep(0.50, 0.90, hueWorldRaw.y)) * 0.28;
  float hueSway = max(hueCanopyMask, hueLotusMask);
  if (hueSway > 0.001) {
    float macroField = sin(hueWorldRaw.x * 0.045 - hueWorldRaw.z * 0.038 + uHueWindTime * 0.72);
    float gustEnv = 0.62 + 0.38 * macroField;
    float wPhase = uHueWindTime * 1.48 + hueWorldRaw.x * 0.24 + hueWorldRaw.z * 0.19;
    float flutter = sin(wPhase * 2.65 + hueWorldRaw.y * 0.85) * 0.016;
    float gust = (sin(wPhase) * 0.056 + cos(wPhase * 1.83 + hueWorldRaw.y * 0.42) * 0.026) * gustEnv + flutter;
    transformed.x += gust * hueSway;
    transformed.z += (gust * 0.74 + cos(wPhase * 1.37) * 0.018 * gustEnv) * hueSway;
  }
`;

export const WATER_CAUSTICS_GLSL = /* glsl */ `
  // Đọc gradient dFdx/dFdy ở luồng thực thi không điều kiện trước mọi nhánh if để triệt tiêu warning X3595
  vec2 caustGradX = dFdx(vHueAirPos.xz);
  vec2 caustGradY = dFdy(vHueAirPos.xz);
  float caustFootprint = max(length(caustGradX), length(caustGradY));
  float caustAa = 1.0 - smoothstep(0.08, 0.36, caustFootprint);

  float caustDist = length(vViewPosition);
  float caustNearFocus = 1.0 - smoothstep(14.0, 68.0, caustDist);
  float caustRange = 1.0 - smoothstep(22.0, 96.0, caustDist);
  float caustSunVis = clamp(hueSkySunDir.y * 3.0 + 0.16, 0.0, 1.0);
  float caustMask = pow(shallows, 1.28) * distanceFade * caustRange * caustSunVis * step(0.5, hueDetail);
  if (caustMask > 0.005) {
    mat2 caustRotA = mat2(0.82, -0.57, 0.57, 0.82);
    mat2 caustRotB = mat2(0.64, 0.77, -0.77, 0.64);
    vec2 caustWp = vHueAirPos.xz + vec2(
      sin(vHueAirPos.z * 0.45 + hueWaterTime * 0.42),
      cos(vHueAirPos.x * 0.41 - hueWaterTime * 0.37)
    ) * 0.28;
    vec2 caustP1 = (caustRotA * caustWp) * 1.48 + vec2(hueWaterTime * 0.24, -hueWaterTime * 0.17);
    vec2 caustP2 = (caustRotB * caustWp) * 2.18 + vec2(-hueWaterTime * 0.19, hueWaterTime * 0.27);
    float caustW1 = abs(sin(caustP1.x + 0.65 * sin(caustP1.y * 1.35)) + cos(caustP1.y - 0.65 * cos(caustP1.x * 1.25)));
    float caustW2 = abs(sin(caustP2.x * 1.12 - 0.6 * cos(caustP2.y * 1.18)) + cos(caustP2.y * 1.24 + 0.6 * sin(caustP2.x * 1.08)));

    float caustWavePulse = 0.78 + 0.22 * (0.5 * swell + 0.5 * ripple);
    float caustSharp = pow(clamp(1.0 - min(caustW1, caustW2) * 0.82, 0.0, 1.0), 2.8) * (0.35 + 0.65 * caustNearFocus) * (0.30 + 0.70 * caustAa);
    float caustGlow = pow(clamp(1.0 - (caustW1 + caustW2) * 0.35, 0.0, 1.0), 1.85) * 0.48;
    float caustShimmer = 0.82 + 0.24 * pow(clamp(0.5 + 0.5 * sin(caustP1.x * 0.72 - caustP2.y * 0.58 + hueWaterTime * 1.15), 0.0, 1.0), 2.0);
    float caustRaw = (caustSharp * 0.68 + caustGlow) * caustWavePulse * caustShimmer;
    float caustNet = caustRaw / (1.0 + caustRaw * 0.42);
    float caustTrans = mix(0.36, 1.0, 1.0 - fresnel) * (1.0 - bankMossRim * 0.45);
    vec3 caustTint = hueSkySunColor * vec3(0.74, 0.95, 0.87);
    outgoingLight += caustTint * (caustNet * caustMask * caustTrans * 0.22);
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
