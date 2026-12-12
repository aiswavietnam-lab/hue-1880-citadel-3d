import * as THREE from "three";
import { chainHueShader } from "./hue_realism_shaders.js";
import { WATER_CAUSTICS_GLSL, LAYERED_MIST_GLSL } from "./hue_ue5_micro_caustics.js";

// Các đại lượng khoảng cách trong mô-đun đều tính bằng mét theo trục Y hướng lên.
const BANK_GLSL = /* glsl */ `
float hueRectEdge(vec2 p, vec2 halfSize) {
  vec2 d = abs(p) - halfSize;
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
}

float hueBoxShore(vec3 p, vec2 center, vec2 halfSize, float waterY) {
  float d2 = abs(hueRectEdge(p.xz - center, halfSize));
  return length(vec2(d2, (p.y - waterY) * 2.1));
}

float hueStoneDistance(vec3 p) {
  float shore = 1000.0;
  // Hồ Thái Dịch (T03: x=[-57.9..57.9], z=[75.1..115.92], y=0.05) và các nhịp trụ cầu Trung Đạo.
  vec2 lake = p.xz - vec2(0.0, 95.51);
  if (abs(lake.x) < 62.0 && abs(lake.y) < 24.0 && abs(p.y - 0.05) < 1.2) {
    shore = abs(hueRectEdge(lake, vec2(57.9, 20.41)));
    float pierZ = min(abs(p.z - 96.5), min(abs(p.z - 86.2), abs(p.z - 107.1)));
    shore = min(shore, abs(length(vec2(abs(p.x) - 5.15, pierZ)) - 0.95));
    shore = length(vec2(shore, (p.y - 0.05) * 2.1));
  }
  // Hai mặt kè Sông Hương (T29 & guide: z=[575..945], y=-2.50), bến Ngự Phu Văn Lâu và bến thuyền T29.
  if (abs(p.x) < 2500.0 && p.z > 555.0 && p.z < 965.0 && abs(p.y + 2.5) < 1.2) {
    float bankD = abs(abs(p.z - 760.0) - 185.0);
    if (abs(p.x) < 32.0 && p.z < 618.0) {
      bankD = min(bankD, abs(hueRectEdge(p.xz - vec2(0.0, 591.45), vec2(22.0, 12.45))));
    }
    if (p.x > 48.0 && p.x < 84.0 && p.z > 638.0 && p.z < 692.0) {
      bankD = min(bankD, abs(hueRectEdge(p.xz - vec2(65.8, 664.55), vec2(9.3, 19.65))));
    }
    shore = min(shore, length(vec2(bankD, (p.y + 2.5) * 2.1)));
  }
  // Dải ven bờ Nam Sông Hương (T30: z=[945.1..1055.0], y=0.23).
  if (abs(p.x) < 985.0 && p.z > 940.0 && p.z < 1062.0 && abs(p.y - 0.23) < 1.1) {
    shore = min(shore, hueBoxShore(p, vec2(0.0, 1000.04), vec2(979.4, 54.96), 0.23));
  }
  // Hào Kim Thủy và Cầu Kim Thủy tại quảng trường Kỳ Đài (T01: z=[374.6..394.92], y=-1.50).
  if (abs(p.x) < 110.0 && p.z > 368.0 && p.z < 402.0 && abs(p.y + 1.5) < 1.2) {
    float moatD = abs(abs(p.z - 384.76) - 10.16);
    if (abs(p.x) < 14.0) {
      moatD = min(moatD, abs(hueRectEdge(p.xz - vec2(0.0, 381.6), vec2(8.45, 8.0))));
    }
    shore = min(shore, length(vec2(moatD, (p.y + 1.5) * 2.1)));
  }
  // Hộ Thành Hào Nam (T28: z=[395.2..412.0], y=-2.15 và các dải hào y=0.06..0.24).
  if (p.x > -1290.0 && p.x < 1430.0 && p.z > 388.0 && p.z < 582.0) {
    if (abs(p.y + 2.15) < 1.1) {
      shore = min(shore, length(vec2(abs(abs(p.z - 403.6) - 8.4), (p.y + 2.15) * 2.1)));
    } else if (abs(p.y - 0.15) < 1.0) {
      shore = min(shore, hueBoxShore(p, vec2(0.0, 408.3), vec2(979.8, 13.2), 0.24));
      shore = min(shore, hueBoxShore(p, vec2(0.0, 567.5), vec2(979.8, 7.4), 0.06));
    }
  }
  // Hào Kim Thủy Đông/Tây, Cung Diên Thọ, Vườn Cơ Hạ & Thiệu Phương (T11, T13, T14, T15, T16, T19, T20, T21).
  if (abs(p.y - 0.18) < 1.1) {
    if (p.x > -312.0 && p.x < -288.0 && p.z > -332.0 && p.z < 182.0)
      shore = min(shore, hueBoxShore(p, vec2(-300.0, -74.54), vec2(2.9, 250.46), 0.17));
    if (p.x > 446.0 && p.x < 494.0 && p.z > -308.0 && p.z < 18.0)
      shore = min(shore, hueBoxShore(p, vec2(470.0, -145.0), vec2(15.9, 154.95), 0.06));
    if (p.x > -302.0 && p.x < -158.0 && p.z > -392.0 && p.z < -266.0)
      shore = min(shore, hueBoxShore(p, vec2(-230.0, -329.75), vec2(64.8, 56.25), 0.18));
    if (p.x > 118.0 && p.x < 162.0 && p.z > -214.0 && p.z < -134.0)
      shore = min(shore, hueBoxShore(p, vec2(139.98, -173.55), vec2(14.38, 33.4), 0.50));
    if (p.x > -72.0 && p.x < 60.0 && p.z > -434.0 && p.z < -386.0) {
      shore = min(shore, hueBoxShore(p, vec2(32.98, -411.0), vec2(19.13, 16.6), 0.28));
      shore = min(shore, hueBoxShore(p, vec2(-23.93, -397.58), vec2(40.58, 5.73), 0.33));
    }
    if (p.x > -298.0 && p.x < -180.0 && p.z > -258.0 && p.z < -144.0)
      shore = min(shore, hueBoxShore(p, vec2(-238.5, -200.71), vec2(52.88, 51.16), 0.60));
    if (p.x > -766.0 && p.x < -472.0 && p.z > -464.0 && p.z < 178.0) {
      shore = min(shore, hueBoxShore(p, vec2(-507.25, 15.5), vec2(26.75, 155.0), 0.05));
      shore = min(shore, hueBoxShore(p, vec2(-623.6, -305.5), vec2(134.9, 151.7), 0.20));
    }
  }
  // Hồ Tịnh Tâm, sông Ngự Hà, Hào Kim Thủy Bắc & Hộ Thành Hào Đông/Tây/Bắc (T22-T27) + T17.
  if (abs(p.y - 0.10) < 1.0 && p.z < -588.0 && p.z > -1530.0) {
    if (p.x > 248.0 && p.x < 558.0 && p.z > -908.0 && p.z < -588.0)
      shore = min(shore, hueBoxShore(p, vec2(402.95, -748.0), vec2(146.75, 152.0), 0.12));
    if (p.x > -748.0 && p.x < -112.0 && p.z > -958.0 && p.z < -776.0)
      shore = min(shore, hueBoxShore(p, vec2(-430.0, -867.5), vec2(309.8, 83.5), 0.12));
    if (p.x > -6.0 && p.x < 888.0 && p.z > -1530.0 && p.z < -1200.0)
      shore = min(shore, hueBoxShore(p, vec2(440.0, -1365.0), vec2(439.9, 157.0), 0.08));
  }
  if (p.y < -0.6 && p.y > -2.8) {
    if (abs(p.y + 1.85) < 1.0 && p.x > -386.0 && p.x < 352.0 && p.z > -504.0 && p.z < -458.0)
      shore = min(shore, hueBoxShore(p, vec2(-17.0, -481.1), vec2(361.0, 14.9), -1.85));
    if (abs(p.y + 1.55) < 1.0) {
      if (p.x < -912.0 && p.x > -1200.0 && p.z > -1706.0 && p.z < 360.0)
        shore = min(shore, hueBoxShore(p, vec2(-1056.1, -673.9), vec2(135.9, 1025.9), -1.55));
      if (p.x > 872.0 && p.x < 1094.0 && p.z > -1706.0 && p.z < 354.0)
        shore = min(shore, hueBoxShore(p, vec2(983.1, -676.9), vec2(102.9, 1022.9), -1.55));
      if (p.z < -1692.0 && p.z > -2038.0 && p.x > -1200.0 && p.x < 1354.0)
        shore = min(shore, hueBoxShore(p, vec2(76.5, -1865.1), vec2(1268.5, 164.9), -1.65));
    }
  }
  if (abs(p.y - 0.12) < 1.0 && p.z > 170.0 && p.z < 402.0 && p.x < -95.0 && p.x > -926.0) {
    shore = min(shore, hueBoxShore(p, vec2(-510.0, 283.07), vec2(409.49, 106.86), 0.04));
  }
  return shore;
}
`;

const ATMOSPHERE_PARS_GLSL = /* glsl */ `
uniform sampler2D hueSkyA, hueSkyB;
uniform vec4 hueSkyBlend; // sẵn sàng A, sẵn sàng B, hệ số trộn, phương vị
uniform vec3 hueSkyTint, hueSkyTop, hueSkyMid, hueSkyHorizon, hueAirColor;
uniform float hueSkyClock, hueWaterTime, hueDetail, hueLanternPower, hueHour;
uniform vec4 hueSkyFx;
uniform vec3 hueSkySunDir, hueSkySunColor, hueCloudColor, hueMountainColor;

vec3 hueHorizonSkyMatch(vec3 dir) {
  float y = clamp(dir.y, -1.0, 1.0);
  float az = atan(dir.x, -dir.z);
  float relAz = az - hueSkyBlend.w + hueSkyClock * 0.001;
  vec2 uv = vec2(fract(relAz / (2.0 * PI) + 0.5), clamp(asin(y) / PI + 0.504, 0.002, 0.998));
  vec3 grad = mix(hueSkyHorizon, hueSkyMid, smoothstep(0.0, 0.24, max(y, 0.0)));
  grad = mix(grad, hueSkyTop, smoothstep(0.22, 0.85, max(y, 0.0)));
  vec3 colA = grad;
  vec3 colB = grad;
  if (hueSkyBlend.x > 0.5 && hueSkyBlend.z < 1.0) colA = texture2D(hueSkyA, uv).rgb * hueSkyTint;
  if (hueSkyBlend.y > 0.5 && hueSkyBlend.z > 0.0) colB = texture2D(hueSkyB, uv).rgb * hueSkyTint;
  vec3 skyCol = mix(colA, colB, clamp(hueSkyBlend.z, 0.0, 1.0));
  float hasPhoto = max(hueSkyBlend.x * (1.0 - hueSkyBlend.z), hueSkyBlend.y * hueSkyBlend.z);

  float sunLen = length(hueSkySunDir);
  vec3 sDir = sunLen > 1e-4 ? (hueSkySunDir / sunLen) : vec3(0.0, 1.0, 0.0);
  float sunAmt = max(dot(dir, sDir), 0.0);
  float haloFactor = mix(1.0, 0.42, clamp(hasPhoto, 0.0, 1.0));
  float aboveH = smoothstep(-0.03, 0.05, y);
  skyCol += hueSkySunColor * pow(max(sunAmt, 1e-4), 10.0) * hueSkyFx.x * haloFactor * aboveH;

  float sunHorizonWarmth = pow(max(sunAmt, 1e-4), 3.0) * smoothstep(-0.06, 0.28, sDir.y);
  vec3 mieAirCol = mix(hueAirColor, mix(hueAirColor, hueSkySunColor, 0.36), sunHorizonWarmth);
  float hazeBand = exp(-max(y, 0.0) * 36.0) * 0.46;
  if (y < 0.0) {
    hazeBand = max(hazeBand, (1.0 - smoothstep(-0.04, 0.0, y)) * 0.96);
  }
  if (hueSkyFx.w > 0.5) {
    float ridgeBand = smoothstep(0.032, 0.0, max(y, 0.0)) * smoothstep(-0.012, 0.004, y);
    vec3 ridgeSoft = mix(hueMountainColor, mieAirCol, 0.65);
    skyCol = mix(skyCol, ridgeSoft, ridgeBand * 0.34);
  }
  return mix(skyCol, mieAirCol, clamp(hazeBand, 0.0, 0.96));
}
`;

const WATER_GLSL = /* glsl */ `
uniform vec2 hueGuideSize;
float hueSkyHash31(vec3 p) {
  p = fract(p * 0.1031);
  p += dot(p, p.yzx + 33.33);
  return fract((p.x + p.y) * p.z);
}

float hueSkyHash21(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float hueSkyNoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(hueSkyHash21(i), hueSkyHash21(i + vec2(1.0, 0.0)), u.x),
    mix(hueSkyHash21(i + vec2(0.0, 1.0)), hueSkyHash21(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

float hueCloudFbm(vec2 p) {
  float v = 0.0;
  float a = 0.52;
  mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
  for (int i = 0; i < 3; i++) {
    v += a * hueSkyNoise(p);
    p = rot * p * 2.05 + vec2(11.3, 6.9);
    a *= 0.48;
  }
  return v;
}

vec3 hueSkyOverlays(vec3 col, vec3 dir, float az) {
  float y = dir.y;
  float hasPhoto = max(hueSkyBlend.x * (1.0 - hueSkyBlend.z), hueSkyBlend.y * hueSkyBlend.z);
  vec3 sDir = normalize(hueSkySunDir);
  float sunAmt = max(dot(dir, sDir), 0.0);
  if (hueSkyFx.y > 0.01 && y > 0.012) {
    vec2 cPlane = dir.xz / (y + 0.25);
    vec2 drift1 = vec2(hueSkyClock * 0.007, hueSkyClock * 0.0028);
    vec2 drift2 = vec2(hueSkyClock * 0.004, -hueSkyClock * 0.005);
    float c1 = hueCloudFbm(cPlane * 0.45 + drift1);
    float c2 = hueCloudFbm(cPlane * 0.88 - drift2);
    float dens = smoothstep(0.47, 0.84, c1 * 0.65 + c2 * 0.35);
    // Lấy mẫu hướng Mặt trời (Beer-Lambert + Silver-Lining tán xạ thuận chuẩn UE5 Volumetric Cloud)
    vec2 sunStep = sDir.xz * 0.16;
    float cSun = hueCloudFbm((cPlane + sunStep) * 0.45 + drift1);
    float densSun = smoothstep(0.47, 0.84, cSun);
    float trans = exp(-densSun * 1.35);
    float silver = pow(max(sunAmt, 1e-4), 5.0) * (1.0 - dens * 0.55) * 0.75;
    float cMask = smoothstep(0.012, 0.16, y) * (1.0 - smoothstep(0.75, 0.98, y) * 0.35);
    vec3 cloudShadowCol = mix(hueSkyMid * 0.74, hueCloudColor * 0.76, 0.52);
    vec3 cloudLitCol = hueCloudColor * (0.88 + 0.48 * pow(max(sunAmt, 1e-4), 2.2)) + hueSkySunColor * silver * 0.45;
    vec3 finalCloud = mix(cloudShadowCol, cloudLitCol, clamp(trans * 0.85 + 0.15, 0.0, 1.0));
    col = mix(col, finalCloud, clamp(dens * cMask * hueSkyFx.y, 0.0, 0.44));
  }

  // 4. Quầng nắng tán xạ Mie & đĩa Mặt trời (hòa mượt cùng ảnh 360°)
  float haloFactor = mix(1.0, 0.42, clamp(hasPhoto, 0.0, 1.0));
  float aboveH = smoothstep(-0.03, 0.05, y);
  col += hueSkySunColor * pow(max(sunAmt, 1e-4), 10.0) * hueSkyFx.x * haloFactor * aboveH;
  col += hueSkySunColor * pow(max(sunAmt, 1e-4), 220.0) * (hueSkyFx.x * 2.25 * mix(1.0, 0.6, clamp(hasPhoto, 0.0, 1.0))) * aboveH;

  // 5. Sao đêm dạng điểm tròn sắc nét trên Hoàng Thành khi về khuya
  if (hueSkyFx.z > 0.01 && y > 0.04) {
    vec3 sGrid = dir * 210.0;
    vec3 cell = floor(sGrid);
    vec3 local = fract(sGrid) - 0.5;
    float r = hueSkyHash31(cell);
    if (r > 0.991) {
      float core = (1.0 - smoothstep(0.03, 0.22, length(local)));
      float tw = 0.6 + 0.4 * sin(hueSkyClock * 2.3 + r * 92.0);
      float sf = smoothstep(0.04, 0.28, y);
      col += vec3(0.88, 0.94, 1.0) * core * ((r - 0.991) * 115.0) * tw * hueSkyFx.z * sf;
    }
  }

  // 6. Rặng núi xa Trường Sơn / Ngự Bình mờ sương & tán xạ Mie chân trời liền mạch
  float sunHorizonWarmth = pow(max(sunAmt, 1e-4), 3.0) * smoothstep(-0.06, 0.28, sDir.y);
  vec3 mieAirCol = mix(hueAirColor, mix(hueAirColor, hueSkySunColor, 0.36), sunHorizonWarmth);
  float ridge1 = 0.018 + 0.011 * sin(az * 3.0 + 0.6) + 0.005 * sin(az * 7.0 - 1.1) + 0.0025 * sin(az * 17.0 + 2.3);
  float ridge2 = 0.009 + 0.006 * sin(az * 4.0 + 2.2) + 0.003 * sin(az * 11.0 + 0.4);
  float ridgeEdgeMask = smoothstep(-0.012, 0.004, y);
  float farPeak = (1.0 - smoothstep(ridge1 - 0.002, ridge1 + 0.004, y)) * ridgeEdgeMask;
  float nearPeak = (1.0 - smoothstep(ridge2 - 0.0015, ridge2 + 0.003, y)) * ridgeEdgeMask;
  vec3 farRidgeCol = mix(hueMountainColor, mieAirCol, 0.65);
  vec3 nearRidgeCol = mix(hueMountainColor * 0.78, mieAirCol, 0.48);
  col = mix(col, farRidgeCol, farPeak * 0.74);
  col = mix(col, nearRidgeCol, nearPeak * 0.86);

  float hazeBand = exp(-max(y, 0.0) * 36.0) * 0.46;
  if (y < 0.0) {
    hazeBand = max(hazeBand, (1.0 - smoothstep(-0.04, 0.0, y)) * 0.96);
  }
  col = mix(col, mieAirCol, clamp(hazeBand, 0.0, 0.96));
  return col;
}

vec3 hueSkyRadiance(vec3 dir) {
  float y = clamp(dir.y, -1.0, 1.0);
  float az = atan(dir.x, -dir.z);
  float relAz = az - hueSkyBlend.w + hueSkyClock * 0.001;
  vec2 uv = vec2(fract(relAz / (2.0 * PI) + 0.5), clamp(asin(y) / PI + 0.504, 0.002, 0.998));
  vec3 gradient = mix(hueSkyHorizon, hueSkyMid, smoothstep(0.0, 0.24, y));
  gradient = mix(gradient, hueSkyTop, smoothstep(0.22, 0.85, y));
  vec3 a = gradient, b = gradient;
  if (hueSkyBlend.x > 0.5 && hueSkyBlend.z < 1.0) a = texture2D(hueSkyA, uv).rgb * hueSkyTint;
  if (hueSkyBlend.y > 0.5 && hueSkyBlend.z > 0.0) b = texture2D(hueSkyB, uv).rgb * hueSkyTint;
  vec3 col = mix(a, b, hueSkyBlend.z);
  vec3 outSky = col;
  if (hueDetail > 1.5 && hueSkyFx.w > 0.5) {
    outSky = hueSkyOverlays(col, dir, az);
  } else {
    float haze = max(0.48 * exp(-36.0 * max(y, 0.0)), 0.96 * (1.0 - smoothstep(-0.04, 0.0, y)));
    outSky = mix(col, hueAirColor, haze);
  }
  return outSky;
}

float hueShoreDistance(vec3 p, vec2 surfaceUv) {
  float shore = 1000.0;
  if (hueGuideSize.x > 0.0 && hueGuideSize.x < 3000.0) {
    vec2 edges = (0.5 - abs(surfaceUv - 0.5)) * hueGuideSize;
    // Các dải hào nối nhau ở đầu dải, chỉ hai cạnh dài là bờ.
    shore = hueGuideSize.x > hueGuideSize.y ? edges.y : edges.x;
  }
  shore = min(shore, hueStoneDistance(p));
  return max(shore, 0.0);
}
`;

const WATER_NORMAL = /* glsl */ `
  vec2 p = vHueAirPos.xz;
  float t = hueWaterTime;
  float swell = sin(dot(p, vec2(0.31, 0.14)) - t * 0.85);
  float ripple = sin(dot(p, vec2(0.66, -0.92)) - t * 1.21 + 0.85 * swell);
  float microWave = sin(dot(p, vec2(-1.45, 1.18)) + t * 1.64 - 0.55 * ripple);
  vec2 slope = vec2(0.044, 0.020) * swell + vec2(0.020, -0.029) * ripple + vec2(-0.011, 0.009) * microWave;
  #ifdef USE_NORMALMAP_TANGENTSPACE
    if (hueDetail > 0.5) {
      mat2 turn = mat2(0.8, 0.6, -0.6, 0.8);
      vec2 uv1 = p * 0.071 - vec2(0.019, 0.005) * t + vec2(0.023 * ripple);
      vec2 uv2 = turn * p * 0.167 - vec2(0.012, -0.009) * t + vec2(0.047 * swell);
      vec2 n1 = texture2D(normalMap, uv1).xy * 2.0 - 1.0;
      vec2 n2 = texture2D(normalMap, uv2).xy * 2.0 - 1.0;
      slope += normalScale * (0.48 * n1 + 0.24 * (n2 * turn));
    }
  #endif
  vec3 base = inverseTransformDirection(normal, viewMatrix);
  float distanceFade = 1.0 - 0.72 * smoothstep(95.0, 920.0, length(vViewPosition));
  vec3 waterN = normalize(base + vec3(slope.x, 0.0, slope.y) * abs(base.y) * distanceFade);
  normal = normalize(mat3(viewMatrix) * waterN);
  vec2 shoreUv = vec2(0.5);
  #ifdef USE_NORMALMAP
    shoreUv = vNormalMapUv;
  #endif
  float shore = hueShoreDistance(vHueAirPos, shoreUv);
  float shallows = 1.0 - smoothstep(0.08, 4.4, shore);
  float bankMossRim = 1.0 - smoothstep(0.04, 1.35, shore);
  float deepFactor = smoothstep(2.2, 16.0, shore);
  vec3 deepWater = diffuseColor.rgb * vec3(0.40, 0.72, 0.68) + vec3(0.014, 0.044, 0.046);
  vec3 shallowWater = vec3(0.072, 0.192, 0.152);
  vec3 mossEdgeCol = vec3(0.038, 0.112, 0.072);
  vec3 waterCol = mix(deepWater, deepWater * 0.78, deepFactor * 0.46);
  waterCol = mix(waterCol, shallowWater, shallows * 0.74);
  waterCol = mix(waterCol, mossEdgeCol, bankMossRim * 0.70);
  diffuseColor.rgb = waterCol;
  roughnessFactor = mix(0.068, 0.22, 1.0 - distanceFade) + bankMossRim * 0.035;
`;

const WATER_LIGHT = /* glsl */ `
  vec3 eye = inverseTransformDirection(normalize(vViewPosition), viewMatrix);
  vec3 ray = reflect(-eye, waterN);
  vec3 skyRay = normalize(vec3(ray.x, max(ray.y, 0.008), ray.z));
  float ndv = clamp(dot(waterN, eye), 0.0, 1.0);
  float fresnel = clamp(0.036 + 0.80 * pow(max(1.0 - ndv, 1e-4), 4.2), 0.036, 0.82);
  fresnel *= (1.0 - bankMossRim * 0.28);

  float eveningGlow = smoothstep(16.6, 17.6, hueHour) * (1.0 - smoothstep(22.0, 23.0, hueHour));
  float lanternVis = clamp(max(hueLanternPower, eveningGlow * 0.25), 0.0, 1.0);

  // Thành phần GGX trực tiếp nhận đúng hướng nắng, màu nắng và bóng CSM, kèm tán xạ bầu trời giúp nước sâu không bết đen.
  vec3 body = reflectedLight.indirectDiffuse + reflectedLight.directDiffuse + hueSkyHorizon * (0.04 + 0.03 * deepFactor);
  vec3 rawSkyRefl = hueSkyRadiance(skyRay) * mix(0.84, 0.96, fresnel);
  if (eveningGlow > 0.005) {
    float horizonMirror = exp(-max(skyRay.y, 0.0) * 12.0);
    rawSkyRefl *= mix(vec3(1.0), vec3(1.15, 0.94, 0.78), eveningGlow * horizonMirror * 0.42);
  }
  vec3 skyExcess = max(rawSkyRefl - vec3(0.85), vec3(0.0));
  vec3 skyRefl = min(rawSkyRefl, vec3(0.85)) + skyExcess / (vec3(1.0) + skyExcess * 0.42);
  vec3 dirSpec = max(reflectedLight.directSpecular, vec3(0.0));
  dirSpec = dirSpec / (vec3(1.0) + dirSpec * 0.65);
  outgoingLight = mix(body, skyRefl, fresnel) + min(dirSpec, vec3(1.15));
  float sunLen = length(hueSkySunDir);
  if (sunLen > 0.001) {
    vec3 sunDirW = hueSkySunDir / sunLen;
    float sunAbove = smoothstep(-0.02, 0.14, sunDirW.y);
    if (sunAbove > 0.005) {
      vec3 halfV = normalize(sunDirW + eye);
      vec3 glintN = normalize(waterN + vec3(slope.x, 0.0, slope.y) * (0.65 * distanceFade));
      float ndh = max(dot(glintN, halfV), 1e-4);
      float specCore = pow(ndh, 280.0) * 0.88 * distanceFade;
      float specShimmer = pow(ndh, 42.0) * (0.11 + 0.14 * smoothstep(0.15, 0.85, 0.5 * swell + 0.5 * ripple + 0.5));
      float glintMask = sunAbove * (0.35 + 0.65 * distanceFade) * (0.45 + 0.55 * clamp(hueSkyFx.x * 2.2, 0.35, 1.35));
      vec3 sunWaterAdd = hueSkySunColor * (specCore + specShimmer) * glintMask * (0.50 + 0.42 * fresnel);
      sunWaterAdd = sunWaterAdd / (vec3(1.0) + sunWaterAdd * 0.72);
      outgoingLight += min(max(sunWaterAdd, vec3(0.0)), vec3(1.05));
    }
  }
  // Phản xạ ấm & lấp lánh dịu của ánh đèn lồng cung đình lên mặt nước khung giờ 17h..22h (không cháy HDR / 0 fireflies)
  if (lanternVis > 0.005) {
    float bankMask = exp(-shore * 0.24) * (1.0 - bankMossRim * 0.72);
    float bridgeSpan = (1.0 - smoothstep(10.0, 34.0, abs(vHueAirPos.x))) * (1.0 - smoothstep(18.0, 62.0, abs(vHueAirPos.z - 95.5)));
    float riverPier = (1.0 - smoothstep(22.0, 72.0, abs(vHueAirPos.x - 18.0))) * (1.0 - smoothstep(8.0, 42.0, abs(vHueAirPos.z - 595.0)));
    float nearLanternWater = clamp(max(bankMask, max(bridgeSpan * 0.80, riverPier * 0.75)), 0.0, 1.0);
    float clusterWave = 0.5 + 0.5 * sin(vHueAirPos.x * 0.26 + 0.35) * cos(vHueAirPos.z * 0.22 - 0.55);
    float lanternCluster = mix(0.28, 1.0, smoothstep(0.18, 0.85, clusterWave));
    float waveField = 0.5 + 0.30 * swell + 0.24 * ripple + 0.18 * microWave;
    float waveSpark = smoothstep(0.42, 0.94, waveField);
    float gentleGlint = pow(max(smoothstep(0.56, 0.96, waveField), 1e-4), 1.6) * distanceFade;
    float oblique = mix(0.20, 1.0, pow(max(1.0 - ndv, 1e-4), 1.45));
    float warmMix = clamp(lanternVis * (0.60 + 0.40 * eveningGlow), 0.0, 1.0);
    vec3 amberBase = vec3(0.76, 0.38, 0.12);
    vec3 amberSpark = vec3(1.18, 0.74, 0.28);
    float shimmerStrength = nearLanternWater * lanternCluster * (0.045 + 0.22 * waveSpark + 0.26 * gentleGlint) * oblique * warmMix;
    vec3 lanternRefl = mix(amberBase, amberSpark, smoothstep(0.25, 0.95, waveSpark)) * shimmerStrength;
    lanternRefl = lanternRefl / (vec3(1.0) + lanternRefl * 1.25);
    outgoingLight += min(max(lanternRefl, vec3(0.0)), vec3(0.42));
  }
  float crest = smoothstep(0.32, 0.92, 0.56 * swell + 0.44 * ripple);
  float foam = (1.0 - smoothstep(0.06, 0.88, shore)) * crest * distanceFade;
  outgoingLight += foam * (0.06 + body * 0.9) * vec3(0.68, 0.82, 0.74);
  ${WATER_CAUSTICS_GLSL}
  #include <opaque_fragment>
`;

function installAtmosphere(material, uniforms, water, size, stone) {
  if (!material?.isMeshStandardMaterial || material.userData.hueAir) return;
  material.userData.hueAir = true;
  material.userData.hueWater = water;
  const guideSize = { value: size || new THREE.Vector2() };
  chainHueShader(material, water ? "hueWater3" : stone ? "hueBank3" : "hueAir3", (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.uniforms.hueGuideSize = guideSize;
    const hasWorldPos = shader.vertexShader.includes("varying vec3 vHueWPos;");
    const posDecl = hasWorldPos ? "#define vHueAirPos vHueWPos" : "varying vec3 vHueAirPos;";
    shader.vertexShader = shader.vertexShader.replace("#include <common>", "#include <common>\n" + posDecl);
    if (!hasWorldPos) {
      shader.vertexShader = shader.vertexShader.replace("#include <project_vertex>", `
        #include <project_vertex>
        vec4 huePoint = vec4(transformed, 1.0);
        #ifdef USE_BATCHING
          huePoint = batchingMatrix * huePoint;
        #endif
        #ifdef USE_INSTANCING
          huePoint = instanceMatrix * huePoint;
        #endif
        vHueAirPos = (modelMatrix * huePoint).xyz;
      `);
    }
    shader.fragmentShader = shader.fragmentShader.replace("#include <common>", `#include <common>
      ${posDecl}
      uniform vec2 hueMist;
      ${ATMOSPHERE_PARS_GLSL}
      ${water || stone ? BANK_GLSL : ""}
      ${water ? WATER_GLSL : ""}
      float hueColumn(float y, float scale) {
        return min(y, 0.0) + scale * (1.0 - exp(-max(y, 0.0) / scale));
      }`);
    const air = `
      float hueHorizonLock = 0.0;
      #ifdef USE_FOG
        vec3 hueRayVec = vHueAirPos - cameraPosition;
        float hueViewDist = length(hueRayVec);
        vec3 hueRayDir = hueViewDist > 1e-4 ? (hueRayVec / hueViewDist) : vec3(0.0, 0.0, -1.0);
        float hueRadialDist = length(vHueAirPos.xz);

        float hueSunLen = length(hueSkySunDir);
        vec3 hueSDir = hueSunLen > 1e-4 ? (hueSkySunDir / hueSunLen) : vec3(0.0, 1.0, 0.0);
        float hueSunAmt = max(dot(hueRayDir, hueSDir), 0.0);
        float hueSunLow = smoothstep(-0.08, 0.34, hueSDir.y) * (1.0 - smoothstep(0.32, 0.72, hueSDir.y) * 0.52);
        float hueSunWarmth = pow(max(hueSunAmt, 1e-4), 3.0) * smoothstep(-0.06, 0.28, hueSDir.y);
        vec3 hueLocalAir = mix(hueAirColor, mix(hueAirColor, hueSkySunColor, 0.34), hueSunWarmth * (0.62 + 0.38 * hueSunLow));

        float dy = vHueAirPos.y - cameraPosition.y;
        float meanDensity = abs(dy) < 0.2 ? exp(-max(vHueAirPos.y, 0.0) / hueMist.y)
          : (hueColumn(vHueAirPos.y, hueMist.y) - hueColumn(cameraPosition.y, hueMist.y)) / dy;
        float tau = hueMist.x * clamp(meanDensity, 0.0, 1.0) * hueViewDist;
        ${LAYERED_MIST_GLSL}
        outgoingLight = mix(outgoingLight, hueLocalAir, min(0.62, 1.0 - exp(-tau)));

        ${water ? "" : `
          float hueEvening = max(hueLanternPower, smoothstep(16.9, 17.6, hueHour) * (1.0 - smoothstep(22.0, 23.0, hueHour)) * 0.45);
          if (hueEvening > 0.01 && hueRadialDist < 480.0 && vHueAirPos.y > -1.8 && vHueAirPos.y < 10.5) {
            float axisCorridor = 1.0 - smoothstep(8.0, 26.0, abs(vHueAirPos.x));
            float axisSpan = smoothstep(-380.0, -330.0, vHueAirPos.z) * (1.0 - smoothstep(430.0, 480.0, vHueAirPos.z));
            float lakeRim = (1.0 - smoothstep(48.0, 68.0, abs(vHueAirPos.x))) * (1.0 - smoothstep(16.0, 32.0, abs(vHueAirPos.z - 95.5)));
            float lowFill = 1.0 - smoothstep(1.2, 9.5, max(vHueAirPos.y, 0.0));
            float lanternPool = max(axisCorridor * axisSpan, lakeRim * 0.75) * lowFill * hueEvening;
            outgoingLight += min(diffuseColor.rgb * vec3(1.0, 0.56, 0.18) * (lanternPool * 0.11), vec3(0.09));
          }
        `}

        if (hueRadialDist > 1650.0 || hueViewDist > 2100.0) {
          float outerRing = smoothstep(1720.0, 4400.0, hueRadialDist) * smoothstep(900.0, 2500.0, hueViewDist);
          float rimSeal = smoothstep(3900.0, 6900.0, hueRadialDist);
          float distHorizon = smoothstep(2350.0, 5600.0, hueViewDist);
          float groundHorizon = clamp(max(max(outerRing, rimSeal), distHorizon), 0.0, 1.0);

          float hillMask = smoothstep(3.0, 16.0, vHueAirPos.y) * smoothstep(1900.0, 2600.0, hueRadialDist);
          float hillHeight = smoothstep(8.0, 122.0, vHueAirPos.y);
          float mistBoost = smoothstep(0.00018, 0.0014, hueMist.x);
          float hillTopBlend = clamp(
            mix(0.62, 0.80, mistBoost * 0.65 + hueSunLow * 0.35) + hueSunWarmth * 0.14 + smoothstep(3800.0, 5800.0, hueViewDist) * 0.18,
            0.62,
            0.96
          );
          float hillBaseBlend = clamp(max(groundHorizon, 0.86), 0.86, 0.99);
          float hillBlend = mix(hillBaseBlend, hillTopBlend, hillHeight);
          float horizonFade = mix(groundHorizon, hillBlend, hillMask);

          if (horizonFade > 0.002) {
            vec3 horizonCol = hueHorizonSkyMatch(hueRayDir);
            outgoingLight = mix(outgoingLight, horizonCol, horizonFade);
            hueHorizonLock = horizonFade;
          }
        }
      #endif
      #include <opaque_fragment>`;
    if (water) {
      shader.fragmentShader = shader.fragmentShader
        .replace("#include <normal_fragment_maps>", WATER_NORMAL)
        .replace("#include <opaque_fragment>", WATER_LIGHT);
    }
    if (stone) {
      shader.fragmentShader = shader.fragmentShader.replace("#include <metalnessmap_fragment>", `
        #include <metalnessmap_fragment>
        float damp = 1.0 - smoothstep(0.10, 0.78, hueStoneDistance(vHueAirPos));
        diffuseColor.rgb *= 1.0 - 0.18 * damp;
        roughnessFactor *= 1.0 - 0.29 * damp;
      `);
    }
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <opaque_fragment>", air)
      .replace("#include <fog_fragment>", `
        vec3 huePreFogRgb = gl_FragColor.rgb;
        #include <fog_fragment>
        gl_FragColor.rgb = mix(gl_FragColor.rgb, huePreFogRgb, hueHorizonLock);
      `);
  });
}

const HOURS = [
  // giờ, mật độ sương sát mặt đất, chiều cao suy giảm, phơi sáng
  [5.5, 0.00175, 17, 1.04], [7.5, 0.00062, 23, 0.99], [9.5, 0.000095, 32, 0.94],
  [12, 0.000075, 36, 0.85], [15, 0.000105, 31, 0.94], [17.75, 0.00072, 19, 1.02],
  [20, 0.00048, 15, 1.10], [20.5, 0.00048, 15, 1.10],
];

export class HueAtmosphereWater {
  constructor(renderer) {
    this.renderer = renderer;
    this.anchors = [];
    this.tileAnchors = new Map();
    this.nearest = [];
    this.power = 0;
    this.maxLights = 0;
    this.qa = false;
    this.mobile = Boolean(globalThis.matchMedia?.("(pointer: coarse)").matches);
    this.quality = "balanced";
    this.lastRank = -1;
    this.lanternMaterials = new Set();
    this.lanternLights = [];
    this.watched = new WeakSet();
    this.uniforms = {
      hueSkyA: { value: null }, hueSkyB: { value: null },
      hueSkyFx: { value: new THREE.Vector4(0, 0, 0, 0) },
      hueSkySunDir: { value: new THREE.Vector3(0.38, 0.72, 0.58) }, hueSkySunColor: { value: new THREE.Color(0xfff4d6) },
      hueCloudColor: { value: new THREE.Color() }, hueMountainColor: { value: new THREE.Color() },
      hueSkyBlend: { value: new THREE.Vector4() }, hueSkyTint: { value: new THREE.Color(0xffffff) },
      hueSkyTop: { value: new THREE.Color(0x285a8f) }, hueSkyMid: { value: new THREE.Color(0x7ea7c9) },
      hueSkyHorizon: { value: new THREE.Color(0xe9d6ba) }, hueAirColor: { value: new THREE.Color(0xcbd5df) },
      hueMist: { value: new THREE.Vector2(0.0002, 32) }, hueSkyClock: { value: 0 },
      hueWaterTime: { value: 0 }, hueDetail: { value: 1 },
      hueLanternPower: { value: 0 }, hueHour: { value: 9.5 },
    };
  }

  bind({ skyUniforms, camera, lanternLights, lanternMaterials, qa = false }) {
    Object.assign(this, { skyUniforms, camera, lanternLights, lanternMaterials, qa });
    this.setQuality(this.quality);
  }

  setQuality(key) {
    this.quality = key;
    let detail = 1;
    if (this.qa || key === "fast" || (this.mobile && key === "balanced")) detail = 0;
    else if (!this.mobile && (key === "high" || key === "cinematic" || key === "ue5")) detail = 2;
    this.uniforms.hueDetail.value = detail;
  }

  attach(material, water = false, size = null, stone = false) {
    installAtmosphere(material, this.uniforms, water, size, stone);
  }

  setHour(top, mid, horizon, sunDir, hour, photo, fog) {
    const u = this.uniforms;
    const s = this.skyUniforms;
    if (s?.sunDir && s.cloudColor && s.mountainColor) {
      u.hueSkySunDir.value.copy(s.sunDir.value);
      u.hueSkySunColor.value.copy(s.sunColor.value);
      u.hueCloudColor.value.copy(s.cloudColor.value);
      u.hueMountainColor.value.copy(s.mountainColor.value);
      u.hueSkyFx.value.set(s.sunGlow.value, s.cloudOpacity.value, s.starIntensity.value, 1);
    } else {
      u.hueSkyFx.value.w = 0;
    }
    u.hueSkyTop.value.copy(top);
    u.hueSkyMid.value.copy(mid);
    u.hueSkyHorizon.value.copy(horizon);
    u.hueAirColor.value.copy(fog?.color || horizon);
    u.hueSkyA.value = s ? s.tSkyA.value : photo?.texture || null;
    u.hueSkyB.value = s ? s.tSkyB.value : null;
    u.hueSkyTint.value.copy(s?.uSkyTint.value || photo?.tintColor || WHITE).multiplyScalar(s?.uSkyExposure.value ?? 1);
    u.hueSkyBlend.value.set(s?.uSkyReadyA.value ?? Number(Boolean(photo?.texture)), s?.uSkyReadyB.value ?? 0,
      s?.uSkyMix.value ?? 0, s?.uSunAzimuth.value ?? Math.atan2(sunDir.x, -sunDir.z));
    const h = THREE.MathUtils.clamp(Number.isFinite(hour) ? hour : 9.5, HOURS[0][0], HOURS[HOURS.length - 1][0]);
    u.hueHour.value = Number.isFinite(hour) ? hour : 9.5;
    const i = HOURS.findIndex((row, index) => index > 0 && row[0] >= h);
    const a = HOURS[i - 1], b = HOURS[i];
    const k = THREE.MathUtils.smoothstep(h, a[0], b[0]);
    u.hueMist.value.set(THREE.MathUtils.lerp(a[1], b[1], k), THREE.MathUtils.lerp(a[2], b[2], k));
    if (this.renderer && !this.qa) {
      const expGain = this.quality === "ue5" || this.quality === "cinematic" || this.quality === "high" ? 1.04 : 1.0;
      this.renderer.toneMappingExposure = THREE.MathUtils.lerp(a[3], b[3], k) * expGain;
    }
  }

  setAnchors(globes) {
    globes.updateWorldMatrix(true, false);
    const transform = new THREE.Matrix4();
    this.anchors.length = 0;
    for (let i = 0; i < globes.count; i++) {
      globes.getMatrixAt(i, transform);
      const position = new THREE.Vector3().setFromMatrixPosition(transform).applyMatrix4(globes.matrixWorld);
      this.anchors.push({ position, phase: i * 1.91, distance: 0 });
    }
    this.lastRank = -1;
  }

  addTileLantern(mesh, tileWorldPos) {
    const material = mesh.material;
    if (!this.lanternMaterials.has(material)) return;
    const geometry = mesh.geometry;
    if (!geometry.boundingBox) geometry.computeBoundingBox();
    const box = geometry.boundingBox;
    // Một primitive ghép nhiều đèn không có một tâm sáng đại diện.
    if (box.isEmpty() || box.max.x - box.min.x > 3 || box.max.z - box.min.z > 3) return;
    let anchors = this.tileAnchors.get(material);
    if (!anchors) {
      anchors = [];
      this.tileAnchors.set(material, anchors);
      material.addEventListener("dispose", () => this.tileAnchors.delete(material));
    }
    const position = box.getCenter(new THREE.Vector3()).applyMatrix4(mesh.matrixWorld).add(tileWorldPos);
    anchors.push({ position, phase: position.x * 0.61 + position.z * 0.29, distance: 0 });
  }

  setPower(power, maxLights) {
    this.power = THREE.MathUtils.smoothstep(power, 0, 1);
    this.uniforms.hueLanternPower.value = this.power;
    this.maxLights = this.qa ? 0 : Math.min(maxLights, this.mobile ? 2 : 5);
    for (const mat of this.lanternMaterials) {
      mat.emissiveIntensity = this.power * 1.72;
      if (!mat.isMeshStandardMaterial || this.watched.has(mat)) continue;
      this.watched.add(mat);
      mat.addEventListener("dispose", () => this.lanternMaterials.delete(mat));
      this.attach(mat);
      chainHueShader(mat, "hueCandle", (shader) => {
        shader.uniforms.hueCandleTime = this.uniforms.hueWaterTime;
        shader.fragmentShader = shader.fragmentShader
          .replace("#include <common>", "#include <common>\nuniform float hueCandleTime;")
          .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
            float candlePhase = dot(floor(vHueAirPos.xz * 0.35), vec2(1.73, 0.87));
            totalEmissiveRadiance *= 1.0 + 0.019 * sin(hueCandleTime * 3.3 + candlePhase)
              + 0.010 * sin(hueCandleTime * 5.7 - candlePhase);
            totalEmissiveRadiance = min(max(totalEmissiveRadiance, vec3(0.0)), vec3(2.8));`);
      });
    }
    this.rankLights();
    this.updateLights();
  }

  rankLights() {
    this.lastRank = this.uniforms.hueWaterTime.value;
    const count = this.power > 0.01 && this.camera ? Math.min(this.maxLights, this.lanternLights.length) : 0;
    const nearest = this.nearest;
    nearest.length = 0;
    if (count) {
      const visit = (anchors) => {
        for (const anchor of anchors) {
          anchor.distance = anchor.position.distanceToSquared(this.camera.position);
          if (nearest.length === count && anchor.distance >= nearest[count - 1].distance) continue;
          let i = nearest.length;
          while (i > 0 && nearest[i - 1].distance > anchor.distance) i--;
          nearest.splice(i, 0, anchor);
          if (nearest.length > count) nearest.pop();
        }
      };
      visit(this.anchors);
      for (const anchors of this.tileAnchors.values()) visit(anchors);
    }
    this.lanternLights.forEach((pt, i) => {
      pt.visible = i < nearest.length;
      if (!pt.visible) { pt.intensity = 0; return; }
      const anchor = nearest[i];
      pt.position.copy(anchor.position);
      if (pt.parent) pt.parent.worldToLocal(pt.position);
      pt.updateMatrix();
      pt.updateMatrixWorld();
      pt.color.setHex(0xffa43e);
      pt.distance = 26;
      pt.decay = 1.85;
      pt.userData.huePhase = anchor.phase;
    });
  }

  updateLights() {
    const t = this.uniforms.hueWaterTime.value;
    for (const pt of this.lanternLights) {
      if (pt.visible) pt.intensity = this.power * 28 * (1 + 0.023 * Math.sin(3.3 * t + pt.userData.huePhase));
    }
  }

  update(dt) {
    if (this.qa) return;
    this.uniforms.hueWaterTime.value += THREE.MathUtils.clamp(dt, 0, 0.1);
    this.uniforms.hueSkyClock.value = this.skyUniforms?.uTime.value ?? this.uniforms.hueWaterTime.value;
    if (this.power <= 0.01 || !this.maxLights) return;
    if (this.uniforms.hueWaterTime.value - this.lastRank >= 0.25) this.rankLights();
    this.updateLights();
  }
}

const WHITE = new THREE.Color(0xffffff);

// Chỉ cắt điểm ảnh nền bên trên lòng nước. Lưới va chạm giữ nguyên.
export function prepareGuideWater(terrainGroup, groundMeshes) {
  terrainGroup.updateWorldMatrix(true, true);
  const bounds = new THREE.Box3();
  const strips = terrainGroup.children.filter((m) => m.material?.userData.hueWater)
    .map((m) => new THREE.Box3().setFromObject(m));
  for (const mesh of groundMeshes) {
    if (mesh.material.userData.hueCutGuide) continue;
    bounds.setFromObject(mesh);
    const openings = strips.filter((box) => bounds.max.y > box.max.y &&
      bounds.max.x > box.min.x && bounds.min.x < box.max.x && bounds.max.z > box.min.z && bounds.min.z < box.max.z);
    if (!openings.length) continue;
    const code = openings.map(({ min, max }) =>
      `if (p.x > ${min.x.toFixed(4)} && p.x < ${max.x.toFixed(4)} && p.y > ${min.z.toFixed(4)} && p.y < ${max.z.toFixed(4)}) discard;`
    ).join("\n");
    chainHueShader(mesh.material, "guide" + code, (shader) => {
      shader.fragmentShader = shader.fragmentShader.replace("#include <clipping_planes_fragment>",
        `#include <clipping_planes_fragment>\n{ vec2 p = vHueAirPos.xz; ${code} }`);
    });
    mesh.material.userData.hueCutGuide = true;
  }
}
