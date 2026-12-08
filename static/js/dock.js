// 底部操作坞：按模式切换面板 + 通用快捷键/文本输入/安全密码
import { $, $$, api, bus, state, toast, call, confirmDialog, openModal, closeModal, esc, busy } from './util.js';
import { sendControl } from './ws.js';
import { opts, setOpt } from './viewport.js';
import { startAgent, stopAgent } from './agent.js';
import { openMacroEditor } from './settings.js';
import { gp, setGamepadMode, setUiButton, setUiStick, releaseAll as gpReleaseAll } from './gamepad.js';

const PROFILES = { 'boot-ubuntu': 'Ubuntu 安装盘', 'boot-windows': 'Windows 安装盘', runtime: '运行态（无安装盘）', safe: '安全态' };
const CMDS = ['lsblk -dn -o NAME,MODEL,SIZE,TRAN', 'ip a', 'df -h', 'free -h', 'lsb_release -ds', 'dmesg | tail -n 30'];
const STEP_NAMES = ['链路就绪', '挂载镜像', '进入引导', '安装系统', '验收启动'];
let manual = JSON.parse(localStorage.getItem('zk-steps') || '[false,false,false,false,false]');
let macros = [];

const panels = {
  install: () => `<div class="panel-grid">
    <div class="group" style="flex:1 1 100%"><h5>安装向导（点击步骤可手动打勾）</h5><div class="steps" id="inst-steps">
      ${STEP_NAMES.map((n, i) => `<div class="step" data-s="${i}"><b>${i + 1}</b>${n}</div>`).join('')}</div></div>
    <div class="group"><h5>① 虚拟安装盘（USB Profile）</h5>
      <div class="seg" id="profile-seg">${Object.entries(PROFILES).map(([k, v]) => `<button data-profile="${k}" title="${v}">${v.split('（')[0].replace(' 安装盘', '')}</button>`).join('')}</div>
      <div class="hint" id="profile-hint">—</div></div>
    <div class="group"><h5>② 进入 BIOS / 引导</h5>
      <div class="row"><button class="btn small" id="btn-bios-none">⚡ 连按 DEL（18 秒窗口）</button><button class="btn small" id="btn-bios-reset">🔁 USB 重置触发</button></div>
      <div class="hint">先让目标机重启，再点按钮。</div></div>
    <div class="group"><h5>③ 兼容性工具</h5>
      <label class="switch"><input type="checkbox" id="sw-ami"><i></i>AMI 精简 USB（键盘+ISO）</label>
      <label class="switch"><input type="checkbox" id="sw-edid"><i></i>720p EDID（采集不到画面时）</label>
      <div class="row"><button class="btn small" id="btn-tap-deploy">👆 部署 Live 触控</button><button class="btn small" id="btn-tap-mode">触控点击模式</button></div></div>
    <div class="group"><h5>④ 一键托管</h5><button class="btn primary" id="btn-ai-install">🤖 让 AI 自动装 Ubuntu</button>
      <div class="hint">需你授权整盘清除</div></div></div>`,

  repair: () => `<div class="panel-grid">
    <div class="group"><h5>硬件体检</h5><div class="row"><button class="btn small primary" id="btn-health">🩺 一键体检</button>
      <select id="diag-select">${(state.info?.diagnostics || []).map(d => `<option>${d}</option>`).join('')}</select><button class="btn small" id="btn-diag">运行</button></div>
      <pre class="out hidden" id="diag-out"></pre></div>
    <div class="group"><h5>目标机终端快捷命令</h5><div class="keys"><button id="btn-open-term">🖥 打开终端</button>
      ${CMDS.map(c => `<button data-cmd="${esc(c)}">${esc(c.split(' ')[0])}</button>`).join('')}</div>
      <div class="hint">命令会输入到目标机当前焦点窗口并回车</div></div>
    <div class="group"><h5>AI 协助</h5><button class="btn accent" id="btn-ai-diag">🤖 AI 诊断当前状态</button></div>
    <div class="group" style="flex:1 1 100%"><h5>截图时间线（点击放大）</h5><div class="gallery" id="gallery"><span class="hint">暂无截图</span></div></div></div>`,

  gaming: () => `<div class="panel-grid">
    <div class="group"><h5>🎮 Xbox USB 虚拟手柄（GTA6 / 主机串流）</h5>
      <label class="switch"><input type="checkbox" id="sw-xbox-gp"><i></i>键鼠模拟 Xbox 手柄（支持长按 + 鼠标转视角）</label>
      <div class="range">视角灵敏度 <input type="range" id="gp-sens" min="0.5" max="3.0" step="0.1" value="${gp.mouseSens}"><span id="gp-sens-v">${gp.mouseSens.toFixed(1)}x</span></div>
      <div class="hint" id="gp-phys">${gp.physName ? '✅ 已直通本机手柄：' + esc(gp.physName.slice(0, 36)) : '本机插/连实体手柄会自动直通 · 键位：WASD左摇杆 / 方向键&锁鼠标右摇杆 / 左右键=RT/LT / Shift=A / Space=X / F=Y / C=B / M=Menu'}</div></div>
    <div class="group"><h5>虚拟 Xbox 手柄（按住持续生效）</h5><div class="row" style="gap:12px">
      <div class="pad"><span></span><button data-gp-stick="0,-32767">↑</button><span></span><button data-gp-stick="-32767,0">←</button><button data-gp-btn="LS" title="按左摇杆">LS</button><button data-gp-stick="32767,0">→</button><span></span><button data-gp-stick="0,32767">↓</button><span></span></div>
      <div class="act-pad">${['A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'VIEW', 'MENU', 'XBOX', 'RS'].map(k => `<button data-gp-btn="${k}">${k}</button>`).join('')}</div></div></div>
    <div class="group"><h5>宏</h5><div class="row"><select id="macro-select" style="max-width:170px"></select>
      <button class="btn small primary" id="macro-run">▶</button><button class="btn small danger" id="macro-stop">■</button></div>
      <div class="row"><button class="btn small" id="macro-new">＋ 新建宏</button><span id="macro-status" class="hint" style="margin:0"></span></div></div>
    <div class="group"><h5>🤖 AI 视觉托管</h5>
      <div class="range">间隔 <input type="range" id="ai-interval" min="0" max="2000" step="100" value="100"><span id="ai-interval-v">0.1s</span></div>
      <div class="row">步数 <input type="number" id="ai-steps" value="60" min="1" max="300" style="width:72px"><button id="btn-ai-game" class="btn primary">开始托管</button></div></div></div>`,
};

function bindPanel() {
  const m = state.mode;
  if (m === 'install') {
    $('#profile-seg').onclick = async e => {
      const b = e.target.closest('[data-profile]'); if (!b) return;
      const p = b.dataset.profile;
      if (!(await confirmDialog({ title: '切换 USB Profile', html: `将切换为 <b>${esc(PROFILES[p])}</b>。<br>这会重建 USB 设备，目标机会重新枚举。若安装器正在读取镜像，请勿切换！`, okText: '切换' }))) return;
      await busy(b, async () => { const r = await call('/api/kvm/profile', { profile: p }); if (r) { await refreshInfo(); } });
    };
    $('#btn-bios-none').onclick = async () => {
      if (!(await confirmDialog({ title: '连按 DEL 进入 BIOS', html: '请先<b>让目标机重启</b>（或确认它正在重启）。点击确定后将在 18 秒内连续按 DEL。' }))) return;
      await call('/api/kvm/boot-entry', { key: 'DELETE', trigger: 'none' });
    };
    $('#btn-bios-reset').onclick = async () => {
      if (!(await confirmDialog({ title: 'USB 重置触发进入 BIOS', html: '将在 Pi 本地提交 Enter 并等待 USB 重连，然后连按 DEL。<br>仅在目标机正停在等待 Enter 的界面时使用。', danger: true, okText: '执行' }))) return;
      await call('/api/kvm/boot-entry', { key: 'DELETE', trigger: 'confirm_usb_reset' });
    };
    for (const [id, path, name, warn] of [['#sw-ami', '/api/kvm/ami-usb', 'AMI 精简 USB', '会解绑/重绑 USB gadget，目标机短暂掉线。仅在固件阶段/安装介质未被读取时使用。'], ['#sw-edid', '/api/kvm/edid-720p', '720p EDID', 'HDMI 将重新协商一次。']]) {
      const sw = $(id);
      sw.onchange = async () => {
        const want = sw.checked;
        if (!(await confirmDialog({ title: `${want ? '启用' : '关闭'} ${name}`, html: warn, danger: true }))) { sw.checked = !want; return; }
        const r = await call(path, { enable: want });
        if (!r) sw.checked = !want;
        await refreshInfo();
      };
    }
    $('#btn-tap-deploy').onclick = async e => {
      if (!(await confirmDialog({ title: '部署 Live 触控脚本', html: '将在 Ubuntu Live 里按 Ctrl+Alt+T 打开终端并输入脚本。请确认目标机已进入 Live 桌面。' }))) return;
      await busy(e.target, () => call('/api/kvm/live-tap/deploy', {}));
    };
    $('#btn-tap-mode').onclick = () => { const on = !opts.tap; setOpt('tap', on); $('#btn-tap-mode').classList.toggle('on', on); };
    $('#btn-ai-install').onclick = aiInstall;
    $('#inst-steps').onclick = e => {
      const s = e.target.closest('.step'); if (!s) return;
      manual[+s.dataset.s] = !manual[+s.dataset.s]; localStorage.setItem('zk-steps', JSON.stringify(manual)); refreshDock();
    };
  }
  if (m === 'repair') {
    $('#btn-health').onclick = async e => busy(e.target, async () => {
      const out = $('#diag-out'); out.classList.remove('hidden'); out.textContent = '体检中…';
      let text = '';
      for (const id of ['pi_health', 'usb_gadget', 'hdmi_timings']) {
        try { const r = await api('/api/kvm/diagnostic', { body: { command_id: id } }); text += `── ${id} ──\n${r.message}\n\n`; }
        catch (err) { text += `── ${id} ──\n失败: ${err.message}\n\n`; }
        out.textContent = text;
      }
    });
    $('#btn-diag').onclick = async e => busy(e.target, async () => {
      const out = $('#diag-out'); out.classList.remove('hidden');
      try { out.textContent = (await api('/api/kvm/diagnostic', { body: { command_id: $('#diag-select').value } })).message; } catch (err) { out.textContent = '失败: ' + err.message; }
    });
    $('#btn-open-term').onclick = () => call('/api/kvm/input/combo', { keys: ['CTRL', 'ALT', 'T'] }, '已发送 Ctrl+Alt+T');
    $$('[data-cmd]').forEach(b => b.onclick = () => call('/api/kvm/input/type', { text: b.dataset.cmd, press_enter: true }, null));
    $('#btn-ai-diag').onclick = () => startAgent({ message: '请观察目标机当前画面和硬件状态，诊断可能的问题并给出建议；需要时可以打开终端运行只读命令。', mode: 'repair' });
    $('#gallery').onclick = e => { const i = e.target.closest('img'); if (i) openSnap(i.dataset.name); };
    loadGallery();
  }
  if (m === 'gaming') {
    $('#sw-xbox-gp').checked = gp.enabled;
    $('#sw-xbox-gp').onchange = e => setGamepadMode(e.target.checked);
    $('#gp-sens').oninput = e => { gp.mouseSens = Number(e.target.value) || 1.4; $('#gp-sens-v').textContent = gp.mouseSens.toFixed(1) + 'x'; };
    $$('[data-gp-btn]').forEach(b => {
      const k = b.dataset.gpBtn;
      const up = () => setUiButton(k, false);
      b.addEventListener('pointerdown', e => { e.preventDefault(); setUiButton(k, true); });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => b.addEventListener(ev, up));
    });
    $$('[data-gp-stick]').forEach(b => {
      const [lx, ly] = b.dataset.gpStick.split(',').map(Number);
      const up = () => setUiStick(0, 0);
      b.addEventListener('pointerdown', e => { e.preventDefault(); setUiStick(lx, ly); });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => b.addEventListener(ev, up));
    });
    fillMacroSelect();
    $('#macro-run').onclick = () => { const id = $('#macro-select').value; if (id) call('/api/macros/' + id + '/run', {}); };
    $('#macro-stop').onclick = () => call('/api/macros/stop', {}, '宏已停止');
    $('#macro-new').onclick = () => openMacroEditor(null);
    $('#ai-interval').oninput = e => { $('#ai-interval-v').textContent = (e.target.value / 1000).toFixed(1) + 's'; };
    $('#btn-ai-game').onclick = aiGame;
  }
}

function bindHold(btn) {
  let t = null;
  const key = btn.dataset.hold;
  const fire = () => sendControl({ type: 'key_press', key });
  const stop = () => { clearInterval(t); t = null; };
  btn.addEventListener('pointerdown', e => { e.preventDefault(); fire(); stop(); t = setInterval(fire, 140); });
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => btn.addEventListener(ev, stop));
}

function fillMacroSelect() {
  const sel = $('#macro-select'); if (!sel) return;
  const cat = { gaming: '游戏', install: '装系统', repair: '维修' };
  const ordered = [...macros].sort((a, b) => (b.category === state.mode) - (a.category === state.mode));
  sel.innerHTML = ordered.map(m => `<option value="${esc(m.id)}">[${cat[m.category]}] ${esc(m.name)}</option>`).join('');
}

async function aiInstall() {
  const s = state.config.safety;
  const ok = await confirmDialog({
    title: '🤖 AI 自动装 Ubuntu', danger: true, okText: '授权并开始',
    html: `AI 将从当前画面接手，自动完成安装：<ul><li>目标盘：<b>${esc(s.target_disk_hint)}</b>（整盘清除）</li><li>账户 <b>${esc(s.install_username)}</b> · 主机名 <b>${esc(s.install_hostname)}</b> · 时区 ${esc(s.install_timezone)}</li><li>密码由你在 AI 请求时通过「🔐 安全输入」注入，不经过大模型</li></ul>高风险步骤仍会弹出批准卡片。`,
    checkLabel: `我确认授权整盘清除「${s.target_disk_hint}」，该盘数据将全部丢失`,
  });
  if (!ok) return;
  const msg = `请全自动重装 Ubuntu 26.04.1 LTS（整盘安装，无磁盘加密）。我已授权清除内置盘：${s.target_disk_hint}（在安装器 Ready to install 页面务必先核对 Installation disk 与分区，确认 USB 安装介质显示 Unchanged 再提交）。账户 ${s.install_username}，主机名 ${s.install_hostname}，时区 ${s.install_timezone}，语言 English (US)。代理：${s.proxy_url || '无'}。需要输入密码时调用 request_user_input（is_password=true），由我通过安全通道输入。请从当前画面接手，按技能流程推进，装完后验收。`;
  await startAgent({ message: msg, mode: 'install', auto_loop: true, max_steps: 120, step_interval_ms: 1000 });
}

async function aiGame() {
  if (state.agentState !== 'idle') { await stopAgent(); return; }
  const c = state.config;
  if (!c.llm.supports_vision && !c.vision.enabled &&
      !(await confirmDialog({ title: 'AI 看不到画面', html: '当前主模型不支持图片，且未启用「视觉助手」。AI 将无法玩游戏。<br>建议先到「系统配置」启用视觉助手。仍要继续吗？', okText: '仍然继续' }))) return;
  await startAgent({
    message: '请观察画面并流畅游玩这个游戏。如果是手柄/GTA 等 3D 游戏，请优先用 gamepad_input（走路/开车时设 keep_holding=true 持续按住不松手，边走边观察下一帧）或 gamepad_sequence 连续执行多步动作，不要走两步就停下，直接调工具少写废话。',
    mode: 'gaming', auto_loop: true, max_steps: Number($('#ai-steps').value) || 60, step_interval_ms: Number($('#ai-interval').value) || 100,
  });
}

// ---------- 截图时间线 ----------
async function loadGallery() {
  const g = $('#gallery'); if (!g) return;
  const list = await api('/api/kvm/snapshots').catch(() => []);
  g.innerHTML = list.length ? list.map(s => `<img src="/api/kvm/snapshots/${s.name}" data-name="${s.name}" title="${s.name}">`).join('') : '<span class="hint">暂无截图（点击画面上方「📸 截图」）</span>';
}
let snapName = '';
function openSnap(name) {
  snapName = name;
  $('#snap-title').textContent = name; $('#snap-img').src = `/api/kvm/snapshots/${name}`;
  $('#snap-dl').href = `/api/kvm/snapshots/${name}`; $('#snap-dl').download = name;
  openModal('#modal-snap');
}

// ---------- 状态联动 ----------
export async function refreshInfo() {
  try {
    state.info = await api('/api/kvm/status');
    bus.emit('info', state.info);
    refreshDock();
  } catch { /* 服务暂不可达 */ }
}
function refreshDock() {
  const st = state.info?.status || {};
  if (state.mode === 'install') {
    $$('#profile-seg button').forEach(b => b.classList.toggle('on', b.dataset.profile === st.profile));
    $('#profile-hint').textContent = st.profile ? `当前：${st.profile}${st.generation != null ? ' · gen ' + st.generation : ''}${st.iso_file ? ' · ' + st.iso_file.split('/').pop() : ''}` : '当前：未知';
    if ($('#sw-ami')) $('#sw-ami').checked = !!st.ami_minimal_usb;
    if ($('#sw-edid')) $('#sw-edid').checked = !!st.edid_720p_active;
    const auto = [st.connected && st.hdmi_signal, (st.profile || '').startsWith('boot-')];
    $$('#inst-steps .step').forEach((s, i) => s.classList.toggle('done', !!manual[i] || !!auto[i]));
    $('#btn-tap-mode')?.classList.toggle('on', opts.tap);
  }
  if (state.mode === 'gaming') {
    const m = state.info?.macro;
    if ($('#macro-status')) $('#macro-status').textContent = m?.running ? `运行中 ${m.iteration}/${m.total || '∞'}` : '';
    if ($('#sw-xbox-gp')) $('#sw-xbox-gp').checked = gp.enabled;
    if ($('#gp-phys')) $('#gp-phys').textContent = gp.physName ? `✅ 已直通本机手柄：${gp.physName.slice(0, 36)}` : '本机插/连实体手柄会自动直通 · 键位：WASD左摇杆 / 方向键&锁鼠标右摇杆 / 左右键=RT/LT / Shift=A / Space=X / F=Y / C=B / M=Menu';
  }
}

export function renderDock() {
  $('#dock-panel').innerHTML = panels[state.mode]();
  bindPanel();
  refreshDock();
}

export async function setMode(mode, persist = true) {
  state.mode = mode;
  $$('#mode-tabs button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  if (mode === 'gaming') setOpt('keyboard', opts.keyboard);
  if (mode !== 'install' && opts.tap) setOpt('tap', false);
  renderDock();
  bus.emit('mode', mode);
  if (persist) api('/api/config', { method: 'PUT', body: { active_mode: mode } }).catch(() => {});
}

// ---------- 通用栏 ----------
async function sendSecret(enter) {
  const inp = $('#secret-input'), v = inp.value;
  if (!v) return toast('请输入密码', 'warn');
  const r = await call('/api/kvm/input/secret-type', { secret: v, press_enter: enter }, '已安全输入');
  if (r) { inp.value = ''; closeModal('#modal-secret'); }
}

export function initDock() {
  $('#quick-keys').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.key) sendControl({ type: 'key_press', key: b.dataset.key });
    if (b.dataset.combo) call('/api/kvm/input/combo', { keys: b.dataset.combo.split('+') }, null);
  };
  const typeSend = async enter => {
    const i = $('#type-input'); if (!i.value) return;
    const r = await call('/api/kvm/input/type', { text: i.value, press_enter: enter }, null);
    if (r) i.value = '';
  };
  $('#type-send').onclick = () => typeSend(false);
  $('#type-send-enter').onclick = () => typeSend(true);
  $('#type-input').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) typeSend(true); });
  const openSecret = () => { openModal('#modal-secret'); setTimeout(() => $('#secret-input').focus(), 50); };
  $('#btn-secret').onclick = openSecret;
  bus.on('open-secret', openSecret);
  $('#secret-send').onclick = () => sendSecret(false);
  $('#secret-send-enter').onclick = () => sendSecret(true);
  $('#secret-input').addEventListener('keydown', e => { if (e.key === 'Enter') sendSecret(true); });
  $('#snap-del').onclick = async () => { await api(`/api/kvm/snapshots/${snapName}`, { method: 'DELETE' }); closeModal('#modal-snap'); loadGallery(); };
  $$('#mode-tabs button').forEach(b => b.onclick = () => setMode(b.dataset.mode));
  bus.on('snap', loadGallery);
  bus.on('macros', m => { macros = m; fillMacroSelect(); });
  bus.on('macro', m => { if (state.info) state.info.macro = m; refreshDock(); });
  bus.on('status', () => refreshDock());
  bus.on('opts', refreshDock);
  bus.on('gp-state', refreshDock);
  bus.on('agent-state', s => {
    const b = $('#btn-ai-game'); if (b) { b.textContent = s === 'idle' ? '开始托管' : '■ 停止托管'; b.className = 'btn ' + (s === 'idle' ? 'primary' : 'danger'); }
  });
}
