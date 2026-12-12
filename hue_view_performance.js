import * as THREE from "three";

const HERO = new Set(["T01", "T02", "T04", "T06", "T09", "T15"]);
const point = new THREE.Vector3();
const occupiedPanels = [
  "#hud-topbar", "#hud-bottombar", "#hud-sidebar:not(.collapsed)", "#tile-inspector",
  "#hud-compass", "#gta-topbar", "#gta-radar-card", "#walk-hint", "#hue-joy-base",
  ".hue-touch-actions", "#hue-bird-actions", "#hue-touch-dock", "#heritage-tour", "#heritage-card",
  "#court-audio-sheet", "#heritage-quest-sheet", "#hue-quest-tracker", "#hue-voice-bar", "#hue-quest-talk-btn"
].join(",");
let lastLayout = -Infinity;
let cachedObstacles = [];
let lastObstaclesAt = -Infinity;
let _lastObsSig = "";
const _lastCamPos = new THREE.Vector3(Infinity, Infinity, Infinity);
const _lastCamDir = new THREE.Vector3(0, 0, 1);
const _curCamDir = new THREE.Vector3();
let _lastProj0 = NaN;
let _lastProj5 = NaN;
let _lastProj10 = NaN;
let _lastLayoutKey = "";
const _obstacles = [];
const _candidates = [];
const _dots = [];
const _visible = new Set();

function invalidateObstaclesCache() {
  lastObstaclesAt = -Infinity;
  _lastObsSig = "";
  _lastLayoutKey = "";
}
function remeasureLabels() {
  for (const label of document.querySelectorAll(".tile-label[data-label-state=dot]"))
    label.removeAttribute("data-label-state");
  lastLayout = -Infinity;
  invalidateObstaclesCache();
}
window.addEventListener("resize", remeasureLabels);
document.fonts?.addEventListener("loadingdone", remeasureLabels);

// Đo nhãn ở kích thước chữ thực tế, kể cả khi trình duyệt vừa nạp phông.
export function registerLabel(label) {
  label.style.display = "block";
  label.style.visibility = "hidden";
}

function overlaps(a, b) {
  return a.left < b.right + 5 && a.right + 5 > b.left &&
    a.top < b.bottom + 4 && a.bottom + 4 > b.top;
}

export function layoutTileLabels(camera, entries, state, indoorId, force, isInteracting = false) {
  const now = performance.now();
  const minInterval = isInteracting ? 110 : 55;
  if (!force && now - lastLayout < minInterval) return;

  const width = innerWidth, height = innerHeight;
  const ground = state.cameraMode === "walk" || state.cameraMode === "gta";
  const enabled = state.showLabels && !document.body.classList.contains("hud-hidden");
  let loadedMask = 0;
  let maskBit = 0;
  for (const entry of entries.values()) {
    if (entry.glbGroup) loadedMask |= (1 << (maskBit & 30));
    maskBit++;
  }
  const selectedId = state.selectedTileId || "";
  const layoutKey = `${width}x${height}|${ground ? 1 : 0}|${enabled ? 1 : 0}|${state.smartCulling ? 1 : 0}|${indoorId || ""}|${selectedId}|${entries.size}|${loadedMask}`;

  camera.updateMatrixWorld();
  camera.getWorldDirection(_curCamDir);
  const pe = camera.projectionMatrix.elements;
  const camDirty =
    camera.position.distanceToSquared(_lastCamPos) > 0.0025 ||
    _curCamDir.dot(_lastCamDir) < 0.99999 ||
    Math.abs(pe[0] - _lastProj0) > 1e-6 ||
    Math.abs(pe[5] - _lastProj5) > 1e-6 ||
    Math.abs(pe[10] - _lastProj10) > 1e-6;

  let obstaclesChanged = false;
  if (force || now - lastObstaclesAt >= 450) {
    const nextObs = Array.from(document.querySelectorAll(occupiedPanels))
      .filter(el => el.checkVisibility ? el.checkVisibility({ visibilityProperty: true }) : el.offsetWidth)
      .map(el => el.getBoundingClientRect()).filter(r => r.width > 0 && r.height > 0);
    let sig = `${nextObs.length}`;
    for (let i = 0; i < nextObs.length; i++) {
      const r = nextObs[i];
      sig += `|${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)}`;
    }
    if (sig !== _lastObsSig) {
      _lastObsSig = sig;
      obstaclesChanged = true;
    }
    cachedObstacles = nextObs;
    lastObstaclesAt = now;
  }

  if (!force && !camDirty && !obstaclesChanged && layoutKey === _lastLayoutKey) {
    lastLayout = now;
    return;
  }

  lastLayout = now;
  _lastCamPos.copy(camera.position);
  _lastCamDir.copy(_curCamDir);
  _lastProj0 = pe[0];
  _lastProj5 = pe[5];
  _lastProj10 = pe[10];
  _lastLayoutKey = layoutKey;

  _obstacles.length = 0;
  for (let i = 0; i < cachedObstacles.length; i++) _obstacles.push(cachedObstacles[i]);
  _candidates.length = 0;
  _dots.length = 0;
  _visible.clear();

  for (const entry of entries.values()) {
    const { tile, labelEl } = entry;
    if (!enabled || (indoorId && tile.tile_id !== indoorId) ||
      (state.smartCulling && entry.glbGroup && !entry.glbGroup.visible)) continue;
    point.set(tile.center.x, tile.elevation_z + entry.boxH + 3, -tile.center.y);
    const distance = camera.position.distanceTo(point);
    point.project(camera);
    const rank = tile.tile_id === state.selectedTileId ? -1 : HERO.has(tile.tile_id) ? 0 :
      ["truc_than_dao", "tu_cam_thanh", "hoang_thanh"].includes(tile.zone) ? 1 : 2;
    const range = (ground ? 580 : 1750) * (rank < 1 ? 1.4 : 1);
    if (distance >= range || point.z < -1 || point.z > 1) continue;
    const x = (point.x + 1) * width / 2, y = (1 - point.y) * height / 2;
    if (labelEl.dataset.labelState !== "dot" && (!entry.labelWidth || !entry.labelHeight)) {
      entry.labelWidth = labelEl.offsetWidth;
      entry.labelHeight = labelEl.offsetHeight;
    }
    const half = entry.labelWidth / 2;
    const left = x - half, right = x + half, top = y - entry.labelHeight, bottom = y;
    if (left < 5 || right > width - 5 || top < 5 || bottom > height - 5) continue;
    _candidates.push({
      entry,
      rank,
      distance,
      x,
      y,
      rect: { left, right, top, bottom },
      opacity: 1 - 0.7 * (distance / range) ** 1.5,
    });
  }
  _candidates.sort((a, b) => a.rank - b.rank || a.distance - b.distance);
  const limit = width <= 600 || ground ? 8 : 10;
  function place(item, rect, dot) {
    if (_visible.size >= limit || _obstacles.some(other => overlaps(rect, other))) return false;
    _obstacles.push(rect);
    _visible.add(item.entry);
    const el = item.entry.labelEl;
    el.dataset.labelState = dot ? "dot" : "text";
    el.tabIndex = dot ? -1 : 0;
    el.style.transform = `translate3d(${item.x.toFixed(1)}px, ${item.y.toFixed(1)}px, 0) translate(-50%, -100%)`;
    el.style.opacity = item.opacity.toFixed(2);
    return true;
  }
  for (let i = 0; i < _candidates.length; i++) {
    const item = _candidates[i];
    if (_visible.size >= limit) break;
    if (!place(item, item.rect, false)) _dots.push(item);
  }
  for (let i = 0; i < _dots.length; i++) {
    const item = _dots[i];
    if (_visible.size >= limit) break;
    place(item, { left: item.x - 4, right: item.x + 4, top: item.y - 8, bottom: item.y }, true);
  }
  for (const entry of entries.values()) {
    const show = _visible.has(entry);
    if (entry.labelVisible === show) continue;
    entry.labelVisible = show;
    entry.labelEl.style.visibility = show ? "visible" : "hidden";
  }
}

export function createResolutionGovernor() {
  const MIN_SCALE = 0.75;
  const STEP = 0.0625;
  const DOWNSCALE_MS = 1000 / 28;
  const UPSCALE_MS = 1000 / 34;
  const DOWNSCALE_HOLD_MS = 1800;
  const UPSCALE_HOLD_MS = 2200;

  let scale = 1, average = 16.7, slow = 0, fast = 0;
  let interacting = false;
  function resetTimers() {
    slow = 0;
    fast = 0;
  }
  document.addEventListener("visibilitychange", resetTimers);
  return {
    reset() { scale = 1; average = 16.7; interacting = false; resetTimers(); },
    setInteracting(active) { interacting = Boolean(active); },
    isInteracting() { return interacting; },
    ratio(maximum) {
      const nativeCap = Math.min(devicePixelRatio || 1, maximum);
      const isHighTier = maximum >= 1.25;
      const settled = isHighTier ? nativeCap : nativeCap * scale;
      if (!interacting) return settled;
      const norm = Math.max(0, Math.min(1, (scale - 0.8) / 0.2));
      const targetInteractive = isHighTier
        ? (nativeCap > 1.05 ? 0.86 + 0.09 * norm : 0.85 + 0.07 * norm)
        : Math.max(0.85, Math.min(1.0, settled * 0.82));
      return Math.min(settled, targetInteractive);
    },
    sample(ms) {
      if (document.hidden || ms <= 0) { resetTimers(); return false; }
      ms = Math.min(ms, 250);
      average += (ms - average) * (1 - Math.exp(-ms / 420));

      if (scale > MIN_SCALE && average > DOWNSCALE_MS) {
        slow += ms;
        fast = 0;
      } else {
        slow = Math.max(0, slow - ms * 0.5);
        if (scale < 1 && average < UPSCALE_MS) {
          const boost = average < 22 ? 1.5 : 1.0;
          fast += ms * boost;
        } else if (average > DOWNSCALE_MS) {
          fast = 0;
        } else {
          fast = Math.max(0, fast - ms * 0.5);
        }
      }

      const next = slow > DOWNSCALE_HOLD_MS
        ? Math.max(MIN_SCALE, scale - STEP)
        : fast > UPSCALE_HOLD_MS
          ? Math.min(1, scale + STEP)
          : scale;
      if (next === scale) return false;
      scale = next;
      resetTimers();
      return true;
    }
  };
}

// Mỗi lần trình duyệt rảnh chỉ làm ấm một lưới đại diện cho một vật liệu.
export function createShaderWarmup(renderer, camera, scene, shouldDefer = null) {
  const queued = [];
  const seen = new WeakSet();
  let scheduled = false;
  function schedule() {
    if (scheduled || !queued.length) return;
    scheduled = true;
    if ("requestIdleCallback" in window) requestIdleCallback(run, { timeout: 700 });
    else setTimeout(run, 60);
  }
  function run() {
    scheduled = false;
    if (!queued.length) return;
    if (typeof shouldDefer === "function" && shouldDefer()) {
      scheduled = true;
      setTimeout(run, 180);
      return;
    }
    const { mesh, root } = queued.shift();
    if (root.parent && !renderer.getContext().isContextLost()) renderer.compile(mesh, camera, scene);
    schedule();
  }
  return root => {
    root.traverse(mesh => {
      const mat = mesh.material;
      if (!mesh.isMesh || !mat || seen.has(mat)) return;
      seen.add(mat);
      queued.push({ mesh, root });
    });
    schedule();
  };
}
