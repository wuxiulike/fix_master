// 低延迟控制通道 /ws/control
import { bus, state, toast, api } from './util.js';

let ws = null, backoff = 500, opened = false;

export function sendControl(msg) {
  if (ws && ws.readyState === 1) { ws.send(JSON.stringify(msg)); return; }
  // 回退到 REST
  const t = msg.type;
  if (t === 'mouse_click') api('/api/kvm/input/mouse', { body: { action: 'click', x: msg.x, y: msg.y, width: msg.width, height: msg.height, button: msg.button || 'left', double: !!msg.double } }).catch(e => toast(e.message, 'err'));
  else if (t === 'mouse_move') api('/api/kvm/input/mouse', { body: { action: 'move', x: msg.x, y: msg.y, width: msg.width, height: msg.height } }).catch(() => {});
  else if (t === 'mouse_move_relative') api('/api/kvm/input/mouse', { body: { action: 'relative', dx: msg.dx, dy: msg.dy } }).catch(() => {});
  else if (t === 'mouse_scroll') api('/api/kvm/input/mouse', { body: { action: 'scroll', amount: msg.amount } }).catch(() => {});
  else if (t === 'gamepad_state') api('/api/kvm/input/gamepad', { body: { buttons: msg.buttons, lx: msg.lx, ly: msg.ly, rx: msg.rx, ry: msg.ry } }).catch(() => {});
  else if (t === 'gamepad_release') api('/api/kvm/input/gamepad', { body: { release: true } }).catch(() => {});
  else if (t === 'key_press') api('/api/kvm/input/key', { body: { key: msg.key } }).catch(e => toast(e.message, 'err'));
  else if (t === 'key_combo') api('/api/kvm/input/combo', { body: { keys: msg.keys } }).catch(e => toast(e.message, 'err'));
  else if (t === 'type') api('/api/kvm/input/type', { body: { text: msg.text } }).catch(e => toast(e.message, 'err'));
}

export function connectControl() {
  const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/control`;
  ws = new WebSocket(url);
  ws.onopen = () => { backoff = 500; opened = true; bus.emit('ws', true); };
  ws.onmessage = ev => {
    let m; try { m = JSON.parse(ev.data); } catch { return; }
    switch (m.type) {
      case 'status_update':
        if (state.info) { state.info.status = m.status; state.info.error = m.error || ''; }
        bus.emit('status', m); break;
      case 'action_overlay': bus.emit('overlay', m); break;
      case 'macro_state': if (state.info) state.info.macro = m; bus.emit('macro', m); break;
      case 'error':
        if (m.code === 'abs_mouse_unsupported') bus.emit('abs-mouse-unsupported', m);
        else toast(m.message, 'err', 5000);
        break;
      case 'estop': toast('🛑 已紧急停止：宏与 AI 均已终止', 'warn', 4000); bus.emit('estop'); break;
    }
  };
  ws.onclose = () => {
    if (opened) bus.emit('ws', false);
    setTimeout(connectControl, backoff);
    backoff = Math.min(backoff * 2, 8000);
  };
  ws.onerror = () => ws.close();
}
