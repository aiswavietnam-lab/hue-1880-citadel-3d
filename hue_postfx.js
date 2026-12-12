import {
  Color,
  DepthTexture,
  HalfFloatType,
  LinearFilter,
  RGBAFormat,
  UnsignedByteType,
  UnsignedIntType,
  Vector2,
  WebGLRenderTarget,
} from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import {
  UE5_PRESET_CONFIG,
  UE5LumenScreenPass,
  UE5CasFxaaPass,
} from "./hue_ue5_engine.js";

function probeHalfFloatFramebuffer(gl, isWebGL2) {
  if (
    !gl ||
    typeof gl.createFramebuffer !== "function" ||
    typeof gl.createTexture !== "function" ||
    typeof gl.checkFramebufferStatus !== "function"
  ) {
    return true;
  }

  let halfFloatEnum = gl.HALF_FLOAT;
  let internalFormat = gl.RGBA16F;
  if (!isWebGL2) {
    const halfTexExt =
      typeof gl.getExtension === "function" ? gl.getExtension("OES_texture_half_float") : null;
    halfFloatEnum = halfTexExt?.HALF_FLOAT_OES;
    internalFormat = gl.RGBA;
  }
  if (typeof halfFloatEnum !== "number" || typeof internalFormat !== "number") {
    return false;
  }

  let prevFbo = null;
  let prevTex = null;
  let tex = null;
  let fbo = null;
  try {
    prevFbo = gl.getParameter(gl.FRAMEBUFFER_BINDING);
    prevTex = gl.getParameter(gl.TEXTURE_BINDING_2D);

    tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, internalFormat, 1, 1, 0, gl.RGBA, halfFloatEnum, null);

    fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);

    return gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
  } catch {
    return false;
  } finally {
    try {
      if (fbo) gl.deleteFramebuffer(fbo);
      if (tex) gl.deleteTexture(tex);
      if (typeof gl.bindFramebuffer === "function") gl.bindFramebuffer(gl.FRAMEBUFFER, prevFbo);
      if (typeof gl.bindTexture === "function") gl.bindTexture(gl.TEXTURE_2D, prevTex);
      if (typeof gl.getError === "function") gl.getError();
    } catch {
      // Bỏ qua lỗi dọn dẹp probe khi context đã bị mất
    }
  }
}

export function supportsHalfFloatRenderTarget(renderer) {
  if (!renderer) return false;
  let gl = null;
  try {
    gl = typeof renderer.getContext === "function" ? renderer.getContext() : null;
  } catch {
    gl = null;
  }

  const isWebGL2 =
    Boolean(renderer.capabilities?.isWebGL2) ||
    (typeof WebGL2RenderingContext !== "undefined" && gl instanceof WebGL2RenderingContext);

  const hasExt = (name) => {
    try {
      if (renderer.extensions?.has?.(name)) return true;
      if (gl && typeof gl.getExtension === "function") return Boolean(gl.getExtension(name));
    } catch {
      return false;
    }
    return false;
  };

  const hasColorBufferFloat = isWebGL2 && hasExt("EXT_color_buffer_float");
  const hasColorBufferHalfFloat = hasExt("EXT_color_buffer_half_float");
  if (!(hasColorBufferFloat || hasColorBufferHalfFloat)) return false;

  if (!isWebGL2 && gl) {
    if (!hasExt("OES_texture_half_float") || !hasExt("OES_texture_half_float_linear")) {
      return false;
    }
  }

  return probeHalfFloatFramebuffer(gl, isWebGL2);
}

function createComposerRenderTarget(width, height, useHalfFloat) {
  const targetType = useHalfFloat ? HalfFloatType : UnsignedByteType;
  const target = new WebGLRenderTarget(Math.max(1, width), Math.max(1, height), {
    type: targetType,
    minFilter: LinearFilter,
    magFilter: LinearFilter,
    format: RGBAFormat,
    depthBuffer: true,
  });
  target.texture.name = useHalfFloat ? "HuePostFX.hdrTarget" : "HuePostFX.ldrTarget";
  return target;
}

/**
 * HuePostFX — Chuỗi Hậu Kỳ Chuẩn Unreal Engine 5 (r170)
 * ----------------------------------------------------
 * RenderPass (True Linear HDR HalfFloat + DepthTexture)
 *   -> UE5LumenScreenPass (GTAO + Lumen Color-Bleeding + SSCS + SSR + Volumetric God-Rays + Mie Scatter)
 *   -> UnrealBloomPass (Physical HDR Glints & Lantern Halo)
 *   -> OutputPass (AgX / ACES Tone Mapping + sRGB Transfer)
 *   -> UE5CasFxaaPass (Directional Edge AA + AMD FidelityFX CAS 4K Sharpening + AgX Punchy + Vignette + Dither)
 */
export class HuePostFX {
  constructor(renderer, scene, camera, presetKey = "cinematic") {
    this.renderer = renderer;
    this.scene = scene;
    this.camera = camera;
    const resolvedKey =
      typeof presetKey === "boolean"
        ? presetKey
          ? "cinematic"
          : "high"
        : UE5_PRESET_CONFIG[presetKey]
          ? presetKey
          : "cinematic";
    this.presetKey = resolvedKey;
    this.cinematic = resolvedKey === "cinematic" || resolvedKey === "ue5";
    this.clearColor = new Color();
    this.composer = null;
    this.isHdr = false;
    this.bufferType = UnsignedByteType;

    const preferHalfFloat = supportsHalfFloatRenderTarget(renderer);
    try {
      this._initPipeline(preferHalfFloat);
    } catch (error) {
      this.dispose();
      if (!preferHalfFloat) {
        throw error;
      }
      try {
        this._initPipeline(false);
      } catch (fallbackError) {
        this.dispose();
        throw fallbackError;
      }
    }
  }

  _initPipeline(useHalfFloat) {
    const { renderer, scene, camera } = this;
    const size = renderer.getSize(new Vector2());
    const rawDpr = renderer.getPixelRatio();
    const dpr = Number.isFinite(rawDpr) && rawDpr > 0 ? rawDpr : 1;
    const initWidth = Math.max(1, Math.floor(size.x * dpr));
    const initHeight = Math.max(1, Math.floor(size.y * dpr));

    const hdrTarget = createComposerRenderTarget(initWidth, initHeight, useHalfFloat);
    this.isHdr = useHalfFloat;
    this.bufferType = useHalfFloat ? HalfFloatType : UnsignedByteType;
    this.cssWidth = Math.max(1, size.x);
    this.cssHeight = Math.max(1, size.y);
    this.pixelRatio = dpr;
    this.interactiveMode = Boolean(this.interactiveMode);
    this.width = undefined;
    this.height = undefined;

    try {
      this.composer = new EffectComposer(renderer, hdrTarget);
    } catch (error) {
      hdrTarget.dispose();
      throw error;
    }

    const composer = this.composer;
    const cfg = UE5_PRESET_CONFIG[this.presetKey];

    // Tránh khóa setPixelRatio(1) gây tái cấp phát dư; _applySize tự làm tròn nguyên theo CSS × DPR.
    composer._pixelRatio = 1;
    composer.renderTarget1.depthBuffer = false;
    composer.renderTarget2.depthTexture = new DepthTexture(1, 1, UnsignedIntType);

    composer.addPass(new RenderPass(scene, camera));

    this.ue5ScreenPass = new UE5LumenScreenPass(camera, this.presetKey);
    composer.addPass(this.ue5ScreenPass);

    this.bloom = new UnrealBloomPass(
      new Vector2(32, 32),
      cfg.bloomStrength,
      cfg.bloomRadius,
      cfg.bloomThreshold
    );
    for (const target of [
      this.bloom.renderTargetBright,
      ...this.bloom.renderTargetsHorizontal,
      ...this.bloom.renderTargetsVertical,
    ]) {
      target.depthBuffer = false;
      if (!useHalfFloat) {
        target.texture.type = UnsignedByteType;
      }
    }
    composer.addPass(this.bloom);

    const output = new OutputPass();
    output.material.depthTest = false;
    output.material.depthWrite = false;
    composer.addPass(output);

    this.casFxaa = new UE5CasFxaaPass(this.presetKey);
    composer.addPass(this.casFxaa);

    this._applySize(size.x, size.y, dpr);
  }

  setPreset(presetKey) {
    const resolvedKey = UE5_PRESET_CONFIG[presetKey] ? presetKey : "cinematic";
    this.presetKey = resolvedKey;
    this.cinematic = resolvedKey === "cinematic" || resolvedKey === "ue5";
    const cfg = UE5_PRESET_CONFIG[resolvedKey];
    this.ue5ScreenPass?.applyPreset(resolvedKey);
    this.casFxaa?.applyPreset(resolvedKey);
    if (this.bloom) {
      this.bloom.strength = cfg.bloomStrength;
      this.bloom.radius = cfg.bloomRadius;
      this.bloom.threshold = cfg.bloomThreshold;
    }
  }

  _applySize(width, height, dpr) {
    if (!this.composer) return;
    const cssW = Math.max(1, Number(width) || this.cssWidth || 1);
    const cssH = Math.max(1, Number(height) || this.cssHeight || 1);
    const safeDpr = Number.isFinite(dpr) && dpr > 0 ? dpr : (this.pixelRatio || 1);
    this.cssWidth = cssW;
    this.cssHeight = cssH;
    this.pixelRatio = safeDpr;
    const w = Math.max(1, Math.floor(cssW * safeDpr));
    const h = Math.max(1, Math.floor(cssH * safeDpr));
    if (this.width === w && this.height === h) return;
    this.composer._pixelRatio = 1;
    this.composer.setSize(w, h);
    this.ue5ScreenPass?.setSize(w, h);
    this.casFxaa?.setSize(w, h);
    this.width = w;
    this.height = h;
  }

  resize(width, height, dpr) {
    this._applySize(width, height, dpr);
  }

  setPixelRatio(dpr) {
    this._applySize(this.cssWidth || 1, this.cssHeight || 1, dpr);
  }

  getPixelRatio() {
    return this.pixelRatio || 1;
  }

  setSunElevation(degrees) {
    if (this.ue5ScreenPass && Number.isFinite(degrees)) {
      this.ue5ScreenPass.uniforms.uEnvState.value.y = degrees;
    }
  }

  syncCasWarmth(sunElevDeg, lanternPower) {
    this.casFxaa?.syncAtmosphere?.(sunElevDeg, lanternPower);
  }

  syncUe5State(state) {
    this.ue5ScreenPass?.syncSceneState(state);
  }

  setInteractiveMode(active, immediate = false) {
    this.interactiveMode = Boolean(active);
    this.ue5ScreenPass?.setInteractiveMode(this.interactiveMode, immediate);
  }

  getInteractMix() {
    return this.ue5ScreenPass ? this.ue5ScreenPass.uniforms.uInteractMix.value : 0.0;
  }

  render() {
    const { renderer, composer } = this;
    const autoReset = renderer.info.autoReset;
    const autoClear = renderer.autoClear;
    const target = renderer.getRenderTarget();
    const alpha = renderer.getClearAlpha();
    renderer.getClearColor(this.clearColor);
    renderer.info.autoReset = false;
    renderer.info.reset();
    // Chỉ đích chứa cảnh cần độ sâu (renderTarget2 có gắn DepthTexture).
    composer.readBuffer = composer.renderTarget2;
    composer.writeBuffer = composer.renderTarget1;
    try {
      composer.render();
    } finally {
      renderer.info.autoReset = autoReset;
      renderer.autoClear = autoClear;
      renderer.setClearColor(this.clearColor, alpha);
      renderer.setRenderTarget(target);
    }
  }

  dispose() {
    if (!this.composer) return;
    this.bloom?.materialHighPassFilter?.dispose?.();
    if (this.composer.renderTarget2?.depthTexture) {
      this.composer.renderTarget2.depthTexture.dispose();
      this.composer.renderTarget2.depthTexture = null;
    }
    for (const pass of this.composer.passes) pass.dispose();
    this.composer.dispose();
    this.composer = null;
    this.ue5ScreenPass = null;
    this.bloom = null;
    this.casFxaa = null;
  }
}
