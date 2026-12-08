import { $, api, bus, state, call, esc } from './util.js';
import { connectControl } from './ws.js';
import { initViewport, startStream } from './viewport.js';
import { initAgent, renderBadges, renderChips } from './agent.js';
import { initSettings } from './settings.js';
import { initDock, refreshInfo, setMode, renderDock } from './dock.js';
import { initGamepad } from './gamepad.js';

function renderTop() {
  const info = state.info; if (!info) return;
  const st = info.status || {}, b = $('#conn-badge');
  let cls = 'bad', text = '未连接';
  if (info.mode === 'mock') { cls = 'warn'; text = '演示模式'; }
  else if (st.connected) { cls = 'ok'; text = `已连接 ${st.host}`; }
  b.className = `badge ${cls}`; b.querySelector('span').textContent = text;
  b.title = info.error || '';
  const pills = [];
  if (st.connected || info.mode === 'mock') {
    pills.push(`<span class="pill ${st.udc_state === 'configured' ? 'ok' : 'bad'}">USB ${esc(st.udc_state || '—')}</span>`);
    const hres = st.hdmi_resolution || '无信号';
    const hfps = st.hdmi_signal && st.hdmi_fps ? ` ${Math.round(st.hdmi_fps)}fps` : '';
    pills.push(`<span class="pill ${st.hdmi_signal ? 'ok' : 'bad'}">HDMI ${esc(hres)}${esc(hfps)}</span>`);
    if (st.profile) pills.push(`<span class="pill">${esc(st.profile)}</span>`);
    if (st.boot_id) pills.push(`<span class="pill ${st.boot_id_changed ? 'bad' : ''}" title="Pi boot ID">${st.boot_id_changed ? '⚠ Pi 已重启 ' : 'boot '}${esc(st.boot_id.slice(0, 8))}</span>`);
  }
  $('#pills').innerHTML = pills.join('');
}

async function boot() {
  [state.config, state.presets] = await Promise.all([api('/api/config'), api('/api/presets')]);
  state.mode = state.config.active_mode;
  await refreshInfo();
  initViewport();
  initGamepad();
  initDock();
  initAgent();
  initSettings();
  connectControl();
  await setMode(state.mode, false);
  renderBadges(); renderChips(); renderTop();
  bus.on('info', renderTop);
  bus.on('status', renderTop);
  bus.on('config', async () => { renderBadges(); await refreshInfo(); startStream(); });
  bus.on('mode', renderChips);
  $('#btn-estop').onclick = () => call('/api/estop', {}, null);
  document.addEventListener('keydown', e => { if (e.key === 'F9') { e.preventDefault(); call('/api/estop', {}, null); } });
  setInterval(refreshInfo, 4000);
}

boot().catch(e => {
  console.error(e);
  document.body.insertAdjacentHTML('beforeend', `<pre style="color:#fda4af;padding:20px">启动失败：${esc(e.message)}</pre>`);
});
