// 视口：视频流、坐标映射、直控/相对鼠标、点击聚焦键盘、坐标拾取、动作覆盖层
import { $, bus, state, toast, isTypingTarget, call } from './util.js';
import { sendControl } from './ws.js';
import { gp, feedMouseDelta, feedMouseButton, releaseAll as gpReleaseAll } from './gamepad.js';

const vp = $('#viewport'), img = $('#screen'), cv = $('#overlay'), ctx = cv.getContext('2d');
const hint = $('#mode-hint');
export const opts = { mouse: true, relMode: false, keyboard: false, pick: false, tap: false };
let effects = [], raf = 0, lastMove = 0, lastPos = null, lastKey = 0, lastWheel = 0, marker = null;
let vpFocused = false, relDx = 0, relDy = 0, lastRel = 0, absFallback = false, fallbackNotified = false;

// ---------- 视频流 ----------
export function startStream() {
  img.src = `/api/kvm/stream?t=${Date.now()}`;
}
img.addEventListener('error', () => setTimeout(startStream, 2000));

function updateSignal() {
  const ok = img.naturalWidth > 0 && (state.info?.status?.connected || state.info?.is_mock || !!state.info?.external_stream_url);
  $('#no-signal').classList.toggle('hidden', !!ok);
  const info = state.info;
  $('#no-signal-text').textContent = !info ? '加载中…' :
    (!info.status?.connected ? (info.error ? `未连接：${info.error}` : '未连接树莓派。点击右上角「系统配置」设置连接，或切换到演示模式') : '等待画面…');
  const fpsVal = info?.status?.hdmi_fps || info?.frame?.fps;
  const fps = fpsVal ? ` · ${Math.round(fpsVal)} fps` : '';
  const tag = info?.frame?.scene || (info?.external_stream_url ? 'uStreamer 硬件流' : (info?.mode === 'ssh' ? 'HDMI' : ''));
  $('#foot-frame').textContent = img.naturalWidth ? `${img.naturalWidth}×${img.naturalHeight}${tag ? ' · ' + tag : ''}${fps}` : '—';
}
setInterval(updateSignal, 700);

// ---------- 坐标映射 ----------
function geom() {
  const r = vp.getBoundingClientRect();
  const nw = img.naturalWidth || 1280, nh = img.naturalHeight || 720;
  const s = Math.min(r.width / nw, r.height / nh);
  return { r, nw, nh, s, ox: (r.width - nw * s) / 2, oy: (r.height - nh * s) / 2 };
}
export function toFrame(e) {
  const g = geom();
  const x = (e.clientX - g.r.left - g.ox) / g.s, y = (e.clientY - g.r.top - g.oy) / g.s;
  if (x < 0 || y < 0 || x >= g.nw || y >= g.nh) return null;
  return { x: Math.round(x), y: Math.round(y), width: g.nw, height: g.nh };
}

function isLocked() { return document.pointerLockElement === vp; }

// ---------- 模式提示 ----------
function refreshHint() {
  const parts = [];
  if (gp.enabled && isLocked()) parts.push('🎮 Xbox手柄已接管（WASD走路 · 鼠标视角 · 左/右键=RT/LT · Shift=A · Space=X · F=Y · C=B · Esc 释放鼠标）');
  else if (gp.enabled) parts.push('🎮 Xbox手柄模式：WASD/按键已生效，点击画面锁定鼠标控制右摇杆视角');
  else if (isLocked()) parts.push('🕹️ 相对鼠标已锁定（Esc 释放，Shift+Esc 发 Esc 给目标机）');
  else if (opts.pick) parts.push('🎯 坐标拾取：点击画面获取坐标');
  else if (opts.tap) parts.push('👆 Live 触控：点击画面将通过触控脚本点击');
  else if (opts.relMode) parts.push('🕹️ 指针锁定模式：点击画面锁定鼠标（Esc 释放）');
  else {
    if (opts.mouse && absFallback) parts.push('🖱️ 画面直控（相对跟随·免锁屏）');
    if (opts.keyboard) parts.push('⌨️ 键盘已锁定');
    else if (vpFocused) parts.push('⌨️ 键盘已连目标机');
  }
  hint.textContent = parts.join(' · ');
  hint.classList.toggle('hidden', !parts.length);
  $('#tb-mouse')?.classList.toggle('on', opts.mouse && !opts.relMode);
  $('#tb-rel')?.classList.toggle('on', opts.relMode || isLocked());
  const dotCursor = `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='9' height='9'%3E%3Ccircle cx='4.5' cy='4.5' r='3' fill='%2322d3ee' fill-opacity='0.7' stroke='%23000' stroke-width='1'/%3E%3C/svg%3E") 4 4, crosshair`;
  vp.style.cursor = opts.pick ? 'copy' : (opts.mouse && !opts.relMode && !absFallback ? dotCursor : (opts.mouse || opts.relMode || opts.tap ? 'crosshair' : 'default'));
}
export function setOpt(name, on) {
  opts[name] = on;
  if (name === 'relMode' && on) { opts.mouse = false; opts.pick = false; opts.tap = false; }
  if (name === 'mouse' && on) { opts.relMode = false; lastPos = null; if (isLocked()) document.exitPointerLock?.(); }
  if (name === 'pick' && on) opts.tap = false;
  if (name === 'tap' && on) opts.pick = false;
  $('#tb-mouse').classList.toggle('on', opts.mouse && !opts.relMode);
  $('#tb-rel')?.classList.toggle('on', opts.relMode || isLocked());
  $('#tb-kbd').classList.toggle('on', opts.keyboard);
  $('#tb-pick').classList.toggle('on', opts.pick);
  bus.emit('opts', opts);
  refreshHint();
}

bus.on('abs-mouse-unsupported', () => {
  if (absFallback) return;
  absFallback = true;
  refreshHint();
  if (!fallbackNotified) {
    fallbackNotified = true;
    toast('目标机未响应绝对鼠标，画面直控已自动改用相对跟随（无需锁屏，直接移动点击即可）', 'info', 5000);
  }
});

vp.addEventListener('focus', () => { vpFocused = true; refreshHint(); });
vp.addEventListener('blur', () => { vpFocused = false; refreshHint(); });
document.addEventListener('pointerlockchange', () => {
  relDx = 0; relDy = 0;
  if (isLocked()) vp.focus({ preventScroll: true });
  else if (gp.enabled) gpReleaseAll();
  refreshHint();
});
bus.on('gp-state', refreshHint);

// ---------- 鼠标 ----------
vp.addEventListener('mousemove', e => {
  if (isLocked()) {
    if (gp.enabled) {
      feedMouseDelta(e.movementX || 0, e.movementY || 0);
      return;
    }
    relDx += e.movementX || 0;
    relDy += e.movementY || 0;
    const now = performance.now();
    if (now - lastRel >= 25 && (relDx || relDy)) {
      const dx = Math.round(relDx), dy = Math.round(relDy);
      relDx = 0; relDy = 0; lastRel = now;
      sendControl({ type: 'mouse_move_relative', dx, dy });
    }
    return;
  }
  if (gp.enabled) return;
  const p = toFrame(e);
  $('#foot-cursor').textContent = p ? `(${p.x}, ${p.y})` : '';
  if (!p || !opts.mouse || opts.relMode || opts.pick || opts.tap) return;
  const now = performance.now();
  if (absFallback) {
    if (!lastPos) { lastPos = p; lastMove = now; return; }
    const dx = p.x - lastPos.x, dy = p.y - lastPos.y;
    if (now - lastMove < 30 || (Math.abs(dx) < 2 && Math.abs(dy) < 2)) return;
    lastMove = now; lastPos = p;
    sendControl({ type: 'mouse_move_relative', dx, dy });
    return;
  }
  if (now - lastMove < 25 || (lastPos && Math.abs(p.x - lastPos.x) < 2 && Math.abs(p.y - lastPos.y) < 2)) return;
  lastMove = now; lastPos = p;
  sendControl({ type: 'mouse_move', x: p.x, y: p.y, width: p.width, height: p.height });
});
vp.addEventListener('mouseleave', () => { $('#foot-cursor').textContent = ''; lastPos = null; });

vp.addEventListener('mousedown', e => {
  if (!isLocked()) return;
  e.preventDefault();
  if (gp.enabled) { feedMouseButton(e.button, true); return; }
  const btn = e.button === 2 ? 'right' : e.button === 1 ? 'middle' : 'left';
  sendControl({ type: 'mouse_click', button: btn });
});
vp.addEventListener('mouseup', e => {
  if (isLocked() && gp.enabled) { e.preventDefault(); feedMouseButton(e.button, false); }
});

vp.addEventListener('click', async e => {
  vp.focus({ preventScroll: true });
  if (isLocked()) return;
  if (gp.enabled) { vp.requestPointerLock?.(); return; }
  if (opts.relMode && !opts.pick && !opts.tap) {
    vp.requestPointerLock?.();
    return;
  }
  const p = toFrame(e);
  if (!p) return;
  if (opts.pick) {
    marker = { ...p, t0: performance.now() }; schedule();
    const txt = `(${p.x}, ${p.y})`;
    navigator.clipboard?.writeText(`${p.x},${p.y}`).catch(() => {});
    toast(`坐标 ${txt} 已复制并填入对话框`, 'ok');
    bus.emit('pick', p);
    return;
  }
  if (opts.tap) { await call('/api/kvm/live-tap/click', { x: p.x, y: p.y }); return; }
  if (!opts.mouse || e.detail >= 2) return;
  if (absFallback) sendControl({ type: 'mouse_click', button: 'left' });
  else sendControl({ type: 'mouse_click', x: p.x, y: p.y, width: p.width, height: p.height, button: 'left' });
});
vp.addEventListener('dblclick', e => {
  if (isLocked()) return;
  const p = toFrame(e);
  if (p && opts.mouse && !opts.relMode && !opts.pick && !opts.tap) {
    if (absFallback) sendControl({ type: 'mouse_click', button: 'left', double: true });
    else sendControl({ type: 'mouse_click', x: p.x, y: p.y, width: p.width, height: p.height, button: 'left', double: true });
  }
});
vp.addEventListener('contextmenu', e => {
  e.preventDefault();
  if (isLocked()) return;
  const p = toFrame(e);
  if (p && opts.mouse && !opts.relMode && !opts.pick && !opts.tap) {
    if (absFallback) sendControl({ type: 'mouse_click', button: 'right' });
    else sendControl({ type: 'mouse_click', x: p.x, y: p.y, width: p.width, height: p.height, button: 'right' });
  }
});
vp.addEventListener('wheel', e => {
  if (!opts.mouse && !isLocked()) return;
  e.preventDefault();
  const now = performance.now();
  if (now - lastWheel < 60) return;
  lastWheel = now;
  const amt = e.deltaY < 0 ? 1 : -1;
  sendControl({ type: 'mouse_scroll', amount: amt });
}, { passive: false });

// ---------- 键盘 ----------
const KEYMAP = {
  Enter: 'ENTER', Escape: 'ESC', Backspace: 'BACKSPACE', Tab: 'TAB', ' ': 'SPACE', Delete: 'DELETE', Insert: 'INSERT',
  ArrowUp: 'UP', ArrowDown: 'DOWN', ArrowLeft: 'LEFT', ArrowRight: 'RIGHT', Home: 'HOME', End: 'END',
  PageUp: 'PAGEUP', PageDown: 'PAGEDOWN',
};
function keyName(e) {
  if (KEYMAP[e.key]) return KEYMAP[e.key];
  if (/^F\d{1,2}$/.test(e.key)) return e.key;
  if (e.code?.startsWith('Key')) return e.code.slice(3);
  if (e.code?.startsWith('Digit')) return e.code.slice(5);
  if (e.key.length === 1) return e.key.toUpperCase();
  return null;
}
document.addEventListener('keydown', e => {
  if (gp.enabled) return; // Xbox 手柄模式由 gamepad.js 接管长按
  const active = opts.keyboard || vpFocused || isLocked();
  if (!active || isTypingTarget(e.target) || document.querySelector('.modal:not(.hidden)')) return;
  if (['Control', 'Shift', 'Alt', 'Meta'].includes(e.key)) return;
  if (e.key === 'F9') return; // 保留给全局急停
  if (isLocked() && e.key === 'Escape' && e.shiftKey) {
    e.preventDefault();
    return sendControl({ type: 'key_press', key: 'ESC' });
  }
  const now = performance.now();
  if (now - lastKey < 35) { e.preventDefault(); return; }
  lastKey = now;
  const name = keyName(e);
  if (!name) return;
  e.preventDefault();
  const mods = [e.ctrlKey && 'CTRL', e.altKey && 'ALT', e.metaKey && 'META'].filter(Boolean);
  if (mods.length) return sendControl({ type: 'key_combo', keys: [...mods, ...(e.shiftKey ? ['SHIFT'] : []), name] });
  const printable = e.key.length === 1 && e.key !== ' ';
  if (printable && state.mode !== 'gaming') return sendControl({ type: 'type', text: e.key });
  if (e.shiftKey && !printable) return sendControl({ type: 'key_combo', keys: ['SHIFT', name] });
  sendControl({ type: 'key_press', key: name });
});

// ---------- 覆盖层动画 ----------
const COLORS = { user: '#22d3ee', agent: '#c084fc', macro: '#fbbf24' };
function sizeCanvas() {
  const dpr = window.devicePixelRatio || 1, w = vp.clientWidth, h = vp.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
function schedule() { if (!raf) raf = requestAnimationFrame(draw); }
bus.on('overlay', ev => { effects.push({ ...ev, t0: performance.now() }); if (effects.length > 40) effects.shift(); schedule(); });

function pillText(ctx2, text, cx, y, color, alpha) {
  ctx2.font = '600 14px "Segoe UI","Microsoft YaHei UI",sans-serif';
  const w = ctx2.measureText(text).width + 24;
  ctx2.globalAlpha = alpha;
  ctx2.fillStyle = '#0b1220ee'; ctx2.strokeStyle = color; ctx2.lineWidth = 1.5;
  ctx2.beginPath(); ctx2.roundRect(cx - w / 2, y - 16, w, 30, 15); ctx2.fill(); ctx2.stroke();
  ctx2.fillStyle = '#fff'; ctx2.textAlign = 'center'; ctx2.textBaseline = 'middle';
  ctx2.fillText(text, cx, y - 1);
  ctx2.globalAlpha = 1;
}
function draw(now) {
  raf = 0;
  sizeCanvas();
  const W = vp.clientWidth, H = vp.clientHeight;
  ctx.clearRect(0, 0, W, H);
  const g = geom();
  effects = effects.filter(e => now - e.t0 < (e.kind === 'key' || e.kind === 'type' ? 1400 : 800));
  let pillY = H - 26;
  for (const e of effects) {
    const age = now - e.t0, failed = e.ok === false, col = failed ? '#f43f5e' : (COLORS[e.source] || COLORS.user);
    if ((e.kind === 'click' || e.kind === 'move') && e.x != null) {
      const x = g.ox + e.x * g.s, y = g.oy + e.y * g.s, p = age / 800;
      ctx.globalAlpha = 1 - p; ctx.strokeStyle = col; ctx.lineWidth = 3;
      ctx.beginPath(); ctx.arc(x, y, e.kind === 'click' ? 8 + 38 * p : 5 + 8 * p, 0, 7); ctx.stroke();
      if (failed) {
        ctx.beginPath(); ctx.moveTo(x - 6, y - 6); ctx.lineTo(x + 6, y + 6);
        ctx.moveTo(x + 6, y - 6); ctx.lineTo(x - 6, y + 6); ctx.stroke();
      } else {
        ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, 4, 0, 7); ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (e.source === 'agent' && e.kind === 'click') pillText(ctx, '🤖 AI 点击', Math.min(Math.max(x, 60), W - 60), y - 30, col, 1 - p);
    } else if (e.kind === 'key' || e.kind === 'type') {
      const prefix = failed ? '✕ ' : (e.source === 'agent' ? '🤖 ' : e.source === 'macro' ? '🎬 ' : '');
      pillText(ctx, `${prefix}${e.kind === 'type' ? '⌨ ' : ''}${e.label}`, W / 2, pillY, col, Math.min(1, (1400 - age) / 500));
      pillY -= 36;
    }
  }
  if (marker) {
    const age = now - marker.t0;
    if (age < 2200) {
      const x = g.ox + marker.x * g.s, y = g.oy + marker.y * g.s;
      ctx.strokeStyle = '#f43f5e'; ctx.lineWidth = 2; ctx.globalAlpha = Math.min(1, (2200 - age) / 600);
      ctx.beginPath(); ctx.moveTo(x - 14, y); ctx.lineTo(x + 14, y); ctx.moveTo(x, y - 14); ctx.lineTo(x, y + 14); ctx.stroke();
      ctx.beginPath(); ctx.arc(x, y, 9, 0, 7); ctx.stroke(); ctx.globalAlpha = 1;
    } else marker = null;
  }
  if (effects.length || marker) schedule();
}
new ResizeObserver(() => schedule()).observe(vp);

// ---------- 工具栏 ----------
export function initViewport() {
  $('#tb-mouse').onclick = () => setOpt('mouse', !(opts.mouse && !opts.relMode));
  $('#tb-rel').onclick = () => {
    if (isLocked()) { document.exitPointerLock?.(); return; }
    setOpt('relMode', true);
    vp.requestPointerLock?.();
  };
  $('#tb-kbd').onclick = () => { setOpt('keyboard', !opts.keyboard); if (opts.keyboard) vp.focus(); };
  $('#tb-pick').onclick = () => setOpt('pick', !opts.pick);
  $('#tb-refresh').onclick = () => { startStream(); toast('已重新连接视频流'); };
  $('#tb-full').onclick = () => { document.fullscreenElement ? document.exitFullscreen() : $('#viewport-card').requestFullscreen?.(); };
  $('#tb-snap').onclick = async () => {
    const r = await call('/api/kvm/snapshot', {}, null);
    if (r) { toast(`已保存截图 ${r.name}`, 'ok'); bus.emit('snap'); }
  };
  $('#scene-select').onchange = async e => {
    await call('/api/kvm/mock-scene', { scene: e.target.value }, '已切换演示场景');
  };
  refreshHint();
  startStream();
}
bus.on('info', info => {
  $('#scene-wrap').classList.toggle('hidden', !info.is_mock);
  if (info.is_mock && info.frame?.scene) $('#scene-select').value = info.frame.scene;
});
