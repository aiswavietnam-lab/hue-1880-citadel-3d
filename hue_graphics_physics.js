import * as THREE from "three";
import { ue5Uniforms } from "./hue_ue5_engine.js";

/* =========================================================================
 * HUE 1880 ENVIRONMENTAL PHYSICS, WEATHER & BUOYANCY ENGINE
 * Hoạt động cộng sinh 100% với HueRenderCullingEngine (CSM + PostFX + IBL)
 * và HueAtmosphereWater (Pure Sky 360 + PBR Water Shader):
 *  - 3 chế độ Thời tiết Cố đô Huế: Nắng gió (clear) | Mưa Huế (rain) | Sương trầm (mist)
 *  - Hạt vật lý GPU mịn màng chuẩn UE5: Hoa Đại / Phượng rơi, Đom đóm đêm,
 *    Mưa xiên đa diện mềm hai đầu, Khói trầm hương đối lưu nhiệt tại các đỉnh đồng
 *    & Sương là mặt hồ/sông Hương
 *  - Lực đẩy Archimedes cho 64 Đèn Hoa Đăng thả trên Sông Hương & Hồ Thái Dịch
 *    kèm ánh hắt gợn sóng mặt nước lung linh
 *  - Khí động học cờ Đại Kỳ Kỳ Đài & Cờ phướn Bến Ngự (3 họa tần sóng vải +
 *    pháp tuyến động + xuyên sáng lụa mỏng + bóng nếp gấp & khử răng cưa fwidth)
 *  - Hiệu ứng bụi/bắn nước theo nhịp bước chân & Vật lý sân gạch ướt mưa
 * ========================================================================= */

export function evalHueWaveHeight(x, z, time, isRiver = false) {
  const amp = isRiver ? 0.082 : 0.036;
  const f1 = Math.sin(x * 0.145 + z * 0.095 + time * 1.45) * amp;
  const f2 = Math.cos(x * 0.27 - z * 0.21 + time * 2.05) * (amp * 0.55);
  const f3 = Math.sin((x - z) * 0.48 - time * 2.8) * (amp * 0.25);
  return f1 + f2 + f3;
}

const WIND_BANNER_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uWindStrength;
  uniform vec2 uBannerSize;
  uniform float uBannerPhase;
  uniform float uBannerType;

  varying vec2 vUv;
  varying vec3 vNormalW;
  varying vec3 vWorldPos;
  varying float vFold;
  varying float vFreeRatio;
  varying vec2 vClothSlope;

  #include <fog_pars_vertex>

  // Hàm tính biến vị sóng vải 3 họa tần tự nhiên tại tọa độ UV & vị trí gốc
  vec3 evalBannerDisplacement(vec2 uvCoord, vec3 basePos, out float foldMetric) {
    float freeRatio = max(uvCoord.x, 0.0);
    float bend = freeRatio * pow(max(freeRatio, 1e-4), 0.48);
    float tipFlutter = smoothstep(0.36, 1.0, freeRatio);

    float gust = 0.78
      + 0.20 * sin(uTime * 1.18 + uBannerPhase)
      + 0.12 * cos(uTime * 0.57 - uvCoord.y * 1.35 + uBannerPhase * 1.7);
    float effWind = max(0.16, uWindStrength) * gust;

    // Chuẩn hóa bước sóng giữa Đại Kỳ (ngang 5.4m) và Cờ Phướn Bến Ngự (dọc hẹp 1.35m)
    float spanCoord = mix(basePos.x, uvCoord.x * 3.15, uBannerType * 0.68);
    float ampScale = mix(1.0, 0.48, uBannerType);

    // 3 họa tần sóng vải Kelvin-Helmholtz: dài chính -> trung chéo -> gợn tơ lụa
    float ph1 = spanCoord * 1.72 - uTime * (4.4 + uWindStrength * 2.35) + uvCoord.y * 1.15 + uBannerPhase;
    float ph2 = spanCoord * 3.85 - uTime * (7.6 + uWindStrength * 3.10) - uvCoord.y * 2.55 + uBannerPhase * 1.37;
    float ph3 = spanCoord * 7.90 - uTime * (12.4 + uWindStrength * 4.40) + uvCoord.y * 4.25 - uBannerPhase * 0.83;

    float w1 = sin(ph1);
    float w2 = sin(ph2);
    float w3 = sin(ph3);

    float waveZ = bend * effWind * ampScale * (0.44 * w1 + 0.16 * w2 + 0.055 * tipFlutter * w3);
    float sag = -0.26 * (1.0 - clamp(uWindStrength * 0.42, 0.0, 0.72)) * ampScale;
    float waveY = bend * (sag + 0.095 * effWind * ampScale * w2 + 0.032 * tipFlutter * w3);
    float waveX = -bend * (0.12 * uWindStrength * abs(w1) + 0.04 * abs(w2)) * ampScale;

    foldMetric = (0.58 * w1 + 0.28 * w2 + 0.14 * w3 * tipFlutter) * bend;
    return basePos + vec3(waveX, waveY, waveZ);
  }

  void main() {
    vUv = uv;
    vFreeRatio = clamp(uv.x, 0.0, 1.0);

    float foldVal = 0.0;
    vec3 p0 = evalBannerDisplacement(uv, position, foldVal);

    // Đạo hàm sai phân hữu hạn luôn hướng vào trong miền [0, 1] để giữ pháp tuyến chuẩn ngay tại biên cờ
    float du = (uv.x > 0.5) ? -0.012 : 0.012;
    float dv = (uv.y > 0.5) ? -0.012 : 0.012;
    float tmpFold = 0.0;

    vec3 pu = evalBannerDisplacement(
      uv + vec2(du, 0.0),
      position + vec3(du * uBannerSize.x, 0.0, 0.0),
      tmpFold
    );
    vec3 pv = evalBannerDisplacement(
      uv + vec2(0.0, dv),
      position + vec3(0.0, dv * uBannerSize.y, 0.0),
      tmpFold
    );

    vec3 tangentU = (pu - p0) / du;
    vec3 tangentV = (pv - p0) / dv;
    vec3 localNormal = normalize(cross(tangentU, tangentV));

    vFold = foldVal;
    vClothSlope = vec2(
      tangentU.z / max(uBannerSize.x, 0.1),
      tangentV.z / max(uBannerSize.y, 0.1)
    );

    vec4 worldPos = modelMatrix * vec4(p0, 1.0);
    vWorldPos = worldPos.xyz;
    vNormalW = normalize(mat3(modelMatrix) * localNormal);

    vec4 mvPosition = modelViewMatrix * vec4(p0, 1.0);
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

const WIND_BANNER_FRAG = /* glsl */ `
  uniform vec3 uColorA;
  uniform vec3 uColorB;
  uniform float uTime;
  uniform vec2 uBannerSize;
  uniform float uBannerType;
  uniform vec3 uSunDir;
  uniform vec3 uSunColor;
  uniform vec3 uSkyColor;
  uniform vec3 uGroundBounce;
  uniform float uSunElevation;
  uniform float uLanternPower;
  uniform float uWeatherMix;
  uniform float uUe5Detail;

  varying vec2 vUv;
  varying vec3 vNormalW;
  varying vec3 vWorldPos;
  varying float vFold;
  varying float vFreeRatio;
  varying vec2 vClothSlope;

  #include <fog_pars_fragment>

  float aaStep(float edge, float val) {
    float w = max(fwidth(val), 1e-4) * 1.15;
    return smoothstep(edge - w, edge + w, val);
  }

  void main() {
    // 1. Họa tiết Hoàng kỳ & Cờ Phướn Triều Nguyễn theo kích thước mét thực tế + khử răng cưa fwidth
    vec2 pMeter = (vUv - 0.5) * uBannerSize;
    vec2 halfM = 0.5 * uBannerSize;
    vec2 dEdge = halfM - abs(pMeter);
    float edgeDist = min(dEdge.x, dEdge.y);

    float borderWidth = mix(0.46, 0.17, uBannerType);
    float innerMask = aaStep(borderWidth, edgeDist);

    // Đường chỉ gấm vàng mảnh chạy sát rìa trong khung viền đỏ
    float trimOffset = borderWidth + mix(0.085, 0.042, uBannerType);
    float trimDist = abs(edgeDist - trimOffset);
    float trimWidth = mix(0.022, 0.011, uBannerType);
    float goldTrim = (1.0 - aaStep(trimWidth, trimDist)) * innerMask;

    // Huy hiệu Mặt trời / chữ Thọ cách điệu tại tâm cờ
    vec2 medCenter = vec2(mix(-0.18, 0.0, uBannerType), 0.0);
    vec2 q = pMeter - medCenter;
    float rMeter = length(q);
    float medRad = mix(0.68, 0.27, uBannerType);
    float medMask = 1.0 - aaStep(medRad, rMeter);
    float medRing = (1.0 - aaStep(medRad * 0.075, abs(rMeter - medRad * 0.78))) * medMask;
    float medCore = 1.0 - aaStep(medRad * 0.30, rMeter);
    // Bốn tia hoa văn đối xứng trong vòng tròn tâm cờ
    float crossArm = max(
      1.0 - aaStep(medRad * 0.065, abs(q.x)),
      1.0 - aaStep(medRad * 0.065, abs(q.y))
    ) * medMask * aaStep(medRad * 0.32, rMeter) * (1.0 - aaStep(medRad * 0.72, rMeter));

    vec3 albedo = mix(uColorB, uColorA, innerMask);
    albedo = mix(albedo, uColorB * 1.10, medMask * 0.92);
    albedo = mix(albedo, uColorA * 1.12, clamp(goldTrim + medRing + crossArm * 0.85, 0.0, 1.0));
    albedo = mix(albedo, uColorA * 1.18, medCore * 0.88);

    // Vân dệt lụa gấm vi mô (tự triệt tiêu bằng fwidth khi nhìn từ xa để chống moiré)
    float weaveScale = max(fwidth(vUv.x * uBannerSize.x), fwidth(vUv.y * uBannerSize.y));
    float weaveFade = (1.0 - smoothstep(0.007, 0.040, weaveScale)) * (0.35 + 0.65 * uUe5Detail);
    float weavePattern = sin(vUv.x * uBannerSize.x * 52.0) * sin(vUv.y * uBannerSize.y * 52.0);
    albedo *= 1.0 + weavePattern * 0.028 * weaveFade;

    // 2. Pháp tuyến thực tế hai mặt vải + Bóng đổ mềm khe nếp gấp (Fold Ambient Occlusion)
    vec3 N = normalize(vNormalW) * (gl_FrontFacing ? 1.0 : -1.0);
    vec3 V = normalize((cameraPosition - vWorldPos) + vec3(0.0, 0.0, 1e-5));
    vec3 L = normalize(uSunDir);

    float slopeMag = clamp(length(vClothSlope), 0.0, 1.25);
    float creaseShade = clamp(0.84 + 0.16 * vFold - 0.13 * slopeMag, 0.62, 1.06);
    float poleContact = mix(0.75, 1.0, smoothstep(0.0, 0.075, vFreeRatio));
    float foldAo = creaseShade * poleContact;

    // 3. Chiếu sáng Mặt trời thuận/ngược & Xuyên sáng lụa mỏng (Silk Subsurface Translucency)
    float elevVis = smoothstep(-0.08, 0.22, L.y) * smoothstep(-6.0, 10.0, uSunElevation);
    float weatherSunAtten = 1.0 - 0.54 * clamp(uWeatherMix, 0.0, 1.0);
    float sunVis = elevVis * weatherSunAtten;

    float ndl = dot(N, L);
    // Tán xạ sợi vải mặt thuận (Wrapped Lambert giữ độ khối nếp gấp sắc nét)
    float frontDiffuse = clamp((ndl + 0.16) / 1.16, 0.0, 1.0) * mix(0.72, 1.0, creaseShade);
    vec3 sunDirect = uSunColor * frontDiffuse * sunVis * 0.88;

    // Hiệu ứng xuyên sáng lụa mỏng khi nhìn ngược nắng hoặc nắng rọi từ lưng cờ
    vec3 sssHalf = normalize(L + N * 0.34);
    float vDotBack = pow(max(clamp(dot(V, -sssHalf), 0.0, 1.0), 1e-4), 2.8);
    float backTransmit = clamp((-ndl + 0.22) / 1.22, 0.0, 1.0);
    float fabricTrans = mix(0.66, 1.05, innerMask);
    float sssIntensity = (vDotBack * 0.78 + backTransmit * 0.26) * fabricTrans * mix(0.76, 1.14, creaseShade) * sunVis;
    vec3 sssTint = mix(albedo, pow(max(albedo, vec3(0.001)), vec3(0.78)) * vec3(1.20, 1.04, 0.74), 0.58);
    vec3 silkTranslucency = sssTint * uSunColor * sssIntensity * 0.82;

    // Ánh tơ lụa lướt ở góc nhìn xiên (Cloth Grazing Sheen)
    float ndv = clamp(abs(dot(N, V)), 0.0, 1.0);
    float sheenRim = pow(max(1.0 - ndv, 1e-4), 3.2);
    float sheenForward = 0.28 + 0.72 * pow(max(clamp(dot(V, -L) * 0.5 + 0.5, 0.0, 1.0), 1e-4), 1.6);
    vec3 sheenTint = mix(albedo, vec3(1.0, 0.96, 0.88), 0.44);
    vec3 silkSheen = sheenTint * (uSunColor * sunVis * sheenForward * 0.30 + uSkyColor * 0.14) * sheenRim;

    // 4. Chiếu sáng môi trường (Bầu trời + Bức xạ dội sân gạch) + Trăng/Đèn hắt ban đêm
    float skyHemi = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 envSky = uSkyColor * mix(0.36, 0.82, skyHemi) * 0.42;
    vec3 envGround = uGroundBounce * mix(0.68, 0.22, skyHemi) * 0.26;
    vec3 envIndirect = (envSky + envGround) * foldAo;

    float nightWeight = clamp(uLanternPower, 0.0, 1.0);
    vec3 nightMoon = vec3(0.11, 0.16, 0.28) * skyHemi * nightWeight * foldAo;
    float upGlow = clamp(-N.y * 0.42 + 0.58, 0.16, 1.0) * (1.0 - vUv.y * 0.34);
    vec3 nightLantern = vec3(0.95, 0.52, 0.18) * upGlow * nightWeight * 0.42 * foldAo;

    vec3 col = albedo * (sunDirect + envIndirect + nightMoon + nightLantern) + silkTranslucency + silkSheen;

    // Nén mềm vùng quá sáng để giữ chi tiết sợi lụa và tránh cháy loá Bloom ở chế độ UE5
    col = col / (vec3(1.0) + col * 0.28);

    gl_FragColor = vec4(max(col, vec3(0.0)), 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const RAIN_VERT = /* glsl */ `
  varying vec2 vUv;
  varying float vDist;
  varying vec3 vWorldPos;
  #include <fog_pars_vertex>

  void main() {
    vUv = uv;
    vec4 localPos = vec4(position, 1.0);
    #ifdef USE_INSTANCING
      localPos = instanceMatrix * localPos;
    #endif
    vec4 worldPos = modelMatrix * localPos;
    vWorldPos = worldPos.xyz;
    vec4 mvPosition = viewMatrix * worldPos;
    vDist = -mvPosition.z;
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

const RAIN_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform vec3 uSunColor;
  uniform vec3 uSkyColor;
  uniform float uLanternPower;
  uniform float uUe5Detail;

  varying vec2 vUv;
  varying float vDist;
  varying vec3 vWorldPos;
  #include <fog_pars_fragment>

  void main() {
    // Mảnh mưa thuôn nhọn mượt hai đầu và tán mềm hai mép ngang, không cắt khối cứng
    float lenSin = max(sin(clamp(vUv.y, 0.0, 1.0) * 3.14159265), 0.0);
    float lenFade = lenSin * pow(max(lenSin, 1e-4), 0.35);
    float xDist = abs(vUv.x - 0.5) * 2.0;
    float core = exp(-xDist * xDist * mix(4.2, 5.6, uUe5Detail));

    // Giảm mờ gần ống kính và hòa mượt ở biên ngoài vùng mưa
    float nearFade = smoothstep(0.95, 3.6, vDist);
    float farFade = 1.0 - smoothstep(20.0, 34.0, vDist);
    float alpha = uOpacity * lenFade * core * nearFade * farFade;
    if (alpha < 0.004) discard;

    vec3 dayRain = mix(uColor, mix(uSkyColor, uSunColor, 0.35), 0.38);
    vec3 nightRain = mix(uColor * 0.42, vec3(0.55, 0.62, 0.72), 0.5) + vec3(0.18, 0.11, 0.05) * uLanternPower;
    vec3 col = mix(dayRain, nightRain, clamp(uLanternPower, 0.0, 1.0));

    gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.75));
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const BLOSSOM_VERT = /* glsl */ `
  varying vec2 vUv;
  varying float vDist;
  varying vec3 vPetalColor;
  varying vec3 vNormalW;
  varying vec3 vWorldPos;
  #include <fog_pars_vertex>

  void main() {
    vUv = uv;
    vPetalColor = vec3(1.0);
    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif
    #ifdef USE_INSTANCING_COLOR
      vPetalColor = instanceColor;
    #endif

    vec4 worldPos = modelMatrix * instMat * vec4(position, 1.0);
    vWorldPos = worldPos.xyz;
    vNormalW = normalize(mat3(modelMatrix) * mat3(instMat) * normal);

    vec4 mvPosition = viewMatrix * worldPos;
    vDist = -mvPosition.z;
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

const BLOSSOM_FRAG = /* glsl */ `
  uniform float uOpacity;
  uniform vec3 uSunDir;
  uniform vec3 uSunColor;
  uniform vec3 uSkyColor;
  uniform float uLanternPower;

  varying vec2 vUv;
  varying float vDist;
  varying vec3 vPetalColor;
  varying vec3 vNormalW;
  varying vec3 vWorldPos;
  #include <fog_pars_fragment>

  void main() {
    // Hình dáng cánh hoa bầu dục có khía đầu nhẹ thay vì hình chữ nhật thô
    vec2 p = (vUv - 0.5) * 2.0;
    float taper = mix(0.45, 1.05, smoothstep(-0.85, 0.55, p.x));
    float notch = 0.09 * exp(-p.y * p.y * 18.0) * smoothstep(0.25, 1.0, p.x);
    vec2 petalP = vec2(p.x + notch, p.y / max(taper, 0.25));
    float r = length(petalP);
    float edgeW = max(fwidth(r), 0.015) * 1.4;
    float mask = 1.0 - smoothstep(0.88 - edgeW, 0.92 + edgeW, r);

    float nearFade = smoothstep(0.55, 1.65, vDist);
    float farFade = 1.0 - smoothstep(26.0, 39.0, vDist);
    float alpha = mask * uOpacity * nearFade * farFade;
    if (alpha < 0.01) discard;

    vec3 N = normalize(vNormalW) * (gl_FrontFacing ? 1.0 : -1.0);
    vec3 L = normalize(uSunDir);
    vec3 V = normalize((cameraPosition - vWorldPos) + vec3(0.0, 0.0, 1e-5));
    float sunVis = smoothstep(-0.06, 0.25, L.y);
    float directLit = clamp((dot(N, L) + 0.35) / 1.35, 0.0, 1.0);
    float sss = pow(max(clamp(dot(V, -L), 0.0, 1.0), 1e-4), 2.4) * 0.45;

    float grad = smoothstep(-0.8, 0.8, p.x);
    vec3 baseCol = vPetalColor * mix(0.88, 1.08, grad);
    vec3 lighting = (uSkyColor * 0.42 + uSunColor * (directLit * 0.72 + sss) * sunVis)
      * mix(1.0, 0.48, clamp(uLanternPower, 0.0, 1.0));
    vec3 col = baseCol * max(lighting, vec3(0.22));

    gl_FragColor = vec4(col, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const BILLBOARD_SPRITE_VERT = /* glsl */ `
  uniform float uRotateBySeed;
  attribute float aSeed;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  void main() {
    vUv = uv;
    vSeed = aSeed;

    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif

    mat4 fullMat = modelMatrix * instMat;
    vec4 worldCenter = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    float scaleX = length(fullMat[0].xyz);
    float scaleY = length(fullMat[1].xyz);

    float ang = uRotateBySeed * aSeed * 6.2831853;
    float cs = cos(ang);
    float sn = sin(ang);
    vec2 rotPos = vec2(position.x * cs - position.y * sn, position.x * sn + position.y * cs);

    vec4 viewCenter = viewMatrix * worldCenter;
    viewCenter.xy += rotPos * vec2(scaleX, scaleY);
    vDist = -viewCenter.z;
    gl_Position = projectionMatrix * viewCenter;
  }
`;

const FIREFLY_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform float uUe5Detail;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  void main() {
    vec2 d = (vUv - 0.5) * 2.0;
    float r2 = dot(d, d);
    float r = sqrt(r2);
    float softEdge = 1.0 - smoothstep(0.68, 0.98, r);
    if (softEdge < 0.004) discard;

    // Lõi đom đóm sáng HDR nhẹ kích hoạt bloom dịu + quầng tán xạ mềm
    float core = exp(-r2 * mix(16.0, 22.0, uUe5Detail));
    float halo = exp(-r2 * 4.2) * 0.42;
    float intensity = (core * 1.45 + halo) * softEdge;

    float nearFade = smoothstep(0.45, 1.4, vDist);
    float fogFade = exp(-max(vDist - 12.0, 0.0) * 0.025);
    float alpha = clamp(intensity * uOpacity * nearFade * fogFade, 0.0, 1.0);
    if (alpha < 0.005) discard;

    vec3 coreTint = mix(uColor, vec3(1.65, 2.05, 0.95), clamp(core, 0.0, 1.0));
    gl_FragColor = vec4(coreTint * intensity * nearFade * fogFade, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

const INCENSE_SMOKE_VERT = /* glsl */ `
  uniform float uTime;
  attribute float aLife;
  attribute float aSeed;

  varying vec2 vUv;
  varying float vLife;
  varying float vSeed;
  varying float vDist;

  #include <fog_pars_vertex>

  void main() {
    vUv = uv;
    vLife = aLife;
    vSeed = aSeed;

    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif

    mat4 fullMat = modelMatrix * instMat;
    vec4 worldCenter = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    float scale = length(fullMat[0].xyz);

    float spin = aSeed * 6.2831853 + aLife * (2.1 + fract(aSeed * 3.7) * 1.4) + uTime * 0.18;
    float cs = cos(spin);
    float sn = sin(spin);
    vec2 rotPos = vec2(position.x * cs - position.y * sn, position.x * sn + position.y * cs);

    vec4 viewCenter = viewMatrix * worldCenter;
    viewCenter.xy += rotPos * scale;
    vDist = -viewCenter.z;

    vec4 mvPosition = viewCenter;
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

const INCENSE_SMOKE_FRAG = /* glsl */ `
  uniform float uTime;
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform vec3 uSunColor;
  uniform vec3 uSkyColor;
  uniform float uLanternPower;
  uniform float uUe5Detail;

  varying vec2 vUv;
  varying float vLife;
  varying float vSeed;
  varying float vDist;

  #include <fog_pars_fragment>

  float smokeHash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
  }

  float smokeNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(smokeHash(i), smokeHash(i + vec2(1.0, 0.0)), u.x),
      mix(smokeHash(i + vec2(0.0, 1.0)), smokeHash(i + vec2(1.0, 1.0)), u.x),
      u.y
    );
  }

  float smokeFbm(vec2 p) {
    float v = 0.0;
    float a = 0.56;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 3; i++) {
      v += a * smokeNoise(p);
      p = rot * p * 2.08 + vec2(7.3, 13.1);
      a *= 0.46;
    }
    return v;
  }

  void main() {
    vec2 centered = (vUv - 0.5) * 2.0;
    float r = length(centered);
    float radial = pow(max(clamp(1.0 - r, 0.0, 1.0), 1e-4), 1.85);
    if (r >= 0.995 || radial < 0.005) discard;

    // Lụa khói trầm đối lưu bồng bềnh từ 2 tầng nhiễu FBM trôi ngược nhau
    vec2 flowA = centered * 2.3 + vec2(vSeed * 11.7, -uTime * 0.24 - vLife * 1.4);
    vec2 flowB = centered * 3.8 + vec2(-vSeed * 5.3 + uTime * 0.11, -uTime * 0.36);
    float n1 = smokeFbm(flowA);
    float n2 = smokeFbm(flowB);
    float wisp = smoothstep(0.24, 0.86, n1 * 0.65 + n2 * 0.35);

    // Sinh ở miệng đỉnh đồng & tan loãng hoàn toàn ở đỉnh cột khói
    float birthFade = smoothstep(0.0, 0.14, vLife);
    float deathFade = pow(max(clamp(1.0 - vLife, 0.0, 1.0), 1e-4), 1.42);
    float nearFade = smoothstep(0.7, 2.2, vDist);

    float alpha = radial * mix(0.35, 1.15, wisp) * birthFade * deathFade * uOpacity * nearFade;
    alpha *= mix(0.88, 1.08, uUe5Detail);
    if (alpha < 0.004) discard;

    // Chuyển sắc chiếu sáng đỉnh khói (trời/nắng) và gốc ấm (than trầm ban đêm)
    float topGrad = clamp(vUv.y * 0.55 + 0.35, 0.0, 1.0);
    vec3 litDay = mix(uColor * 0.84, mix(uSkyColor, uSunColor, 0.62) * uColor, topGrad * 0.72);
    float emberWarm = (1.0 - smoothstep(0.0, 0.38, vLife)) * uLanternPower;
    vec3 col = mix(litDay, litDay * 0.52 + vec3(0.95, 0.54, 0.22) * emberWarm * 0.65, clamp(uLanternPower * 0.85, 0.0, 0.85));

    gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.65));
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const MIST_VERT = /* glsl */ `
  uniform float uTime;
  attribute float aSeed;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  #include <fog_pars_vertex>

  void main() {
    vUv = uv;
    vSeed = aSeed;

    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif

    mat4 fullMat = modelMatrix * instMat;
    vec4 worldCenter = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    float scaleX = length(fullMat[0].xyz);
    float scaleY = length(fullMat[1].xyz);

    vec4 viewCenter = viewMatrix * worldCenter;
    viewCenter.xy += position.xy * vec2(scaleX, scaleY);
    vDist = -viewCenter.z;

    vec4 mvPosition = viewCenter;
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

const MIST_FRAG = /* glsl */ `
  uniform float uTime;
  uniform float uOpacity;
  uniform vec3 uSkyColor;
  uniform vec3 uSunColor;
  uniform vec3 uFogTint;
  uniform float uLanternPower;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  #include <fog_pars_fragment>

  float mistHash(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.12);
    return fract(p.x * p.y);
  }

  float mistNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mistHash(i), mistHash(i + vec2(1.0, 0.0)), u.x),
      mix(mistHash(i + vec2(0.0, 1.0)), mistHash(i + vec2(1.0, 1.0)), u.x),
      u.y
    );
  }

  void main() {
    vec2 centered = (vUv - 0.5) * 2.0;
    float r = length(centered * vec2(0.85, 1.15));
    float radial = pow(max(clamp(1.0 - r, 0.0, 1.0), 1e-4), 2.1);
    if (r >= 0.995 || radial < 0.004) discard;

    float n1 = mistNoise(centered * 2.2 + vec2(vSeed * 7.1 + uTime * 0.045, uTime * 0.02));
    float n2 = mistNoise(centered * 4.1 - vec2(uTime * 0.035, vSeed * 4.3));
    float cloud = smoothstep(0.22, 0.88, n1 * 0.65 + n2 * 0.35);

    float nearFade = smoothstep(4.5, 16.0, vDist);
    float farFade = 1.0 - smoothstep(130.0, 260.0, vDist);
    float alpha = radial * mix(0.45, 1.1, cloud) * uOpacity * nearFade * farFade;
    if (alpha < 0.004) discard;

    vec3 mistDay = mix(uFogTint, mix(uSkyColor, uSunColor, 0.28), 0.32);
    vec3 mistNight = mistDay * 0.34 + vec3(0.08, 0.10, 0.16) * uLanternPower;
    vec3 col = mix(mistDay, mistNight, clamp(uLanternPower, 0.0, 1.0));

    gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.42));
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const HOA_DANG_FLAME_VERT = /* glsl */ `
  uniform float uTime;
  attribute float aSeed;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  void main() {
    vUv = uv;
    vSeed = aSeed;

    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif

    mat4 fullMat = modelMatrix * instMat;
    vec4 worldCenter = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    float scaleX = length(fullMat[0].xyz);
    float scaleY = length(fullMat[1].xyz);

    // Billboard trục đứng giữ ngọn lửa thẳng tự nhiên + rung rinh theo gió
    vec3 camRight = normalize(vec3(viewMatrix[0][0], viewMatrix[1][0], viewMatrix[2][0]));
    vec3 upAxis = vec3(0.0, 1.0, 0.0);
    float sway = sin(uTime * 6.8 + aSeed * 5.3) * 0.015 * uv.y;
    vec3 worldPos = worldCenter.xyz
      + camRight * (position.x * scaleX + sway)
      + upAxis * (position.y * scaleY);

    vec4 mvPosition = viewMatrix * vec4(worldPos, 1.0);
    vDist = -mvPosition.z;
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const HOA_DANG_FLAME_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uTime;
  uniform float uLanternPower;
  uniform float uUe5Detail;

  varying vec2 vUv;
  varying float vSeed;
  varying float vDist;

  void main() {
    // Dáng ngọn nến giọt lửa thon nhọn mềm mại
    float y = clamp(vUv.y, 0.0, 1.0);
    float flutter = sin(uTime * 9.5 + vSeed * 7.1) * 0.07 * y;
    float x = (vUv.x - 0.5) * 2.0 + flutter;
    float widthAtY = mix(0.68, 0.06, pow(max(y, 1e-4), 0.85));
    float flameShape = length(vec2(x / max(widthAtY, 0.04), (y - 0.34) * 1.35));

    float outerGlow = exp(-flameShape * flameShape * 3.8) * (1.0 - smoothstep(0.62, 1.02, flameShape));
    float core = 1.0 - smoothstep(0.18, 0.55, flameShape);
    if (outerGlow < 0.008) discard;

    float flicker = 0.88 + 0.12 * sin(uTime * 8.4 + vSeed * 4.7);
    float nightGain = mix(0.65, 2.25 * mix(0.85, 1.15, uUe5Detail), smoothstep(0.05, 0.45, uLanternPower));
    vec3 outerCol = mix(vec3(1.0, 0.42, 0.08), uColor, 0.65);
    vec3 coreCol = vec3(1.65, 1.48, 0.96);
    vec3 col = mix(outerCol, coreCol, core) * nightGain * flicker;

    float fogFade = exp(-max(vDist - 30.0, 0.0) * 0.006);
    float alpha = clamp((outerGlow * 0.85 + core * 0.95) * fogFade, 0.0, 1.0);

    gl_FragColor = vec4(col * alpha, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

const HOA_DANG_WATER_GLOW_VERT = /* glsl */ `
  attribute float aSeed;

  varying vec3 vWorldPos;
  varying vec3 vCenterPos;
  varying float vSeed;
  varying float vDist;

  void main() {
    vSeed = aSeed;
    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif
    mat4 fullMat = modelMatrix * instMat;
    vec4 centerPos = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    vec4 worldPos = fullMat * vec4(position, 1.0);
    vCenterPos = centerPos.xyz;
    vWorldPos = worldPos.xyz;

    vec4 mvPosition = viewMatrix * worldPos;
    vDist = -mvPosition.z;
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const HOA_DANG_WATER_GLOW_FRAG = /* glsl */ `
  uniform float uTime;
  uniform float uLanternPower;
  uniform float uUe5Detail;
  uniform vec3 uColor;

  varying vec3 vWorldPos;
  varying vec3 vCenterPos;
  varying float vSeed;
  varying float vDist;

  void main() {
    float activePower = smoothstep(0.02, 0.42, uLanternPower);
    if (activePower < 0.01) discard;

    vec2 d = vWorldPos.xz - vCenterPos.xz;
    float r = length(d);
    float edgeMask = 1.0 - smoothstep(0.95, 1.85, r);
    if (edgeMask < 0.005) discard;

    // Ánh sáng tỏa tròn ngay quanh đài hoa sen trên mặt nước
    float poolGlow = exp(-r * r * 3.1);

    // Vệt ánh hắt gợn sóng kéo dài theo phương nhìn của camera (giảm khi nhìn thẳng từ trên cao)
    vec2 viewXZ = cameraPosition.xz - vCenterPos.xz;
    float viewLen = length(viewXZ);
    vec2 toCam = viewLen > 1e-3 ? viewXZ / viewLen : vec2(0.0, 1.0);
    float lowView = 1.0 - smoothstep(4.0, 48.0, max(cameraPosition.y - vCenterPos.y, 0.0));

    float along = dot(d, toCam);
    float perp = d.x * (-toCam.y) + d.y * toCam.x;
    float trailLen = smoothstep(-0.32, 0.16, along) * exp(-max(along, 0.0) * mix(2.2, 0.95, lowView));
    float trailNarrow = exp(-(perp * perp) / (0.042 + max(along, 0.0) * 0.15));

    // Giao thoa gợn sóng Sông Hương tách dải lấp lánh sắc nét ở chế độ UE5
    float wA = sin(dot(vWorldPos.xz, vec2(0.31, 0.14)) * 3.8 - uTime * 1.65 + vSeed);
    float wB = cos(dot(vWorldPos.xz, vec2(0.66, -0.92)) * 4.6 - uTime * 2.15 - vSeed * 0.7);
    float rippleWave = 0.5 + 0.5 * (0.62 * wA + 0.38 * wB);
    float glint = smoothstep(mix(0.34, 0.54, uUe5Detail), 0.95, rippleWave);
    float waterTrail = trailLen * trailNarrow * (0.22 + 1.25 * glint) * (0.35 + 0.65 * lowView);

    float flicker = 0.90 + 0.10 * sin(uTime * 7.6 + vSeed * 3.1);
    float fogFade = exp(-max(vDist - 35.0, 0.0) * 0.0045);

    float lum = (poolGlow * 0.42 + waterTrail * 0.92) * edgeMask * activePower * flicker * fogFade;
    lum *= mix(0.80, 1.22, uUe5Detail);
    if (lum < 0.004) discard;

    vec3 warmCore = mix(uColor, vec3(1.25, 0.85, 0.34), clamp(glint * 0.65 + poolGlow * 0.35, 0.0, 1.0));
    gl_FragColor = vec4(warmCore * lum, clamp(lum, 0.0, 1.0));
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

const SPLASH_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform float uIsRain;

  varying vec2 vUv;
  varying float vDist;
  #include <fog_pars_fragment>

  void main() {
    vec2 d = (vUv - 0.5) * 2.0;
    float r = length(d);
    float soft = pow(max(clamp(1.0 - r, 0.0, 1.0), 1e-4), mix(1.8, 1.25, uIsRain));
    if (r >= 0.995 || soft < 0.01) discard;

    float glint = mix(1.0, 1.35 * exp(-r * r * 5.0) + 0.65, uIsRain);
    float fogFade = exp(-max(vDist - 14.0, 0.0) * 0.03);
    float alpha = soft * uOpacity * fogFade;

    gl_FragColor = vec4(uColor * glint, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    #include <fog_fragment>
  }
`;

const SPLASH_VERT = /* glsl */ `
  varying vec2 vUv;
  varying float vDist;
  #include <fog_pars_vertex>

  void main() {
    vUv = uv;
    mat4 instMat = mat4(1.0);
    #ifdef USE_INSTANCING
      instMat = instanceMatrix;
    #endif
    mat4 fullMat = modelMatrix * instMat;
    vec4 worldCenter = fullMat * vec4(0.0, 0.0, 0.0, 1.0);
    float scale = length(fullMat[0].xyz);

    vec4 viewCenter = viewMatrix * worldCenter;
    viewCenter.xy += position.xy * scale;
    vDist = -viewCenter.z;
    vec4 mvPosition = viewCenter;
    gl_Position = projectionMatrix * mvPosition;
    #include <fog_vertex>
  }
`;

function createCrossedQuadGeometry(width, height) {
  const hw = width * 0.5;
  const hh = height * 0.5;
  const positions = new Float32Array([
    -hw, -hh, 0, hw, -hh, 0, hw, hh, 0, -hw, hh, 0,
    0, -hh, -hw, 0, -hh, hw, 0, hh, hw, 0, hh, -hw,
  ]);
  const uvs = new Float32Array([
    0, 0, 1, 0, 1, 1, 0, 1,
    0, 0, 1, 0, 1, 1, 0, 1,
  ]);
  const normals = new Float32Array([
    0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1,
    1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0,
  ]);
  const indices = [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7];
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geo.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
  geo.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  geo.setIndex(indices);
  return geo;
}

function makeFogUniforms(extra) {
  return {
    fogDensity: { value: 0.00025 },
    fogNear: { value: 1 },
    fogFar: { value: 2000 },
    fogColor: { value: new THREE.Color(0xcbd5df) },
    ...extra,
  };
}

function attachCompatColorOpacity(mat, colorUniform, opacityUniform = null) {
  if (colorUniform) {
    mat.color = colorUniform.value;
  }
  if (opacityUniform) {
    Object.defineProperty(mat, "opacity", {
      configurable: true,
      enumerable: true,
      get: () => opacityUniform.value,
      set: (v) => {
        opacityUniform.value = Number(v);
      },
    });
  }
  return mat;
}

export class HueEnvironmentPhysicsEngine {
  constructor({ scene, camera, huePbr }) {
    this.scene = scene;
    this.camera = camera;
    this.huePbr = huePbr;

    this.group = new THREE.Group();
    this.group.name = "HUE_ENV_PHYSICS_FX";
    this.scene.add(this.group);

    this.simTime = 0;
    this.weather = "clear"; // "clear" | "rain" | "mist"
    this.quality = "balanced";
    this.lanternPower = 0;
    this.wetness = 0;
    this.targetWetness = 0;
    this.wetPatchedMats = new WeakSet();

    this.particleCount = 0;
    this.particleStates = [];
    this.splashPool = [];
    this.splashCursor = 0;

    this.hoaDangItems = [];
    this.incensePlumes = [];
    this.banners = [];

    this._dummy = new THREE.Object3D();
    this._colorA = new THREE.Color();
    this._tmpColor = new THREE.Color();
    this._tmpVec3 = new THREE.Vector3();
    this._cachedDirLight = null;
    this._sunDirSearched = false;
    this._hasSunOverride = false;
    this._sunOverride = {
      sunDir: null,
      sunColor: null,
      skyColor: null,
      groundBounce: null,
      sunElevation: null,
    };

    // Tập uniform khí quyển dùng chung cho cờ lụa & toàn bộ hệ hạt
    this._envUniforms = {
      uSunDir: { value: new THREE.Vector3(0.38, 0.72, 0.58).normalize() },
      uSunColor: { value: new THREE.Color(0xfff2d6) },
      uSkyColor: { value: new THREE.Color(0x6da6db) },
      uGroundBounce: { value: new THREE.Color(0xc97b52) },
      uFogTint: { value: new THREE.Color(0xcbd5df) },
      uSunElevation: { value: 38.0 },
      uLanternPower: { value: 0.0 },
      uWeatherMix: { value: 0.0 },
      uUe5Detail: { value: 0.55 },
      uSimTime: { value: 0.0 },
    };

    this._buildWeatherParticles();
    this._buildIncenseSmokeSystem();
    this._buildRiverHoaDangAndBanners();
    this._buildFootstepSplashPool();
    this._syncLiveAtmosphere();
  }

  _getQualityDetailFactor(presetKey = this.quality) {
    if (presetKey === "fast") return 0.25;
    if (presetKey === "ue5") return 1.0;
    if (presetKey === "cinematic") return 0.90;
    if (presetKey === "high") return 0.78;
    return 0.55;
  }

  _buildWeatherParticles() {
    // 1. Hệ mưa Cố đô (1400 vệt mảnh chữ X thuôn mềm hai đầu quanh camera)
    const rainCount = 1400;
    const rainGeo = createCrossedQuadGeometry(0.022, 1.32);
    const rainUniforms = makeFogUniforms({
      uColor: { value: new THREE.Color(0xc8ddf0) },
      uOpacity: { value: 0.36 },
      uSunColor: this._envUniforms.uSunColor,
      uSkyColor: this._envUniforms.uSkyColor,
      uLanternPower: this._envUniforms.uLanternPower,
      uUe5Detail: this._envUniforms.uUe5Detail,
    });
    this.rainMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: rainUniforms,
        vertexShader: RAIN_VERT,
        fragmentShader: RAIN_FRAG,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
        fog: true,
      }),
      rainUniforms.uColor,
      rainUniforms.uOpacity
    );
    this.rainMesh = new THREE.InstancedMesh(rainGeo, this.rainMat, rainCount);
    this.rainMesh.frustumCulled = false;
    this.rainMesh.visible = false;
    this.group.add(this.rainMesh);

    this.rainSeeds = [];
    for (let i = 0; i < rainCount; i++) {
      this.rainSeeds.push({
        ox: (Math.random() - 0.5) * 68,
        oy: Math.random() * 28,
        oz: (Math.random() - 0.5) * 68,
        speed: 17.5 + Math.random() * 6.5,
        yaw: Math.random() * Math.PI,
      });
    }

    // 2. Hoa Đại & Phượng vĩ bay trong nắng gió (Clear) với SDF cánh hoa khử răng cưa
    const blossomCount = 260;
    const blossomGeo = new THREE.PlaneGeometry(0.16, 0.11);
    const blossomUniforms = makeFogUniforms({
      uOpacity: { value: 0.90 },
      uSunDir: this._envUniforms.uSunDir,
      uSunColor: this._envUniforms.uSunColor,
      uSkyColor: this._envUniforms.uSkyColor,
      uLanternPower: this._envUniforms.uLanternPower,
    });
    this.blossomMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: blossomUniforms,
        vertexShader: BLOSSOM_VERT,
        fragmentShader: BLOSSOM_FRAG,
        side: THREE.DoubleSide,
        transparent: true,
        depthWrite: false,
        fog: true,
      }),
      null,
      blossomUniforms.uOpacity
    );
    this.blossomMesh = new THREE.InstancedMesh(blossomGeo, this.blossomMat, blossomCount);
    this.blossomMesh.frustumCulled = false;
    this.group.add(this.blossomMesh);

    this.blossomSeeds = [];
    const petalPalette = [0xf7eed7, 0xf5d678, 0xe8613c, 0xf2a794];
    for (let i = 0; i < blossomCount; i++) {
      this._colorA.setHex(petalPalette[i % petalPalette.length]);
      this.blossomMesh.setColorAt(i, this._colorA);
      this.blossomSeeds.push({
        ox: (Math.random() - 0.5) * 76,
        oy: Math.random() * 14 + 0.5,
        oz: (Math.random() - 0.5) * 76,
        phase: Math.random() * Math.PI * 2,
        fallSpeed: 0.65 + Math.random() * 0.55,
        swirlRad: 0.8 + Math.random() * 1.4,
      });
    }
    if (this.blossomMesh.instanceColor) this.blossomMesh.instanceColor.needsUpdate = true;

    // 3. Đom đóm vườn Ngự Uyển & Bờ Sông Hương về đêm (hào quang mềm mịn HDR)
    const fireflyCount = 140;
    const ffGeo = new THREE.PlaneGeometry(0.24, 0.24);
    const ffSeedsAttr = new Float32Array(fireflyCount);
    this.fireflySeeds = [];
    for (let i = 0; i < fireflyCount; i++) {
      const ph = Math.random() * Math.PI * 2;
      ffSeedsAttr[i] = ph;
      this.fireflySeeds.push({
        ox: (Math.random() - 0.5) * 90,
        oy: 0.6 + Math.random() * 4.5,
        oz: (Math.random() - 0.5) * 90,
        phase: ph,
      });
    }
    ffGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(ffSeedsAttr, 1));

    const ffUniforms = {
      uColor: { value: new THREE.Color(0xd9ff73) },
      uOpacity: { value: 0.88 },
      uRotateBySeed: { value: 0.0 },
      uUe5Detail: this._envUniforms.uUe5Detail,
    };
    this.fireflyMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: ffUniforms,
        vertexShader: BILLBOARD_SPRITE_VERT,
        fragmentShader: FIREFLY_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
      ffUniforms.uColor,
      ffUniforms.uOpacity
    );
    this.fireflyMesh = new THREE.InstancedMesh(ffGeo, this.fireflyMat, fireflyCount);
    this.fireflyMesh.frustumCulled = false;
    this.fireflyMesh.visible = false;
    this.group.add(this.fireflyMesh);

    // 4. Sương bảng lảng là mặt Hồ Thái Dịch, Hào Kim Thủy & Sông Hương (chế độ mist / sớm sương)
    const mistCount = 96;
    const mistGeo = new THREE.PlaneGeometry(1.0, 1.0);
    const mistSeedsAttr = new Float32Array(mistCount);
    this.mistSeeds = [];
    for (let i = 0; i < mistCount; i++) {
      let mx, mz, my;
      if (i < 24) {
        // Hồ Thái Dịch
        mx = ((i % 6) - 2.5) * 18 + (Math.random() - 0.5) * 8;
        mz = 92 + Math.floor(i / 6) * 11 + (Math.random() - 0.5) * 6;
        my = 0.65 + Math.random() * 1.1;
      } else if (i < 60) {
        // Bờ Sông Hương & Bến Ngự
        mx = -165 + ((i - 24) / 36) * 330 + (Math.random() - 0.5) * 14;
        mz = 635 + Math.random() * 95;
        my = 0.75 + Math.random() * 1.45;
      } else {
        // Vùng lân cận camera
        mx = (Math.random() - 0.5) * 85;
        mz = (Math.random() - 0.5) * 85;
        my = 0.8 + Math.random() * 1.5;
      }
      const seed = Math.random() * 10.0;
      mistSeedsAttr[i] = seed;
      this.mistSeeds.push({
        baseX: mx,
        baseY: my,
        baseZ: mz,
        aroundCam: i >= 60,
        scaleX: 14.0 + Math.random() * 11.0,
        scaleY: 4.5 + Math.random() * 3.5,
        phase: Math.random() * Math.PI * 2,
        seed,
      });
    }
    mistGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(mistSeedsAttr, 1));

    const mistUniforms = makeFogUniforms({
      uTime: this._envUniforms.uSimTime,
      uOpacity: { value: 0.24 },
      uSkyColor: this._envUniforms.uSkyColor,
      uSunColor: this._envUniforms.uSunColor,
      uFogTint: this._envUniforms.uFogTint,
      uLanternPower: this._envUniforms.uLanternPower,
    });
    this.mistMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: mistUniforms,
        vertexShader: MIST_VERT,
        fragmentShader: MIST_FRAG,
        transparent: true,
        depthWrite: false,
        fog: true,
      }),
      null,
      mistUniforms.uOpacity
    );
    this.mistMesh = new THREE.InstancedMesh(mistGeo, this.mistMat, mistCount);
    this.mistMesh.frustumCulled = false;
    this.mistMesh.visible = false;
    this.group.add(this.mistMesh);
  }

  _buildIncenseSmokeSystem() {
    // Đỉnh đồng & Lư hương lớn trong hệ tọa độ v2_satellite_1to1 (Đo đạc trực tiếp từ GLB)
    const anchorsPlan = [
      { x: -9.5, y: -22.2, z: 2.0 },    // Vạc Đồng Hữu - Sân Đại Triều Điện Thái Hòa (T04)
      { x: 9.5, y: -22.2, z: 2.0 },     // Vạc Đồng Tả - Sân Đại Triều Điện Thái Hòa (T04)
      { x: -11.4, y: -146.8, z: 1.65 }, // Vạc Đồng Hữu - Sân Ngọ Môn (T02)
      { x: 11.4, y: -146.8, z: 1.65 },  // Vạc Đồng Tả - Sân Ngọ Môn (T02)
      { x: -227.5, y: -63.7, z: 1.35 }, // Đỉnh Hương Thế Tổ Miếu (T09)
      { x: -227.5, y: -88.35, z: 1.85 },// Cao Đỉnh - Cửu Đỉnh (T09)
    ];

    const puffsPerAnchor = 24;
    const totalPuffs = anchorsPlan.length * puffsPerAnchor;
    const smokeGeo = new THREE.PlaneGeometry(1.0, 1.0);
    this.smokeLifeAttr = new THREE.InstancedBufferAttribute(new Float32Array(totalPuffs), 1);
    const smokeSeeds = new Float32Array(totalPuffs);

    anchorsPlan.forEach((a, aIdx) => {
      for (let k = 0; k < puffsPerAnchor; k++) {
        const idx = aIdx * puffsPerAnchor + k;
        const seed = (aIdx * 0.37 + k * 0.6180339) % 1.0;
        smokeSeeds[idx] = seed;
        this.incensePlumes.push({
          baseX: a.x,
          baseY: a.z,
          baseZ: -a.y,
          phase: k / puffsPerAnchor + aIdx * 0.13,
          swirl: aIdx * 1.15 + k * 0.72,
          seed,
        });
      }
    });

    smokeGeo.setAttribute("aLife", this.smokeLifeAttr);
    smokeGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(smokeSeeds, 1));

    const smokeUniforms = makeFogUniforms({
      uTime: this._envUniforms.uSimTime,
      uColor: { value: new THREE.Color(0xe6dfd3) },
      uOpacity: { value: 0.24 },
      uSunColor: this._envUniforms.uSunColor,
      uSkyColor: this._envUniforms.uSkyColor,
      uLanternPower: this._envUniforms.uLanternPower,
      uUe5Detail: this._envUniforms.uUe5Detail,
    });
    this.smokeMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: smokeUniforms,
        vertexShader: INCENSE_SMOKE_VERT,
        fragmentShader: INCENSE_SMOKE_FRAG,
        transparent: true,
        depthWrite: false,
        fog: true,
      }),
      smokeUniforms.uColor,
      smokeUniforms.uOpacity
    );
    this.smokeMesh = new THREE.InstancedMesh(smokeGeo, this.smokeMat, totalPuffs);
    this.smokeMesh.frustumCulled = false;
    this.group.add(this.smokeMesh);
  }

  _buildRiverHoaDangAndBanners() {
    // 1. 64 Đèn Hoa Đăng thả trôi bập bềnh theo lực đẩy Archimedes trên Sông Hương (+0.04m) & Hồ Thái Dịch (+0.06m)
    const total = 64;
    const petalGeo = new THREE.CylinderGeometry(0.28, 0.15, 0.16, 10);
    this.hoaDangPetalMat = new THREE.MeshStandardMaterial({
      color: 0xf28fa8,
      roughness: 0.42,
      emissive: new THREE.Color(0xff7c38),
      emissiveIntensity: 0.18,
    });

    const flameGeo = new THREE.PlaneGeometry(0.24, 0.34);
    flameGeo.translate(0, 0.13, 0);
    const flameSeeds = new Float32Array(total);
    for (let i = 0; i < total; i++) flameSeeds[i] = i * 0.77;
    flameGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(flameSeeds, 1));

    const flameUniforms = {
      uColor: { value: new THREE.Color(0xffd269) },
      uTime: this._envUniforms.uSimTime,
      uLanternPower: this._envUniforms.uLanternPower,
      uUe5Detail: this._envUniforms.uUe5Detail,
    };
    this.hoaDangFlameMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: flameUniforms,
        vertexShader: HOA_DANG_FLAME_VERT,
        fragmentShader: HOA_DANG_FLAME_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
      flameUniforms.uColor
    );

    // Ánh hắt hoa đăng xuống gợn sóng mặt Sông Hương & Hồ Thái Dịch
    const glowGeo = new THREE.PlaneGeometry(3.8, 3.8);
    glowGeo.rotateX(-Math.PI * 0.5);
    glowGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(flameSeeds, 1));

    const glowUniforms = {
      uTime: this._envUniforms.uSimTime,
      uLanternPower: this._envUniforms.uLanternPower,
      uUe5Detail: this._envUniforms.uUe5Detail,
      uColor: { value: new THREE.Color(0xff9b3d) },
    };
    this.hoaDangGlowMat = new THREE.ShaderMaterial({
      uniforms: glowUniforms,
      vertexShader: HOA_DANG_WATER_GLOW_VERT,
      fragmentShader: HOA_DANG_WATER_GLOW_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      polygonOffset: true,
      polygonOffsetFactor: -1,
      polygonOffsetUnits: -2,
    });

    this.hoaDangPetals = new THREE.InstancedMesh(petalGeo, this.hoaDangPetalMat, total);
    this.hoaDangFlames = new THREE.InstancedMesh(flameGeo, this.hoaDangFlameMat, total);
    this.hoaDangWaterGlow = new THREE.InstancedMesh(glowGeo, this.hoaDangGlowMat, total);
    this.hoaDangPetals.frustumCulled = false;
    this.hoaDangFlames.frustumCulled = false;
    this.hoaDangWaterGlow.frustumCulled = false;
    this.group.add(this.hoaDangPetals, this.hoaDangFlames, this.hoaDangWaterGlow);

    for (let i = 0; i < total; i++) {
      const inLake = i < 16;
      let planX, planY, waterZ;
      if (inLake) {
        // Hồ Thái Dịch (T03 v2: x ±12..±48, y -111..-79, mặt nước GLB y = +0.05m)
        const side = i % 2 === 0 ? 1 : -1;
        planX = side * (12 + ((i * 7) % 36));
        planY = -111 + ((i * 11) % 32);
        waterZ = 0.06;
      } else {
        // Dòng Sông Hương (T29 v2: x -150..+150, y -740..-625, mặt nước GLB y = 0.0..0.06m)
        planX = -150 + ((i * 37) % 300);
        planY = -740 + ((i * 23) % 115);
        waterZ = 0.04;
      }
      this.hoaDangItems.push({
        baseX: planX,
        waterY: waterZ,
        baseZ: -planY,
        driftSpeed: inLake ? 0.12 : 0.42 + (i % 5) * 0.08,
        phase: i * 0.77,
        isRiver: !inLake,
      });
    }

    // 2. Đại Kỳ Hoàng Thành trên đỉnh Cột Cờ Kỳ Đài (0, -326.1, Z_flag ~ 44.5m) & 2 Cờ Phướn Bến Ngự
    const createBanner = (planX, planY, baseElev, width, height, colA, colB, bannerType = 0, phaseOffset = 0) => {
      const segX = bannerType > 0.5 ? 16 : 34;
      const segY = bannerType > 0.5 ? 22 : 20;
      const geo = new THREE.PlaneGeometry(width, height, segX, segY);
      geo.translate(width * 0.5, 0, 0); // neo mép trái x=0 sát thân cột
      const uniforms = makeFogUniforms({
        uTime: { value: 0 },
        uWindStrength: { value: 1.0 },
        uColorA: { value: new THREE.Color(colA) },
        uColorB: { value: new THREE.Color(colB) },
        uLanternPower: this._envUniforms.uLanternPower,
        uBannerSize: { value: new THREE.Vector2(width, height) },
        uBannerPhase: { value: phaseOffset },
        uBannerType: { value: bannerType },
        uSunDir: this._envUniforms.uSunDir,
        uSunColor: this._envUniforms.uSunColor,
        uSkyColor: this._envUniforms.uSkyColor,
        uGroundBounce: this._envUniforms.uGroundBounce,
        uSunElevation: this._envUniforms.uSunElevation,
        uWeatherMix: this._envUniforms.uWeatherMix,
        uUe5Detail: this._envUniforms.uUe5Detail,
      });
      const mat = new THREE.ShaderMaterial({
        uniforms,
        vertexShader: WIND_BANNER_VERT,
        fragmentShader: WIND_BANNER_FRAG,
        side: THREE.DoubleSide,
        fog: true,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(planX, baseElev, -planY);
      mesh.rotation.y = Math.PI * 0.18; // hướng gió Đông Nam
      mesh.frustumCulled = false;
      this.group.add(mesh);
      this.banners.push({ mesh, uniforms });
    };

    // Đại Kỳ trên Kỳ Đài (T01 v2: cột tại 0, -326.1)
    createBanner(0.15, -326.1, 44.5, 5.4, 3.4, 0xf2bf24, 0xb8241c, 0.0, 0.0);
    // Hai cờ phướn trên hai cột cờ Nghi Môn Bến Ngự (V05_CotCo_PhuongKy_2/3 T29)
    createBanner(-9.2, -599.8, 5.0, 1.35, 3.2, 0xe8b223, 0xa82018, 1.0, 1.85);
    createBanner(9.2, -599.8, 5.0, 1.35, 3.2, 0xe8b223, 0xa82018, 1.0, 3.90);
  }

  _buildFootstepSplashPool() {
    const cap = 48;
    const geo = new THREE.PlaneGeometry(0.16, 0.16);
    const splashUniforms = makeFogUniforms({
      uColor: { value: new THREE.Color(0xd8cdb8) },
      uOpacity: { value: 0.7 },
      uIsRain: { value: 0.0 },
    });
    this.splashMat = attachCompatColorOpacity(
      new THREE.ShaderMaterial({
        uniforms: splashUniforms,
        vertexShader: SPLASH_VERT,
        fragmentShader: SPLASH_FRAG,
        transparent: true,
        depthWrite: false,
        fog: true,
      }),
      splashUniforms.uColor,
      splashUniforms.uOpacity
    );
    this.splashMesh = new THREE.InstancedMesh(geo, this.splashMat, cap);
    this.splashMesh.frustumCulled = false;
    this.splashMesh.count = 0;
    this.group.add(this.splashMesh);

    for (let i = 0; i < cap; i++) {
      this.splashPool.push({
        active: false,
        life: 0,
        maxLife: 0.45,
        x: 0,
        y: 0,
        z: 0,
        vx: 0,
        vy: 0,
        vz: 0,
        scale: 1,
      });
    }
  }

  _findSceneDirectionalLight() {
    if (this._sunDirSearched || !this.scene || typeof this.scene.traverse !== "function") {
      return this._cachedDirLight;
    }
    this._sunDirSearched = true;
    this.scene.traverse((obj) => {
      if (!this._cachedDirLight && obj && obj.isDirectionalLight) {
        this._cachedDirLight = obj;
      }
    });
    return this._cachedDirLight;
  }

  _computeSunStateFromHour(hour) {
    const h = THREE.MathUtils.clamp(Number(hour), 5.5, 20.5);
    const latRad = THREE.MathUtils.degToRad(16.46879);
    const declRad = THREE.MathUtils.degToRad(12.0);
    const hourAngle = THREE.MathUtils.degToRad((h - 12.0) * 15.0);
    const sinAlt = Math.sin(latRad) * Math.sin(declRad) + Math.cos(latRad) * Math.cos(declRad) * Math.cos(hourAngle);
    const alt = Math.asin(THREE.MathUtils.clamp(sinAlt, -0.99, 0.99));
    const cosAz = (Math.sin(declRad) - Math.sin(alt) * Math.sin(latRad)) / (Math.cos(alt) * Math.cos(latRad) + 1e-6);
    let az = Math.acos(THREE.MathUtils.clamp(cosAz, -1, 1));
    if (hourAngle > 0) az = 2 * Math.PI - az;
    const localAz = az - THREE.MathUtils.degToRad(324.8);
    const dir = new THREE.Vector3(
      Math.sin(localAz) * Math.cos(alt),
      Math.sin(alt),
      -Math.cos(localAz) * Math.cos(alt)
    ).normalize();
    return { dir, elevDeg: THREE.MathUtils.radToDeg(alt) };
  }

  _applySunColorFromElevation(elevDeg, outColor) {
    if (elevDeg < 0) {
      outColor.setHex(0x7c8eb8);
    } else if (elevDeg < 18) {
      const t = THREE.MathUtils.clamp(elevDeg / 18, 0, 1);
      outColor.setHex(0xff8e52).lerp(this._tmpColor.setHex(0xfff0cf), t);
    } else {
      outColor.setHex(0xfff4d6);
    }
  }

  _syncLiveAtmosphere() {
    const u = this._envUniforms;
    const atmo = this.huePbr?.atmosphere?.uniforms;
    const hasAtmoSun = Boolean(atmo?.hueSkySunDir?.value && atmo.hueSkySunDir.value.lengthSq() > 0.01);
    const hasUe5Sun = ue5Uniforms.uUe5SunDir.value.lengthSq() > 0.01;

    if (this._sunOverride.sunDir) {
      u.uSunDir.value.copy(this._sunOverride.sunDir).normalize();
      u.uSunElevation.value =
        this._sunOverride.sunElevation != null
          ? this._sunOverride.sunElevation
          : THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(u.uSunDir.value.y, -1, 1)));
    } else if (hasAtmoSun) {
      u.uSunDir.value.copy(atmo.hueSkySunDir.value).normalize();
      u.uSunElevation.value = THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(u.uSunDir.value.y, -1, 1)));
    } else if (hasUe5Sun) {
      u.uSunDir.value.copy(ue5Uniforms.uUe5SunDir.value).normalize();
      u.uSunElevation.value = THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(u.uSunDir.value.y, -1, 1)));
    } else {
      const dirLight = this._findSceneDirectionalLight();
      if (dirLight && dirLight.position.lengthSq() > 0.01) {
        u.uSunDir.value.copy(dirLight.position).normalize();
        u.uSunElevation.value = THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(u.uSunDir.value.y, -1, 1)));
      }
    }

    if (this._sunOverride.sunColor) {
      u.uSunColor.value.copy(this._sunOverride.sunColor);
    } else if (this._sunOverride.sunElevation != null) {
      this._applySunColorFromElevation(this._sunOverride.sunElevation, u.uSunColor.value);
    } else if (atmo?.hueSkySunColor?.value && hasAtmoSun) {
      u.uSunColor.value.copy(atmo.hueSkySunColor.value);
    } else if (hasUe5Sun) {
      u.uSunColor.value.copy(ue5Uniforms.uUe5SunColor.value);
    } else if (this.lanternPower > 0.1) {
      u.uSunColor.value.setHex(0xfff2d6).lerp(this._tmpColor.setHex(0x889bc4), THREE.MathUtils.clamp(this.lanternPower, 0, 1));
    }

    if (this._sunOverride.skyColor) {
      u.uSkyColor.value.copy(this._sunOverride.skyColor);
    } else if (atmo?.hueSkyMid?.value && atmo?.hueSkyTop?.value && hasAtmoSun) {
      u.uSkyColor.value.copy(atmo.hueSkyMid.value).lerp(atmo.hueSkyTop.value, 0.4);
    } else if (hasUe5Sun) {
      u.uSkyColor.value.copy(ue5Uniforms.uUe5SkyColor.value);
    }

    if (this._sunOverride.groundBounce) {
      u.uGroundBounce.value.copy(this._sunOverride.groundBounce);
    } else {
      u.uGroundBounce.value.copy(ue5Uniforms.uUe5GroundBounce.value);
    }

    if (atmo?.hueAirColor?.value) {
      u.uFogTint.value.copy(atmo.hueAirColor.value);
    } else if (this.scene?.fog?.color) {
      u.uFogTint.value.copy(this.scene.fog.color);
    }

    u.uLanternPower.value = this.lanternPower;
    u.uWeatherMix.value = this.weather === "rain" ? 1.0 : this.weather === "mist" ? 0.55 : 0.0;
    u.uUe5Detail.value = this._getQualityDetailFactor();
  }

  spawnFootstepBurst(worldPos, intensity = 0.8, count = 3) {
    if (!worldPos) return;
    const isRain = this.weather === "rain";
    for (let i = 0; i < count; i++) {
      const slot = this.splashPool[this.splashCursor];
      this.splashCursor = (this.splashCursor + 1) % this.splashPool.length;
      const ang = Math.random() * Math.PI * 2;
      const spd = (0.45 + Math.random() * 0.85) * intensity;
      slot.active = true;
      slot.life = 0;
      slot.maxLife = isRain ? 0.36 : 0.48;
      slot.x = worldPos.x + Math.cos(ang) * 0.14;
      slot.y = worldPos.y + 0.05;
      slot.z = worldPos.z + Math.sin(ang) * 0.14;
      slot.vx = Math.cos(ang) * spd;
      slot.vy = (isRain ? 1.45 : 0.85) * intensity;
      slot.vz = Math.sin(ang) * spd;
      slot.scale = (isRain ? 0.82 : 1.15) * (0.7 + Math.random() * 0.5);
    }
  }

  setWeather(mode) {
    const valid = ["clear", "rain", "mist"].includes(mode) ? mode : "clear";
    this.weather = valid;
    this.targetWetness = valid === "rain" ? 1.0 : valid === "mist" ? 0.25 : 0.0;
    this.rainMesh.visible = valid === "rain";
    this.splashMat.color.setHex(valid === "rain" ? 0xc2dfff : 0xd8cdb8);
    if (this.splashMat.uniforms?.uIsRain) {
      this.splashMat.uniforms.uIsRain.value = valid === "rain" ? 1.0 : 0.0;
    }
    this._syncLiveAtmosphere();
  }

  setQuality(presetKey) {
    this.quality = presetKey || "balanced";
    this._envUniforms.uUe5Detail.value = this._getQualityDetailFactor(this.quality);
  }

  syncEnvironment({
    lanternPower = 0,
    sunDir = null,
    sunColor = null,
    skyColor = null,
    groundBounce = null,
    sunElevation = null,
    sunElevDeg = null,
    hour = null,
    weather = null,
  } = {}) {
    this.lanternPower = lanternPower;
    if (weather && ["clear", "rain", "mist"].includes(weather) && weather !== this.weather) {
      this.setWeather(weather);
    }

    const elevParam = sunElevDeg != null ? sunElevDeg : sunElevation;
    if (sunDir) {
      this._sunOverride.sunDir = (this._sunOverride.sunDir || new THREE.Vector3()).copy(sunDir).normalize();
      this._sunOverride.sunElevation = Number.isFinite(elevParam) ? elevParam : null;
      this._hasSunOverride = true;
    } else if (Number.isFinite(elevParam)) {
      const elevRad = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(elevParam, -25, 89));
      const az = THREE.MathUtils.degToRad(35);
      this._sunOverride.sunDir = (this._sunOverride.sunDir || new THREE.Vector3()).set(
        Math.sin(az) * Math.cos(elevRad),
        Math.sin(elevRad),
        Math.cos(az) * Math.cos(elevRad)
      ).normalize();
      this._sunOverride.sunElevation = elevParam;
      this._hasSunOverride = true;
    } else if (Number.isFinite(hour)) {
      const computed = this._computeSunStateFromHour(hour);
      this._sunOverride.sunDir = (this._sunOverride.sunDir || new THREE.Vector3()).copy(computed.dir);
      this._sunOverride.sunElevation = computed.elevDeg;
      this._hasSunOverride = true;
    }

    if (sunColor) {
      this._sunOverride.sunColor = (this._sunOverride.sunColor || new THREE.Color()).copy(sunColor);
    }
    if (skyColor) {
      this._sunOverride.skyColor = (this._sunOverride.skyColor || new THREE.Color()).copy(skyColor);
    }
    if (groundBounce) {
      this._sunOverride.groundBounce = (this._sunOverride.groundBounce || new THREE.Color()).copy(groundBounce);
    }

    this._syncLiveAtmosphere();
  }

  _applyRainWetnessToTileMaterials() {
    if (!this.huePbr || !Array.isArray(this.huePbr.upgradedMaterials)) return;
    const w = this.wetness;
    for (let i = 0; i < this.huePbr.upgradedMaterials.length; i++) {
      const mat = this.huePbr.upgradedMaterials[i];
      if (!mat || !mat.isMeshStandardMaterial) continue;
      if (mat.userData._baseWetRough === undefined) {
        mat.userData._baseWetRough = mat.roughness;
        mat.userData._baseWetEnv = mat.envMapIntensity || 1.0;
      }
      const key = String(mat.userData.huePbrArchetype || mat.name || "").toLowerCase();
      if (/(granite|terracotta|stone_masonry|clay_roof|glazed_roof|paver|brick)/.test(key)) {
        mat.roughness = THREE.MathUtils.lerp(mat.userData._baseWetRough, Math.max(0.14, mat.userData._baseWetRough * 0.36), w);
        mat.envMapIntensity = THREE.MathUtils.lerp(mat.userData._baseWetEnv, mat.userData._baseWetEnv * 1.45, w);
      }
    }
  }

  update(dt, { isQaMode = false } = {}) {
    const step = Math.min(Math.max(dt, 0.001), 0.08);
    this.simTime += step;
    this._envUniforms.uSimTime.value = this.simTime;
    this._syncLiveAtmosphere();

    // 1. Chuyển mượt độ ướt sân gạch Bát Tràng & đá Thanh khi Mưa Huế
    if (Math.abs(this.wetness - this.targetWetness) > 0.005) {
      this.wetness += (this.targetWetness - this.wetness) * (1 - Math.exp(-1.4 * step));
      this._applyRainWetnessToTileMaterials();
    }

    // 2. Gió Đại Kỳ & Cờ Phướn
    const windStr = this.weather === "rain" ? 1.55 : this.weather === "mist" ? 0.62 : 1.08;
    for (let i = 0; i < this.banners.length; i++) {
      const u = this.banners[i].uniforms;
      u.uTime.value = this.simTime;
      u.uWindStrength.value = windStr;
    }

    // 3. 64 Đèn Hoa Đăng bập bềnh Archimedes + Ánh hắt mặt nước Sông Hương & Hồ Thái Dịch
    this.hoaDangFlameMat.color.setHex(this.lanternPower > 0.15 ? 0xffdb7a : 0xd49448);
    this.hoaDangPetalMat.emissiveIntensity = THREE.MathUtils.lerp(0.04, 0.72, THREE.MathUtils.clamp(this.lanternPower, 0, 1));
    this.hoaDangWaterGlow.visible = this.lanternPower > 0.02;

    for (let i = 0; i < this.hoaDangItems.length; i++) {
      const h = this.hoaDangItems[i];
      const driftX = h.isRiver
        ? ((this.simTime * h.driftSpeed + i * 19) % 360) - 180
        : h.baseX + Math.sin(this.simTime * 0.25 + h.phase) * 0.65;
      const driftZ = h.isRiver
        ? h.baseZ + Math.sin(this.simTime * 0.18 + h.phase) * 0.45
        : h.baseZ;
      const waveY = evalHueWaveHeight(driftX, driftZ, this.simTime, h.isRiver);
      const pitch = (evalHueWaveHeight(driftX, driftZ + 0.2, this.simTime, h.isRiver) - waveY) * 1.8;
      const roll = (evalHueWaveHeight(driftX + 0.2, driftZ, this.simTime, h.isRiver) - waveY) * 1.8;

      this._dummy.position.set(driftX, h.waterY + waveY + 0.04, driftZ);
      this._dummy.rotation.set(pitch, h.phase + this.simTime * 0.15, roll);
      this._dummy.scale.set(1, 1, 1);
      this._dummy.updateMatrix();
      this.hoaDangPetals.setMatrixAt(i, this._dummy.matrix);

      this._dummy.position.set(driftX, h.waterY + waveY + 0.10, driftZ);
      this._dummy.rotation.set(0, 0, 0);
      const fScale = this.lanternPower > 0.1 ? 0.95 + 0.22 * Math.sin(this.simTime * 9 + h.phase) : 0.45;
      this._dummy.scale.set(fScale, fScale * 1.25, fScale);
      this._dummy.updateMatrix();
      this.hoaDangFlames.setMatrixAt(i, this._dummy.matrix);

      if (this.hoaDangWaterGlow.visible) {
        this._dummy.position.set(driftX, h.waterY + waveY + 0.016, driftZ);
        this._dummy.rotation.set(pitch * 0.42, 0, roll * 0.42);
        this._dummy.scale.set(1, 1, 1);
        this._dummy.updateMatrix();
        this.hoaDangWaterGlow.setMatrixAt(i, this._dummy.matrix);
      }
    }
    this.hoaDangPetals.instanceMatrix.needsUpdate = true;
    this.hoaDangFlames.instanceMatrix.needsUpdate = true;
    if (this.hoaDangWaterGlow.visible) {
      this.hoaDangWaterGlow.instanceMatrix.needsUpdate = true;
    }

    // 4. Hạt môi trường (bỏ qua cập nhật dày đặc trong chế độ QA tĩnh nhanh)
    if (isQaMode) return;

    const cx = this.camera.position.x;
    const cy = this.camera.position.y;
    const cz = this.camera.position.z;

    // 4a. Mưa Cố đô
    if (this.weather === "rain") {
      const rSeeds = this.rainSeeds;
      const activeRain = this.quality === "fast" ? 500 : this.quality === "balanced" ? 950 : rSeeds.length;
      const rainGust = Math.sin(this.simTime * 0.9) * 0.035;
      this.rainMesh.count = activeRain;
      for (let i = 0; i < activeRain; i++) {
        const s = rSeeds[i];
        const yFall = ((s.oy - this.simTime * s.speed) % 28 + 28) % 28;
        const px = cx + s.ox + Math.sin(this.simTime * 0.9) * 1.2;
        const pz = cz + s.oz + 1.4 * ((28 - yFall) / 28);
        this._dummy.position.set(px, Math.max(-2.2, cy - 6.0 + yFall), pz);
        this._dummy.rotation.set(0.14 + rainGust, s.yaw, -0.06);
        this._dummy.scale.set(1, 1, 1);
        this._dummy.updateMatrix();
        this.rainMesh.setMatrixAt(i, this._dummy.matrix);
      }
      this.rainMesh.instanceMatrix.needsUpdate = true;
    }

    // 4b. Hoa Đại & Phượng rơi trong Nắng gió ban ngày
    const showBlossoms = this.weather !== "rain" && this.lanternPower < 0.7;
    this.blossomMesh.visible = showBlossoms;
    if (showBlossoms) {
      const bSeeds = this.blossomSeeds;
      const activeB = this.quality === "fast" ? 90 : this.quality === "balanced" ? 180 : bSeeds.length;
      this.blossomMesh.count = activeB;
      for (let i = 0; i < activeB; i++) {
        const s = bSeeds[i];
        const yCycle = ((s.oy - this.simTime * s.fallSpeed) % 14 + 14) % 14;
        const swayX = Math.sin(this.simTime * 1.4 + s.phase) * s.swirlRad;
        const swayZ = Math.cos(this.simTime * 1.1 + s.phase) * s.swirlRad;
        this._dummy.position.set(cx + s.ox + swayX, Math.max(0.15, Math.min(cy + 3, 18) - 10 + yCycle), cz + s.oz + swayZ);
        this._dummy.rotation.set(this.simTime * 1.8 + s.phase, this.simTime * 1.2 + s.phase * 0.5, Math.sin(this.simTime * 1.5 + s.phase) * 0.8);
        this._dummy.scale.set(1, 1, 1);
        this._dummy.updateMatrix();
        this.blossomMesh.setMatrixAt(i, this._dummy.matrix);
      }
      this.blossomMesh.instanceMatrix.needsUpdate = true;
    }

    // 4c. Đom đóm về đêm
    const showFireflies = this.lanternPower > 0.2 && this.weather !== "rain";
    this.fireflyMesh.visible = showFireflies;
    if (showFireflies) {
      this.fireflyMat.opacity = 0.55 + 0.42 * this.lanternPower;
      const activeFf = this.quality === "fast" ? 60 : this.fireflySeeds.length;
      this.fireflyMesh.count = activeFf;
      for (let i = 0; i < activeFf; i++) {
        const f = this.fireflySeeds[i];
        const pulse = Math.pow(0.5 + 0.5 * Math.sin(this.simTime * 2.8 + f.phase), 2.4);
        const blink = 0.25 + 0.95 * pulse;
        this._dummy.position.set(
          cx + f.ox + Math.sin(this.simTime * 0.7 + f.phase) * 2.2,
          f.oy + Math.sin(this.simTime * 1.3 + f.phase) * 0.45,
          cz + f.oz + Math.cos(this.simTime * 0.6 + f.phase) * 2.2
        );
        this._dummy.rotation.set(0, 0, 0);
        this._dummy.scale.setScalar(blink);
        this._dummy.updateMatrix();
        this.fireflyMesh.setMatrixAt(i, this._dummy.matrix);
      }
      this.fireflyMesh.instanceMatrix.needsUpdate = true;
    }

    // 4d. Sương là mặt hồ / Sông Hương (rõ khi weather === "mist" hoặc sương sớm dịu ở UE5)
    const earlyMorningMist =
      this.weather === "clear" &&
      this._envUniforms.uSunElevation.value < 12.0 &&
      this._envUniforms.uUe5Detail.value >= 0.75
        ? THREE.MathUtils.clamp((12.0 - this._envUniforms.uSunElevation.value) / 14.0, 0, 1) * 0.11
        : 0.0;
    const targetMistOpacity = this.weather === "mist" ? 0.26 : earlyMorningMist;
    this.mistMesh.visible = targetMistOpacity > 0.01 && this.weather !== "rain";
    if (this.mistMesh.visible) {
      this.mistMat.opacity = targetMistOpacity;
      const activeMist = this.quality === "fast" ? 36 : this.mistSeeds.length;
      this.mistMesh.count = activeMist;
      for (let i = 0; i < activeMist; i++) {
        const m = this.mistSeeds[i];
        const mx = (m.aroundCam ? cx : 0) + m.baseX + Math.sin(this.simTime * 0.08 + m.phase) * 4.5;
        const mz = (m.aroundCam ? cz : 0) + m.baseZ + Math.cos(this.simTime * 0.06 + m.phase) * 3.5;
        const my = m.baseY + Math.sin(this.simTime * 0.14 + m.phase) * 0.22;
        this._dummy.position.set(mx, my, mz);
        this._dummy.rotation.set(0, 0, 0);
        this._dummy.scale.set(m.scaleX, m.scaleY, 1);
        this._dummy.updateMatrix();
        this.mistMesh.setMatrixAt(i, this._dummy.matrix);
      }
      this.mistMesh.instanceMatrix.needsUpdate = true;
    }

    // 4e. Khói trầm hương đối lưu nhiệt tại Đỉnh đồng / Cửu Đỉnh (cuốn nhẹ theo hướng gió Đông Nam của cờ)
    const smokeVis = this.weather === "mist" ? 0.34 : this.weather === "clear" ? 0.22 : 0.08;
    this.smokeMat.opacity = smokeVis;
    const windCos = Math.cos(Math.PI * 0.18); // 0.844
    const windSin = -Math.sin(Math.PI * 0.18); // -0.536
    const plumeHeight = this.weather === "mist" ? 9.2 : 6.4;
    const lifeArr = this.smokeLifeAttr.array;

    for (let i = 0; i < this.incensePlumes.length; i++) {
      const p = this.incensePlumes[i];
      const u = (p.phase + this.simTime * 0.13) % 1.0;
      lifeArr[i] = u;

      // Đối lưu nhiệt: gốc mảnh dâng nhanh -> lên cao nở rộng & uốn xoáy Kármán theo gió
      const h = Math.pow(u, 0.88) * plumeHeight;
      const thermalSpread = Math.pow(u, 1.35);
      const windPush = thermalSpread * (0.9 + windStr * 1.15);
      const swirlX = Math.sin(u * 7.2 + p.swirl + this.simTime * 0.85) * (0.06 + thermalSpread * 0.72);
      const swirlZ = Math.cos(u * 6.4 + p.swirl - this.simTime * 0.72) * (0.06 + thermalSpread * 0.65);

      const px = p.baseX + windCos * windPush + swirlX;
      const pz = p.baseZ + windSin * windPush + swirlZ;
      const puffScale = 0.28 + Math.pow(u, 0.78) * 1.65;

      this._dummy.position.set(px, p.baseY + h, pz);
      this._dummy.rotation.set(0, 0, 0);
      this._dummy.scale.setScalar(puffScale);
      this._dummy.updateMatrix();
      this.smokeMesh.setMatrixAt(i, this._dummy.matrix);
    }
    this.smokeLifeAttr.needsUpdate = true;
    this.smokeMesh.instanceMatrix.needsUpdate = true;

    // 4f. Bụi/giọt nước bắn theo nhịp bước chân & tiếp đất
    let activeSplashes = 0;
    for (let i = 0; i < this.splashPool.length; i++) {
      const sp = this.splashPool[i];
      if (!sp.active) continue;
      sp.life += step;
      if (sp.life >= sp.maxLife) {
        sp.active = false;
        continue;
      }
      sp.vy -= 9.8 * step;
      sp.x += sp.vx * step;
      sp.y += sp.vy * step;
      sp.z += sp.vz * step;
      const k = 1.0 - sp.life / sp.maxLife;
      this._dummy.position.set(sp.x, sp.y, sp.z);
      this._dummy.rotation.set(0, 0, 0);
      this._dummy.scale.setScalar(sp.scale * k);
      this._dummy.updateMatrix();
      this.splashMesh.setMatrixAt(activeSplashes++, this._dummy.matrix);
    }
    this.splashMesh.count = activeSplashes;
    if (activeSplashes > 0) this.splashMesh.instanceMatrix.needsUpdate = true;
  }
}
