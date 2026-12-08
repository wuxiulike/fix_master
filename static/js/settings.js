// 设置弹窗 + 宏管理 + 宏编辑器
import { $, $$, api, bus, state, toast, openModal, closeModal, call, esc } from './util.js';

const PATHS = () => $$('#modal-settings [data-path]');
const getPath = (o, p) => p.split('.').reduce((a, k) => a?.[k], o);
function setPath(o, p, v) { const ks = p.split('.'); const last = ks.pop(); ks.reduce((a, k) => (a[k] ||= {}), o)[last] = v; }

function fill() {
  const c = state.config;
  PATHS().forEach(el => {
    const v = getPath(c, el.dataset.path);
    if (el.type === 'checkbox') el.checked = !!v; else el.value = v ?? '';
    el.dataset.clear = '';
  });
  fillProviders('llm', false);
  fillProviders('vision', true);
  renderMacroList();
}

function fillProviders(kind, visionOnly) {
  const sel = $(`#${kind}-provider`);
  sel.innerHTML = state.presets.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  sel.value = state.config[kind].provider || 'custom';
  updateModelList(kind, visionOnly);
}
function updateModelList(kind, visionOnly) {
  const preset = state.presets.find(p => p.id === $(`#${kind}-provider`).value);
  const models = (preset?.models || []).filter(m => !visionOnly || m.vision);
  $(`#${kind}-models`).innerHTML = models.map(m => `<option value="${esc(m.id)}">`).join('');
}
function onProvider(kind, visionOnly) {
  const preset = state.presets.find(p => p.id === $(`#${kind}-provider`).value);
  if (!preset) return;
  if (preset.base_url) $(`[data-path="${kind}.base_url"]`).value = preset.base_url;
  updateModelList(kind, visionOnly);
  const models = preset.models.filter(m => !visionOnly || m.vision);
  if (models[0]) {
    $(`[data-path="${kind}.model"]`).value = models[0].id;
    if (kind === 'llm') $('[data-path="llm.supports_vision"]').checked = !!models[0].vision;
  }
}

function collect() {
  const out = {};
  PATHS().forEach(el => {
    let v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? (el.value === '' ? null : Number(el.value)) : el.value;
    if (v === null) return;
    setPath(out, el.dataset.path, v);
  });
  out.llm.provider = $('#llm-provider').value;
  out.vision.provider = $('#vision-provider').value;
  return out;
}

export async function saveSettings() {
  const msg = $('#settings-msg');
  msg.textContent = '保存中…';
  try {
    const r = await api('/api/config', { method: 'PUT', body: collect() });
    state.config = r.config;
    bus.emit('config', state.config);
    msg.textContent = r.reconnected ? '已保存，并重新连接设备' : '已保存';
    toast(r.reconnected ? '配置已保存，已重新连接' : '配置已保存', 'ok');
    return true;
  } catch (e) { msg.textContent = '保存失败：' + e.message; toast(e.message, 'err', 5000); return false; }
}

async function runTest(kind) {
  const out = $(`#test-${kind}-res`);
  out.className = 'test-result'; out.textContent = '测试中…';
  if (!(await saveSettings())) { out.textContent = ''; return; }
  try {
    const r = await api(`/api/config/test-${kind}`, { body: {} });
    out.className = 'test-result ' + (r.ok ? 'ok' : 'bad');
    out.textContent = r.ok ? `✅ 成功 ${r.latency_ms}ms：${(r.reply || '').slice(0, 60)}` : `❌ ${r.error}`;
  } catch (e) { out.className = 'test-result bad'; out.textContent = '❌ ' + e.message; }
}

// ---------- 宏 ----------
let macros = [], editingId = null;
export async function loadMacros() { macros = await api('/api/macros'); bus.emit('macros', macros); renderMacroList(); return macros; }
function renderMacroList() {
  const box = $('#macro-list'); if (!box) return;
  const cat = { gaming: '游戏', install: '装系统', repair: '维修' };
  box.innerHTML = macros.map(m => `<div class="macro-item" data-id="${esc(m.id)}"><div class="nm"><b>${esc(m.name)}</b> <small>${cat[m.category]} · ${m.steps.length} 步 · 循环 ${m.loop_count || '∞'}</small></div>
    <button class="btn small" data-act="edit">编辑</button><button class="btn small danger" data-act="del">删除</button></div>`).join('') || '<p class="hint">暂无宏</p>';
}
export const dsl = {
  parse(text) {
    const steps = [];
    for (const raw of text.split('\n')) {
      const line = raw.trim(); if (!line || line.startsWith('#')) continue;
      const [cmd, ...rest] = line.split(/\s+/), arg = rest.join(' ');
      if (cmd === 'key') steps.push({ action: 'key_press', value: arg });
      else if (cmd === 'combo') steps.push({ action: 'key_combo', value: arg });
      else if (cmd === 'type') steps.push({ action: 'type', value: arg });
      else if (cmd === 'sleep') steps.push({ action: 'sleep', duration_ms: Number(arg) || 100 });
      else if (cmd === 'click' || cmd === 'move') {
        const [x, y] = rest.map(Number);
        if (Number.isNaN(x) || Number.isNaN(y)) throw new Error(`坐标无效：${line}`);
        steps.push({ action: cmd === 'click' ? 'mouse_click' : 'mouse_move', x, y });
      } else throw new Error(`未知指令：${line}`);
    }
    return steps;
  },
  stringify(steps) {
    return steps.map(s => ({
      key_press: `key ${s.value}`, key_combo: `combo ${s.value}`, type: `type ${s.value}`, sleep: `sleep ${s.duration_ms}`,
      mouse_click: `click ${s.x} ${s.y}`, mouse_move: `move ${s.x} ${s.y}`,
    }[s.action])).join('\n');
  },
};
export function openMacroEditor(id) {
  editingId = id || null;
  const m = macros.find(x => x.id === id);
  $('#macro-name').value = m?.name || ''; $('#macro-cat').value = m?.category || (state.mode === 'gaming' ? 'gaming' : state.mode);
  $('#macro-loop').value = m?.loop_count ?? 1; $('#macro-steps').value = m ? dsl.stringify(m.steps) : '';
  openModal('#modal-macro');
}
async function saveMacro() {
  try {
    const name = $('#macro-name').value.trim(); if (!name) throw new Error('请填写名称');
    const steps = dsl.parse($('#macro-steps').value); if (!steps.length) throw new Error('至少需要一个步骤');
    const id = editingId || 'm-' + Math.random().toString(36).slice(2, 8);
    await api('/api/macros', { body: { id, name, category: $('#macro-cat').value, loop_count: Number($('#macro-loop').value) || 0, steps } });
    closeModal('#modal-macro'); await loadMacros(); toast('宏已保存', 'ok');
  } catch (e) { toast(e.message, 'err', 4500); }
}

export function initSettings() {
  $('#btn-settings').onclick = openSettings;
  bus.on('open-settings', openSettings);
  $('#settings-save').onclick = async () => { if (await saveSettings()) closeModal('#modal-settings'); };
  $('#llm-provider').onchange = () => onProvider('llm', false);
  $('#vision-provider').onchange = () => onProvider('vision', true);
  $('[data-path="llm.model"]').addEventListener('change', e => {
    const p = state.presets.find(x => x.id === $('#llm-provider').value);
    const m = p?.models.find(x => x.id === e.target.value);
    if (m) $('[data-path="llm.supports_vision"]').checked = !!m.vision;
  });
  $('#test-llm').onclick = () => runTest('llm');
  $('#test-vision').onclick = () => runTest('vision');
  $$('[data-clear]').forEach(b => { if (b.dataset.clear && b.dataset.clear.includes('.')) b.onclick = () => { $(`[data-path="${b.dataset.clear}"]`).value = ''; }; });
  $$('#settings-tabs button').forEach(b => b.onclick = () => {
    $$('#settings-tabs button').forEach(x => x.classList.toggle('on', x === b));
    $$('.tabpane').forEach(p => p.classList.toggle('hidden', p.dataset.pane !== b.dataset.tab));
  });
  $('#settings-new-macro').onclick = () => openMacroEditor(null);
  $('#macro-save').onclick = saveMacro;
  $('#macro-list').addEventListener('click', async e => {
    const item = e.target.closest('.macro-item'); if (!item) return;
    if (e.target.dataset.act === 'edit') openMacroEditor(item.dataset.id);
    if (e.target.dataset.act === 'del') { await api(`/api/macros/${item.dataset.id}`, { method: 'DELETE' }); await loadMacros(); }
  });
  loadMacros();
}
export function openSettings(tab) {
  fill();
  $('#settings-msg').textContent = '';
  if (typeof tab === 'string') $(`#settings-tabs [data-tab="${tab}"]`)?.click();
  openModal('#modal-settings');
}
