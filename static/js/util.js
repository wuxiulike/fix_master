// 公共工具：DOM、API、事件总线、全局状态、toast、确认框
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];

export const state = { config: null, info: null, presets: [], mode: 'install', agentState: 'idle' };

const listeners = {};
export const bus = {
  on(evt, fn) { (listeners[evt] ||= new Set()).add(fn); return () => listeners[evt].delete(fn); },
  emit(evt, data) { (listeners[evt] || []).forEach(fn => { try { fn(data); } catch (e) { console.error(evt, e); } }); },
};

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function extractErr(d) {
  if (!d) return '';
  if (typeof d.detail === 'string') return d.detail;
  if (Array.isArray(d.detail)) return d.detail.map(x => `${(x.loc || []).slice(1).join('.')}: ${x.msg}`).join('；');
  return d.message || d.error || '';
}

export async function api(path, opts = {}) {
  const o = { method: opts.method || (opts.body !== undefined ? 'POST' : 'GET'), headers: {} };
  if (opts.body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(opts.body); }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch { /* 非 JSON */ }
  if (!r.ok) throw new Error(extractErr(data) || `${r.status} ${r.statusText}`);
  return data;
}

export function toast(msg, kind = 'info', ms = 3200) {
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), ms);
}

/** 调用接口并 toast 结果；返回数据或 null */
export async function call(path, body, okMsg) {
  try {
    const r = await api(path, { body: body ?? {} });
    const m = okMsg ?? r?.message;
    if (m) toast(m.length > 160 ? m.slice(0, 160) + '…' : m, 'ok');
    return r;
  } catch (e) {
    toast(e.message, 'err', 5000);
    return null;
  }
}

export function confirmDialog({ title = '确认', html = '', okText = '确定', danger = false, checkLabel = '' }) {
  return new Promise(resolve => {
    const m = $('#modal-confirm');
    $('#confirm-title').textContent = title;
    $('#confirm-body').innerHTML = html;
    const wrap = $('#confirm-check-wrap'), chk = $('#confirm-check'), ok = $('#confirm-ok');
    chk.checked = false;
    wrap.classList.toggle('hidden', !checkLabel);
    $('#confirm-check-label').textContent = checkLabel;
    ok.textContent = okText;
    ok.className = 'btn ' + (danger ? 'danger' : 'primary');
    ok.disabled = !!checkLabel;
    chk.onchange = () => { ok.disabled = !chk.checked; };
    const done = v => { m.classList.add('hidden'); ok.onclick = null; $('#confirm-cancel').onclick = null; resolve(v); };
    ok.onclick = () => done(true);
    $('#confirm-cancel').onclick = () => done(false);
    m.classList.remove('hidden');
  });
}

export function openModal(id) { $(id).classList.remove('hidden'); }
export function closeModal(id) { $(id).classList.add('hidden'); }

document.addEventListener('click', e => {
  if (e.target.matches('[data-close]')) e.target.closest('.modal')?.classList.add('hidden');
  if (e.target.classList?.contains('modal') && e.target.id !== 'modal-confirm') e.target.classList.add('hidden');
});

export function isTypingTarget(el) {
  if (!el) return false;
  if (el.isContentEditable || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') return true;
  if (el.tagName === 'INPUT') {
    const t = (el.type || 'text').toLowerCase();
    return !['checkbox', 'radio', 'range', 'button', 'submit', 'reset'].includes(t);
  }
  return false;
}

/** 按钮执行期间禁用 */
export async function busy(btn, fn) {
  if (btn) btn.disabled = true;
  try { return await fn(); } finally { if (btn) btn.disabled = false; }
}
