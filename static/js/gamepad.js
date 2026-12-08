// 虚拟 Xbox 手柄引擎：支持键鼠长按模拟手柄 + 鼠标右摇杆视角 + 本机实体手柄直通（Browser Gamepad API）
import { $, bus, isTypingTarget, toast } from './util.js';
import { sendControl } from './ws.js';

export const BTN = {
  A: 0, B: 1, X: 2, Y: 3, LB: 4, RB: 5, LT: 6, RT: 7,
  VIEW: 8, MENU: 9, LS: 10, RS: 11, UP: 12, DOWN: 13, LEFT: 14, RIGHT: 15, XBOX: 16,
};

// GTA / 主机游戏常用键鼠 → Xbox 手柄键位映射
const CODE_TO_BTN = {
  ShiftLeft: 'A', ShiftRight: 'A', Enter: 'A',
  KeyC: 'B', ControlLeft: 'B', Backspace: 'B',
  Space: 'X',
  KeyF: 'Y',
  KeyQ: 'LB',
  KeyE: 'RB',
  KeyR: 'LS',
  KeyV: 'VIEW',
  KeyM: 'MENU', Tab: 'MENU',
  KeyG: 'XBOX',
  Digit1: 'UP', Digit2: 'DOWN', Digit3: 'LEFT', Digit4: 'RIGHT',
};

export const gp = {
  enabled: false,       // 键鼠模拟 Xbox 手柄开关
  physEnabled: true,    // 本机实体手柄自动直通
  physName: '',         // 检测到的实体手柄名
  mouseSens: 1.4,       // 鼠标→右摇杆灵敏度
};

const heldKeys = new Set();
const uiBtns = new Set();
let uiStick = { lx: 0, ly: 0 };
let mouseBtns = 0;
let mouseRx = 0, mouseRy = 0, mouseDecayTimer = 0;
let lastSent = '';
let tickTimer = 0;

function clamp(v) { return Math.max(-32767, Math.min(32767, Math.round(v))); }

function readPhysical() {
  if (!gp.physEnabled || !navigator.getGamepads) return null;
  const pads = navigator.getGamepads();
  for (const p of pads) {
    if (!p || !p.connected) continue;
    if (gp.physName !== p.id) { gp.physName = p.id; bus.emit('gp-state', gp); }
    let buttons = 0;
    for (let i = 0; i < Math.min(17, p.buttons.length); i++) {
      const b = p.buttons[i];
      if (b && (b.pressed || b.value > 0.35)) buttons |= (1 << i);
    }
    const dz = v => Math.abs(v || 0) < 0.08 ? 0 : v;
    return {
      buttons,
      lx: clamp(dz(p.axes[0]) * 32767),
      ly: clamp(dz(p.axes[1]) * 32767),
      rx: clamp(dz(p.axes[2]) * 32767),
      ry: clamp(dz(p.axes[3]) * 32767),
    };
  }
  if (gp.physName) { gp.physName = ''; bus.emit('gp-state', gp); }
  return null;
}

function computeState() {
  let buttons = mouseBtns;
  let lx = uiStick.lx, ly = uiStick.ly, rx = mouseRx, ry = mouseRy;
  for (const name of uiBtns) buttons |= (1 << BTN[name]);
  if (gp.enabled) {
    if (heldKeys.has('KeyA')) lx = -32767;
    if (heldKeys.has('KeyD')) lx = heldKeys.has('KeyA') ? 0 : 32767;
    if (heldKeys.has('KeyW')) ly = -32767;
    if (heldKeys.has('KeyS')) ly = heldKeys.has('KeyW') ? 0 : 32767;
    if (heldKeys.has('ArrowLeft')) rx = -32767;
    if (heldKeys.has('ArrowRight')) rx = heldKeys.has('ArrowLeft') ? 0 : 32767;
    if (heldKeys.has('ArrowUp')) ry = -32767;
    if (heldKeys.has('ArrowDown')) ry = heldKeys.has('ArrowUp') ? 0 : 32767;
    for (const code of heldKeys) {
      const bn = CODE_TO_BTN[code];
      if (bn) buttons |= (1 << BTN[bn]);
    }
  }
  const phys = readPhysical();
  if (phys) {
    buttons |= phys.buttons;
    if (phys.lx) lx = phys.lx;
    if (phys.ly) ly = phys.ly;
    if (phys.rx) rx = phys.rx;
    if (phys.ry) ry = phys.ry;
  }
  return { buttons, lx, ly, rx, ry };
}

function push(force = false) {
  const s = computeState();
  const key = `${s.buttons}:${s.lx}:${s.ly}:${s.rx}:${s.ry}`;
  if (!force && key === lastSent) return;
  lastSent = key;
  sendControl({ type: 'gamepad_state', ...s });
}

export function releaseAll() {
  heldKeys.clear();
  uiBtns.clear();
  uiStick = { lx: 0, ly: 0 };
  mouseBtns = 0;
  mouseRx = 0; mouseRy = 0;
  clearTimeout(mouseDecayTimer);
  lastSent = '0:0:0:0:0';
  sendControl({ type: 'gamepad_release' });
}

export function setGamepadMode(on) {
  gp.enabled = !!on;
  if (!gp.enabled) releaseAll();
  $('#tb-gp')?.classList.toggle('on', gp.enabled);
  bus.emit('gp-state', gp);
  if (gp.enabled) {
    $('#viewport')?.focus({ preventScroll: true });
    toast('🎮 Xbox 虚拟手柄已开启：WASD=左摇杆，点画面锁鼠标=右摇杆视角，左/右键=RT/LT，Shift=A，Space=X，F=Y，C=B', 'ok', 6000);
  }
}

export function setUiButton(name, down) {
  if (!(name in BTN)) return;
  if (down) uiBtns.add(name); else uiBtns.delete(name);
  push(true);
}

export function setUiStick(lx, ly) {
  uiStick = { lx: clamp(lx), ly: clamp(ly) };
  push(true);
}

export function feedMouseDelta(dx, dy) {
  if (!gp.enabled) return;
  // 把鼠标瞬间速度映射成右摇杆偏转，停手 70ms 自动回中
  const k = 1400 * gp.mouseSens;
  mouseRx = clamp(dx * k);
  mouseRy = clamp(dy * k);
  push();
  clearTimeout(mouseDecayTimer);
  mouseDecayTimer = setTimeout(() => { mouseRx = 0; mouseRy = 0; push(); }, 70);
}

export function feedMouseButton(button, down) {
  if (!gp.enabled) return;
  const bit = button === 0 ? (1 << BTN.RT) : button === 2 ? (1 << BTN.LT) : button === 1 ? (1 << BTN.RS) : 0;
  if (!bit) return;
  if (down) mouseBtns |= bit; else mouseBtns &= ~bit;
  push(true);
}

export function initGamepad() {
  document.addEventListener('keydown', e => {
    if (!gp.enabled || isTypingTarget(e.target) || document.querySelector('.modal:not(.hidden)')) return;
    if (e.key === 'F9') return;
    if (e.code === 'Escape') return;
    if (['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.code) || CODE_TO_BTN[e.code]) {
      e.preventDefault();
      if (!heldKeys.has(e.code)) { heldKeys.add(e.code); push(true); }
    }
  });
  document.addEventListener('keyup', e => {
    if (!heldKeys.has(e.code)) return;
    e.preventDefault();
    heldKeys.delete(e.code);
    push(true);
  });
  window.addEventListener('blur', () => { if (gp.enabled || heldKeys.size || mouseBtns) releaseAll(); });
  window.addEventListener('gamepadconnected', e => {
    gp.physName = e.gamepad.id;
    toast(`🎮 已检测到本机手柄并自动直通：${e.gamepad.id}`, 'ok', 4000);
    bus.emit('gp-state', gp);
  });
  window.addEventListener('gamepaddisconnected', () => { gp.physName = ''; releaseAll(); bus.emit('gp-state', gp); });
  bus.on('estop', releaseAll);
  $('#tb-gp')?.addEventListener('click', () => setGamepadMode(!gp.enabled));
  // 40Hz 轮询本机实体手柄（无手柄时零发送）
  tickTimer = setInterval(() => {
    if (gp.physEnabled && navigator.getGamepads) {
      const hasPhys = readPhysical();
      if (hasPhys) push();
    }
  }, 25);
}
