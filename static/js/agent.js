// AI 副驾：对话、工具卡片、审批、自主模式
import { $, api, bus, state, esc, toast } from './util.js';

const box = $('#messages');
let ws = null, streams = {}, toolCards = {}, scrollLock = false;

const TOOL_NAMES = {
  capture_screen: '👁 观察画面', mouse_click: '🖱 点击', mouse_move: '🖱 移动鼠标', mouse_move_relative: '🕹 相对移动', mouse_scroll: '🖱 滚轮', gamepad_input: '🎮 手柄操作', gamepad_sequence: '🎮 手柄序列', key_press: '⌨ 按键', key_sequence: '⌨ 连续按键', key_combo: '⌨ 组合键',
  type_text: '⌨ 输入文本', wait_seconds: '⏳ 等待', get_hardware_status: '🔌 读取硬件状态', run_diagnostic: '🩺 诊断',
  mount_iso_profile: '💿 切换镜像', enter_bios_burst: '⚡ 连按进 BIOS', toggle_ami_minimal_usb: '🛠 AMI 精简 USB',
  toggle_720p_edid: '📺 720p EDID', run_live_tap: '👆 Live 触控', request_user_input: '🙋 请求用户',
};
const CHIPS = {
  install: ['检查当前画面，告诉我处于什么阶段', '帮我进入 BIOS，并从 U 盘（虚拟光驱）启动', '继续安装向导的下一步', '检查安装是否完成并验收系统'],
  repair: ['诊断一下目标机当前状态', '打开终端，运行 lsblk 看看磁盘', '检查网络是否连通', '查看开机/内核错误日志'],
  gaming: ['看看画面，这是什么游戏？', '开始玩，目标是尽量拿高分', '把角色移到金色目标附近并点击它'],
};

function md(text) {
  let s = esc(text);
  s = s.replace(/```(\w*)\n?([\s\S]*?)```/g, (_, l, c) => `<pre>${c.replace(/\n$/, '')}</pre>`);
  s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
  return s.replace(/\n/g, '<br>').replace(/<\/pre><br>/g, '</pre>');
}
function add(node) {
  box.appendChild(node);
  if (!scrollLock) box.scrollTop = box.scrollHeight;
  return node;
}
box.addEventListener('scroll', () => { scrollLock = box.scrollTop + box.clientHeight < box.scrollHeight - 60; });
function el(cls, html) { const d = document.createElement('div'); d.className = cls; d.innerHTML = html; return d; }

function argsText(a) {
  const s = Object.entries(a || {}).map(([k, v]) => `${k}=${typeof v === 'string' ? JSON.stringify(v) : JSON.stringify(v)}`).join(' ');
  return s.length > 140 ? s.slice(0, 140) + '…' : s;
}

function handle(ev, replay = false) {
  switch (ev.type) {
    case 'user_message': add(el('msg user', md(ev.text))); break;
    case 'assistant_start': {
      const n = el('msg ai', '<span class="typing">…</span>');
      n.dataset.id = ev.msg_id; n.style.display = 'none';
      streams[ev.msg_id] = { node: n, text: '', reasoning: '' };
      add(n); break;
    }
    case 'reasoning_delta': case 'assistant_delta': {
      const s = streams[ev.msg_id]; if (!s) break;
      if (ev.type === 'assistant_delta') s.text += ev.text; else s.reasoning += ev.text;
      s.node.style.display = '';
      s.node.innerHTML = (s.reasoning ? `<details open><summary>思考中…</summary><div>${esc(s.reasoning)}</div></details>` : '') + md(s.text);
      if (!scrollLock) box.scrollTop = box.scrollHeight;
      break;
    }
    case 'assistant_end': {
      let n = streams[ev.msg_id]?.node;
      delete streams[ev.msg_id];
      if (!n) { n = el('msg ai', ''); add(n); }
      if (!ev.text && !ev.reasoning) { n.remove(); break; }
      n.style.display = '';
      n.innerHTML = (ev.reasoning ? `<details><summary>💭 思考过程</summary><div>${esc(ev.reasoning)}</div></details>` : '') + md(ev.text);
      break;
    }
    case 'observation': {
      const t = { vision: '👁 已附带画面', helper: '👁 视觉助手描述', none: '⚠ 模型看不到画面', error: '⚠ 观察失败' }[ev.mode] || '👁';
      if (ev.mode === 'helper') add(el('obs', `<details><summary>${t}</summary><div>${esc(ev.text)}</div></details>`));
      else add(el('obs', `${t}${ev.mode === 'vision' ? '' : '：' + esc(ev.text)}`));
      break;
    }
    case 'tool_call': {
      const c = el('tool', `<div class="t">${TOOL_NAMES[ev.name] || esc(ev.name)}</div><div class="a">${esc(argsText(ev.args))}</div>`);
      toolCards[ev.id] = c; add(c); break;
    }
    case 'tool_result': {
      const c = toolCards[ev.id]; if (!c) break;
      const r = el('r' + (ev.ok ? '' : ' bad'), esc((ev.text || '').slice(0, 300)));
      c.appendChild(r); c.style.borderLeftColor = ev.ok ? '#10b981' : '#f43f5e'; break;
    }
    case 'approval_required': {
      const a = el('approval' + (replay ? ' done' : ''), `<div class="h">🛡️ 需要你的批准</div><div>${esc(ev.description)}</div>
        <div class="a" style="color:#8b97ad;font-size:12px;margin-top:4px">${esc(argsText(ev.args))}</div>
        <div class="b"><button class="btn primary small" data-a="1">批准执行</button><button class="btn danger small" data-a="0">拒绝</button></div>`);
      a.dataset.id = ev.id;
      if (replay) a.querySelector('.b').remove();
      a.querySelectorAll('button').forEach(b => b.onclick = async () => {
        a.querySelector('.b')?.remove();
        try { await api(`/api/agent/approve/${ev.id}`, { body: { approved: b.dataset.a === '1' } }); } catch (e) { toast(e.message, 'err'); }
      });
      add(a); break;
    }
    case 'approval_resolved': {
      const a = box.querySelector(`.approval[data-id="${ev.id}"]`);
      if (a) { a.classList.add('done'); a.querySelector('.b')?.remove(); a.insertAdjacentHTML('beforeend', `<div style="margin-top:6px">${ev.approved ? '✅ 已批准' : '⛔ 已拒绝'}</div>`); }
      break;
    }
    case 'user_input_required': {
      const c = el('card-ask', `<b>🙋 AI 需要你协助</b><div style="margin:4px 0">${esc(ev.reason)}</div>${ev.is_password ? '<button class="btn accent small">🔐 打开安全输入</button>' : ''}<div class="hint">处理完后，在下方发消息让 AI 继续。</div>`);
      c.querySelector('button')?.addEventListener('click', () => bus.emit('open-secret'));
      add(c); break;
    }
    case 'notice': add(el('note', esc(ev.message))); break;
    case 'error': add(el('note err', '⚠ ' + esc(ev.message))); break;
    case 'step_progress': if (ev.auto) setBadge(`自主执行 ${ev.step}/${ev.total}`, 'run'); break;
    case 'state': setState(ev.state); break;
    case 'done': break;
    case 'reset': box.innerHTML = ''; streams = {}; toolCards = {}; welcome(); break;
    case 'sync':
      box.innerHTML = ''; streams = {}; toolCards = {};
      if (!ev.events.length) welcome();
      ev.events.forEach(e => handle(e, true));
      setState(ev.state);
      break;
  }
}

function welcome() {
  add(el('note', '👋 我是 AI 副驾：可以看屏幕、点鼠标、敲键盘，帮你装系统、修机器、甚至玩游戏。'));
}

function setBadge(text, kind) {
  const b = $('#agent-state');
  b.className = 'badge small ' + kind; b.querySelector('span').textContent = text;
}
function setState(s) {
  state.agentState = s;
  setBadge({ idle: '空闲', running: 'AI 执行中…', waiting_approval: '等待你批准' }[s] || s, s === 'idle' ? '' : s === 'running' ? 'run' : 'warn');
  const btn = $('#btn-send');
  const running = s !== 'idle';
  btn.textContent = running ? '■ 停止' : '发送';
  btn.className = 'btn ' + (running ? 'danger' : 'primary');
  bus.emit('agent-state', s);
}

export function connectAgent() {
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/agent`);
  ws.onmessage = e => { try { handle(JSON.parse(e.data)); } catch (err) { console.error(err); } };
  ws.onclose = () => setTimeout(connectAgent, 1500);
}

export async function startAgent({ message, mode, attach_frame = true, auto_loop = false, max_steps, step_interval_ms = 800 }) {
  try {
    await api('/api/agent/chat', { body: { message, mode: mode || state.mode, attach_frame, auto_loop, max_steps, step_interval_ms } });
    return true;
  } catch (e) { toast(e.message, 'err', 5000); return false; }
}
export async function stopAgent() { try { await api('/api/agent/stop', { body: {} }); } catch (e) { toast(e.message, 'err'); } }

export function renderBadges() {
  const c = state.config; if (!c) return;
  const llm = c.llm, v = c.vision;
  const hasKey = llm.api_key_set || llm.provider === 'ollama';
  let html = `<span class="lb ${hasKey ? 'ok' : 'warn'}" id="lb-llm">${esc(llm.provider)} · ${esc(llm.model)}${hasKey ? '' : ' · 未配置密钥'}</span>`;
  if (llm.supports_vision) html += '<span class="lb ok">👁 原生视觉</span>';
  else if (v.enabled) html += `<span class="lb ok">👁 视觉助手 · ${esc(v.model)}</span>`;
  else html += '<span class="lb warn" id="lb-vis">⚠ AI 看不到画面（点此配置）</span>';
  html += `<span class="lb ${llm.enable_thinking ? 'ok' : ''}" id="lb-think" style="cursor:pointer" title="点击一键切换思考模式">${llm.enable_thinking ? '💭 思考: 开' : '⚡ 思考: 关'}</span>`;
  $('#llm-badges').innerHTML = html;
  $('#lb-llm')?.addEventListener('click', () => !hasKey && bus.emit('open-settings'));
  $('#lb-vis')?.addEventListener('click', () => bus.emit('open-settings'));
  $('#lb-think')?.addEventListener('click', async () => {
    const next = !state.config.llm.enable_thinking;
    try {
      const r = await api('/api/config', { method: 'PUT', body: { llm: { enable_thinking: next } } });
      state.config = r.config;
      renderBadges();
      toast(next ? '💭 已开启思考模式' : '⚡ 已关闭思考模式（响应更快）', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  });
}

export function renderChips() {
  $('#chips').innerHTML = (CHIPS[state.mode] || []).map(t => `<button class="chip">${esc(t)}</button>`).join('');
  $('#chips').querySelectorAll('.chip').forEach(b => b.onclick = () => { $('#prompt').value = b.textContent; $('#prompt').focus(); });
}

async function send() {
  if (state.agentState !== 'idle') { await stopAgent(); return; }
  const ta = $('#prompt'), text = ta.value.trim();
  if (!text) return;
  const auto = $('#opt-auto').checked;
  const ok = await startAgent({
    message: text, attach_frame: $('#opt-frame').checked, auto_loop: auto,
    max_steps: auto ? Number($('#opt-steps').value) || 20 : undefined,
  });
  if (ok) ta.value = '';
}

export function initAgent() {
  $('#btn-send').onclick = send;
  $('#prompt').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
  $('#opt-auto').onchange = e => $('#steps-wrap').classList.toggle('hidden', !e.target.checked);
  $('#btn-clear').onclick = async () => { try { await api('/api/agent/reset', { body: {} }); } catch (e) { toast(e.message, 'err'); } };
  bus.on('pick', p => { const ta = $('#prompt'); ta.value += `${ta.value && !ta.value.endsWith(' ') ? ' ' : ''}(${p.x}, ${p.y})`; ta.focus(); });
  bus.on('estop', () => {});
  renderChips();
  connectAgent();
}
