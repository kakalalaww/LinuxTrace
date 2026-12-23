/* LinuxTrace v1.4 read-only dashboard. Vanilla JS, no external resources; dynamic text is inserted via text nodes/textContent. */
'use strict';

const TZ = 'Asia/Shanghai';
const VIEWS = {
  overview: { label: '态势总览', sub: '一次配置修改有没有真正生效？它能否解释用户看到的故障？' },
  timeline: { label: '事件时间线', sub: '从原始事件出发：配置、身份、探针、日志、端口、eBPF 与动作都在同一条时间轴上。' },
  snapshots: { label: '配置版本', sub: '内容与元数据双轨快照：同内容重写不产生版本，权限变化也会留下版本与审计身份。' },
  incidents: { label: '故障分析', sub: '可解释规则：每条候选都绑定真实事件，并显式展示反证、缺失证据与修订历史。' },
  replay: { label: '只读回放', sub: '冻结判定时刻的候选与证据，按原始时间复演事件链；不随采集推进、不重新归因。' }
};
const SOURCE_FILTERS = [
  ['', '全部来源'], ['probe', '探针'], ['inotify', 'inotify'], ['reconcile', 'reconcile'], ['audit', 'audit'],
  ['nginx_error', 'nginx.log'], ['action', 'action'], ['bpf', 'eBPF'], ['state', 'state'], ['port', 'port'],
  ['journal', 'journal'], ['collector', 'collector']
];
const SOURCE_LABEL = { probe: 'probe', inotify: 'inotify', reconcile: 'reconcile', audit: 'audit', nginx_error: 'nginx.log', action: 'action', bpf: 'eBPF', state: 'state', port: 'port', journal: 'journal', collector: 'collector', init: 'init', snapshot: 'snapshot' };
const KIND_OPTIONS = [
  ['', '全部类型'], ['config.changed', 'config.changed'], ['static.changed', 'static.changed'], ['snapshot.baseline', 'snapshot.baseline'],
  ['probe.result', 'probe.result'], ['nginx.error', 'nginx.error'], ['audit.file_write', 'audit.file_write'], ['bpf.bind', 'bpf.bind'],
  ['service.state', 'service.state'], ['port.state', 'port.state'], ['action.check', 'action.check'], ['action.reload', 'action.reload'],
  ['action.restore', 'action.restore'], ['collector.gap', 'collector.gap'], ['collector.boot_changed', 'collector.boot_changed'],
  ['collector.warning', 'collector.warning'], ['journal.entry', 'journal.entry']
];
let searchTimer = null;
let eventsReqSeq = 0;
const cmdData = { open: false, items: [], visible: [], index: 0 };
const state = {
  view: 'overview', userPaused: false, priorPaused: false, autoBusy: false,
  overview: null, metrics: null, recentIncidents: [], recentEvents: [],
  events: [], eventsSig: '', expanded: new Set(), eventSource: '', eventKind: '', eventLimit: 120, eventOrder: 'newest', eventSearch: '', timelineHold: false, lastTimelineTouch: 0,
  snapshots: [], snapRole: '', activeSnap: null, snapDetail: null,
  incidents: [], incListSig: '', activeInc: null, activeIncRev: null, incDetail: null, pendingIncident: null,
  replayId: null, replayRange: 'incident', replayEvents: [], replayIndex: 0, replayDetail: null, replayPlaying: false, replayTimer: null,
  theme: 'light', toastTimer: null
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const dtFull = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const dtShort = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const dtClock = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

function fmtFull(us) { if (!us) return '—'; const d = new Date(Math.floor(us / 1000)); return dtFull.format(d).replace(/\//g, '-'); }
function fmtShort(us) { if (!us) return '—'; const d = new Date(Math.floor(us / 1000)); return dtShort.format(d).replace(/\//g, '-'); }
function fmtRel(ms) { if (ms === null || ms === undefined) return '—'; if (ms < 1000) return Math.round(ms) + ' ms'; if (ms < 60000) return (ms / 1000).toFixed(1) + ' s'; return (ms / 60000).toFixed(1) + ' min'; }
function shortSha(s) { return s ? String(s).slice(0, 12) : '—'; }
function oct(m) { if (m === null || m === undefined) return '—'; return '0' + Number(m).toString(8); }
function pretty(v) { try { return typeof v === 'string' ? v : JSON.stringify(v, null, 2); } catch (e) { return String(v); } }
function srcClass(src) { return String(src || 'other').replace(/[^a-z_]/g, ''); }
function srcLabel(src) { return SOURCE_LABEL[src] || String(src || '—'); }
function domainLabel(d) { return d === 'publish' ? '发布' : '业务'; }
function domainClass(d) { return d === 'publish' ? 'publish' : 'business'; }
function resultLabel(p) {
  if (!p) return '无数据';
  const map = { ok: '正常', conn_refused: '拒绝连接', timeout: '超时', body_mismatch: '正文不匹配', conn_reset: '连接重置', remote_disconnected: '远端断开', error: '探测错误' };
  if (p.result === 'http_error') return p.status_code ? 'HTTP ' + p.status_code : 'HTTP 异常';
  return map[p.result] || p.result || '未知';
}

function h(tag, props, ...children) {
  const e = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k === 'dataset') Object.assign(e.dataset, v);
      else if (k === 'style') e.setAttribute('style', v);
      else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2).toLowerCase(), v);
      else e.setAttribute(k, v === true ? '' : String(v));
    }
  }
  const add = (c) => { if (c === null || c === undefined || c === false) return; if (Array.isArray(c)) c.forEach(add); else e.append(c instanceof Node ? c : document.createTextNode(String(c))); };
  children.forEach(add);
  return e;
}
function svgEl(tag, attrs, ...children) {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (v !== undefined && v !== null && v !== false) e.setAttribute(k, String(v)); }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return e;
}
function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
function pill(text, cls, dot) { return h('span', { class: 'pill ' + (cls || 'pill-grey') }, dot ? h('span', { class: 'dot' }) : null, text); }
function kindChip(c) { const map = { strong: '强候选', moderate: '待核实', insufficient: '证据不足' }; return h('span', { class: 'kindchip kind-' + c.classification }, map[c.classification] || c.classification); }
function evSrcEl(source) { return h('span', { class: 'ev-src src-' + srcClass(source), title: 'source=' + source }, srcLabel(source)); }
function statChip(val, label) { return h('span', { class: 'stat-chip' }, h('b', {}, String(val)), label); }
function toast(msg, ms) { const t = $('#toast'); if (!t) return; t.textContent = msg; t.classList.add('show'); if (state.toastTimer) clearTimeout(state.toastTimer); state.toastTimer = setTimeout(() => t.classList.remove('show'), ms || 3200); }

async function api(path) {
  const r = await fetch(path, { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
  let data = null;
  try { data = await r.json(); } catch (e) { /* non-json error body */ }
  if (!r.ok) { const msg = data && data.error ? data.error.message : ('HTTP ' + r.status); throw new Error(msg); }
  return data;
}

/* ---------------- theme, clock, live state ---------------- */
function initTheme() {
  let saved = 'light';
  try { saved = localStorage.getItem('lt-theme') || 'light'; } catch (e) { saved = 'light'; }
  state.theme = saved === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = state.theme;
  updateThemeBtn();
}
function updateThemeBtn() {
  const b = $('#themeBtn'); if (!b) return;
  b.textContent = state.theme === 'dark' ? '☀' : '◐';
  b.setAttribute('aria-label', state.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题');
  b.title = state.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
}
function toggleTheme() {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = state.theme;
  try { localStorage.setItem('lt-theme', state.theme); } catch (e) { /* private mode */ }
  updateThemeBtn();
}
function updateClock() { const c = $('#clock'); if (c) c.textContent = dtClock.format(new Date()).replace(/\//g, '-'); }
function autoPaused() { return state.view === 'replay' || state.userPaused; }
function updateLiveIndicator() {
  const el = $('#liveIndicator'); if (!el) return;
  const txt = $('#liveText');
  if (state.view === 'replay') { el.classList.add('paused'); txt.textContent = '回放冻结'; el.title = '回放视图不自动刷新'; }
  else if (state.userPaused) { el.classList.add('paused'); txt.textContent = '自动刷新已暂停'; el.title = '点击“继续自动刷新”恢复'; }
  else { el.classList.remove('paused'); txt.textContent = '实时同步 · 2s'; el.title = '每 2 秒刷新当前视图'; }
}
function updatePauseBtn() {
  const b = $('#pauseBtn'); if (!b) return;
  if (state.view === 'replay') { b.textContent = '回放中'; b.disabled = true; b.title = '回放期间自动刷新已暂停；离开回放后恢复'; }
  else { b.disabled = false; b.textContent = state.userPaused ? '继续' : '暂停'; b.title = state.userPaused ? '恢复每 2 秒自动刷新 (P)' : '暂停自动刷新，便于阅读历史 (P)'; }
  updateLiveIndicator();
}

/* ---------------- overview ---------------- */
function kpiCard(label, value, unit, foot, tone) {
  return h('div', { class: 'kpi ' + (tone || 'info') },
    h('div', { class: 'kpi-label' }, h('span', {}, label), h('span', { 'aria-hidden': 'true' }, tone === 'good' ? '●' : tone === 'bad' ? '●' : tone === 'warn' ? '●' : '●')),
    h('div', { class: 'kpi-value' }, value, unit ? h('span', { class: 'unit' }, unit) : null),
    h('div', { class: 'kpi-foot' }, foot)
  );
}
function verCard(label, snapId, sha, sub) {
  return h('div', { class: 'ver' }, h('div', { class: 'ver-label' }, label), h('div', { class: 'ver-id', title: snapId || '' }, snapId || '暂无'), h('div', { class: 'ver-sha' }, 'sha ' + shortSha(sha)), sub ? h('div', { class: 'ver-meta' }, sub) : null);
}
function probeTone(name, p) {
  if (!p) return { tone: 'probe-idle', badge: '–', state: '无数据', cls: '' };
  if (p.result === 'ok') return { tone: 'probe-ok', badge: '✓', state: '正常' };
  if (name === 'candidate' && (p.result === 'conn_refused' || p.error_kind === 'connection_refused')) return { tone: 'probe-idle', badge: '–', state: '拒绝连接' };
  if (p.result === 'timeout' || p.result === 'body_mismatch') return { tone: 'probe-warn', badge: '!', state: resultLabel(p) };
  return { tone: 'probe-bad', badge: '!', state: resultLabel(p) };
}
function renderSide(ov) {
  const col = ov.collector || {}; const hb = col.heartbeat || {}; const alive = !!hb.present && !hb.stale;
  const sc = $('#sideCollector');
  if (sc) { clear(sc); sc.className = 'side-collector' + (alive ? '' : ' bad'); sc.append(h('span', { class: 'dot', 'aria-hidden': 'true' }), '采集器 ' + (alive ? '存活' : '心跳异常'), h('small', {}, hb.age_ms !== undefined ? fmtRel(hb.age_ms) : '—')); }
  const ss = $('#sideSources');
  if (ss) {
    clear(ss);
    const defs = [['inotify', 'inotify'], ['audit', 'audit'], ['nginx_error', 'nginx.log'], ['journal', 'journal'], ['bpf', 'eBPF']];
    for (const [key, label] of defs) {
      const src = (col.sources || {})[key] || {};
      const configured = src.configured !== false; const on = key === 'inotify' ? !!src.active : !!src.healthy;
      const cls = !configured ? 'idle' : on ? '' : 'off';
      ss.append(h('span', { class: 'side-source ' + cls, title: key + ': ' + (!configured ? '未启用' : on ? '健康' : '未就绪') }, h('span', { class: 'sdot', 'aria-hidden': 'true' }), label));
    }
  }
  const scnt = $('#sideCounts');
  if (scnt) scnt.textContent = '事件 ' + (ov.counts?.events ?? '—') + ' · 快照 ' + (ov.counts?.snapshots ?? '—') + ' · 故障 ' + (ov.counts?.incidents ?? '—') + ' · 未关闭 ' + (ov.incidents?.open_total ?? 0);
  const nb = $('#navIncBadge'); if (nb) { const n = Number(ov.incidents?.open_total || 0); nb.textContent = String(n); nb.classList.toggle('zero', n === 0); }
}
function renderTop(ov) {
  $('#modePill').textContent = '模式 ' + (ov.mode || '—') + ' · 规则 ' + (ov.rule_version || '—');
  const hb = ov.collector?.heartbeat || {}; const alive = !!hb.present && !hb.stale;
  const cp = $('#collectorPill'); cp.className = 'pill ' + (alive ? 'pill-green' : 'pill-red'); clear(cp); cp.append(h('span', { class: 'dot' }), '采集器 ' + (alive ? '存活' : '心跳异常'));
  $('#footerUpdated').textContent = '最近更新 ' + fmtFull(ov.generated_at_us);
  const sv = $('#sideVersion'); if (sv) sv.textContent = 'LinuxTrace v' + (ov.version || '—');
  renderSide(ov);
}
function miniIncident(i) {
  const s = i.summary || {};
  const unconfirmed = s.resolved_by === 'boot_changed';
  const statusLabel = i.status === 'open' ? '未关闭' : (unconfirmed ? '重启后未确认关闭' : '已解决');
  const statusCls = i.status === 'open' ? 'open' : (unconfirmed ? 'unconfirmed' : 'resolved');
  return h('button', { class: 'mini-inc', type: 'button', title: '查看故障 ' + i.incident_id, onclick: () => openIncident(i.incident_id) },
    h('div', { class: 'mini-inc-left' },
      h('div', { class: 'mini-inc-line' }, h('span', { class: 'inc-badge ' + domainClass(i.domain) }, domainLabel(i.domain)), h('span', { class: 'inc-badge ' + statusCls }, statusLabel), h('span', { class: 'mini-inc-meta' }, fmtShort(i.opened_us))),
      h('div', { class: 'mini-inc-title' }, i.title || i.kind || i.incident_id),
      h('div', { class: 'mini-inc-meta' }, (s.top_candidate || '无候选') + ' · ' + (s.top_score || 0) + '/100 · ' + ({ strong: '强候选', moderate: '待核实', insufficient: '证据不足' }[s.classification] || '—'))
    ),
    h('div', { class: 'mini-inc-right' }, h('span', { class: 'mini-inc-score' }, (s.top_score || 0) + '/100'), h('span', {}, i.status === 'open' ? '查看 →' : '复盘 →'))
  );
}
function buildPulse(met) {
  const wrap = h('div', {});
  if (!met || !Array.isArray(met.buckets)) { wrap.append(h('div', { class: 'empty' }, '暂无指标数据。')); return wrap; }
  const step = Number(met.step_s || 60); const range = Number(met.range_s || 3600); const slots = Math.max(2, Math.ceil(range / step));
  const nowUs = Number(met.now_us || (Date.now() * 1000));
  const map = new Map();
  for (const b of met.buckets) { map.set(Math.floor(Number(b.bucket_us) / (step * 1000000)) * step * 1000000, b); }
  const endBucket = Math.floor(nowUs / 1000000 / step) * step * 1000000;
  const startBucket = endBucket - (slots - 1) * step * 1000000;
  const data = [];
  for (let i = 0; i < slots; i++) {
    const t = startBucket + i * step * 1000000; const b = map.get(t) || {};
    data.push({ us: t, events: Number(b.events || 0), nginx: Number(b.nginx_errors || 0), incidents: Number(b.incidents_opened || 0) });
  }
  const totalEvents = data.reduce((a, d) => a + d.events, 0);
  const totalErrors = data.reduce((a, d) => a + d.nginx, 0);
  const totalInc = data.reduce((a, d) => a + d.incidents, 0);
  const maxE = Math.max(1, ...data.map(d => d.events));
  const sum = h('div', { class: 'pulse-summary' },
    h('span', { class: 'pulse-stat' }, h('b', {}, totalEvents), ' 事件'),
    h('span', { class: 'pulse-stat red' }, h('b', {}, totalErrors), ' nginx 错误'),
    h('span', { class: 'pulse-stat amber' }, h('b', {}, totalInc), ' 新开故障'),
    h('span', { class: 'pulse-stat' }, '峰值 ', h('b', {}, maxE), ' 事件/分')
  );
  wrap.append(sum);
  const legend = h('div', { class: 'pulse-legend' }, h('span', { class: 'pulse-key' }, h('i'), '事件 / 分钟'), h('span', { class: 'pulse-key' }, h('i', { class: 'err' }), 'nginx 错误'), h('span', { class: 'pulse-key' }, h('i', { class: 'inc' }), '新开故障'));
  if (!totalEvents) { wrap.append(h('div', { class: 'pulse-empty' }, '当前窗口内暂无事件（采集器可能刚刚重启或尚未运行）')); wrap.append(legend); return wrap; }
  const W = 720, H = 136, left = 6, right = 714, top = 14, bottom = 104;
  const X = i => left + (i / (slots - 1)) * (right - left);
  const Y = v => bottom - (v / maxE) * (bottom - top);
  const pts = data.map((d, i) => [X(i), Y(d.events)]);
  const line = pts.map((pt, i) => (i ? 'L' : 'M') + pt[0].toFixed(1) + ' ' + pt[1].toFixed(1)).join(' ');
  const svg = svgEl('svg', { viewBox: '0 0 720 136', role: 'img', 'aria-label': '近 ' + Math.round(range / 60) + ' 分钟事件活动趋势图' });
  const defs = svgEl('defs', {});
  const grad = svgEl('linearGradient', { id: 'pulseFill', x1: '0', y1: '0', x2: '0', y2: '1' });
  grad.append(svgEl('stop', { offset: '0%', class: 'pulse-stop-a' }), svgEl('stop', { offset: '100%', class: 'pulse-stop-b' }));
  defs.append(grad); svg.append(defs);
  for (const y of [top, (top + bottom) / 2, bottom]) svg.append(svgEl('line', { x1: left, x2: right, y1: y.toFixed(1), y2: y.toFixed(1), class: 'pulse-grid' }));
  svg.append(svgEl('path', { d: line + ' L' + right + ' ' + bottom + ' L' + left + ' ' + bottom + ' Z', class: 'pulse-area' }));
  svg.append(svgEl('path', { d: line, class: 'pulse-line' }));
  data.forEach((d, i) => {
    const cx = X(i).toFixed(1); const cy = Y(d.events).toFixed(1);
    const hit = svgEl('circle', { cx: cx, cy: cy, r: 7, fill: 'transparent' });
    hit.append(svgEl('title', {}, fmtShort(d.us) + ' · ' + d.events + ' 事件 · nginx 错误 ' + d.nginx + ' · 新开故障 ' + d.incidents));
    svg.append(hit);
    if (d.nginx > 0) { const c = svgEl('circle', { cx: cx, cy: 8, r: 3.2, class: 'pulse-err' }); c.append(svgEl('title', {}, fmtShort(d.us) + ' · nginx 错误 ' + d.nginx)); svg.append(c); }
    if (d.incidents > 0) { const c2 = svgEl('circle', { cx: cx, cy: 20, r: 3.5, class: 'pulse-inc' }); c2.append(svgEl('title', {}, fmtShort(d.us) + ' · 新开故障 ' + d.incidents)); svg.append(c2); }
  });
  const last = pts[pts.length - 1];
  svg.append(svgEl('circle', { cx: last[0].toFixed(1), cy: last[1].toFixed(1), r: 3.4, fill: 'var(--accent)', stroke: 'var(--surface)', 'stroke-width': 1.8 }));
  svg.append(svgEl('text', { x: left, y: 128, class: 'pulse-axis' }, fmtShort(startBucket).slice(6) + ' 起'));
  svg.append(svgEl('text', { x: right, y: 128, class: 'pulse-axis', 'text-anchor': 'end' }, '现在'));
  svg.append(svgEl('text', { x: right, y: 9, class: 'pulse-axis', 'text-anchor': 'end' }, '峰值 ' + maxE + ' 事件/分'));
  wrap.append(h('div', { class: 'pulse-chart' }, svg));
  wrap.append(legend);
  return wrap;
}
function renderOverview() {
  const root = $('#overview'); if (!root) return;
  const o = state.overview; if (!o) { clear(root); root.append(h('div', { class: 'empty' }, '正在读取 LinuxTrace 实时概览…')); return; }
  const counts = o.counts || {}; const inc = o.incidents || {}; const col = o.collector || {}; const hb = col.heartbeat || {}; const biz = o.business || {}; const met = state.metrics || {};
  const openTotal = Number(inc.open_total || 0); const alive = !!hb.present && !hb.stale;
  const entryOk = !!biz.entry_ok; const staticOk = !!biz.static_ok; const backendOk = !!biz.backend_ok;
  const resolvedInc = (state.recentIncidents || []).filter(i => i.status !== 'open');
  let tone = 'hero-good'; let glyph = '✓'; let title = '业务运行平稳，配置与运行一致'; let descParts = [];
  if (openTotal > 0) {
    tone = 'hero-bad'; glyph = '!'; title = '发现 ' + openTotal + ' 条未关闭故障';
    descParts.push('未关闭：' + (inc.open || []).slice(0, 2).map(i => i.title || i.kind).join(' / ') + (openTotal > 2 ? ' 等' : '') + '。请进入故障分析查看候选证据、反证与恢复动作。');
  } else if (o.config_state === 'publish_failed' || o.config_state === 'check_failed' || o.config_state === 'unreadable' || o.config_state === 'unknown') {
    tone = 'hero-bad'; glyph = '!'; title = '发布链路需要关注：' + o.config_state_label;
    descParts.push('配置状态为 ' + o.config_state_label + '；旧运行实例可能仍在服务，发布失败与业务故障分开记录。');
  } else if (o.config_state === 'modified_unapplied') {
    tone = 'hero-warn'; glyph = '△'; title = '配置已修改，尚未观察到生效';
    descParts.push('磁盘版本 ' + ((o.disk && o.disk.snapshot_id) || '—') + ' 与运行版本 ' + ((o.running && o.running.snapshot_id) || '暂无') + ' 不一致；在观察到重载与新代际证据前，不认定生效。');
  } else if (!(entryOk && staticOk)) {
    tone = 'hero-warn'; glyph = '!'; title = '业务探针出现异常，尚未达到故障阈值';
    descParts.push('固定入口' + (entryOk ? '正常' : '异常') + '、静态页' + (staticOk ? '正常' : '异常') + '；连续失败达到阈值后才会打开故障。');
  } else if (!alive) {
    tone = 'hero-bad'; glyph = '!'; title = '采集器心跳异常，数据可能已陈旧';
    descParts.push('最近心跳 ' + fmtRel(hb.age_ms) + '；请检查 linuxtrace-collector 服务与采集链路。');
  } else {
    descParts.push('入口、静态页与后端直连均返回预期正文，运行版本与磁盘一致，采集器心跳 ' + fmtRel(hb.age_ms) + '。');
  }
  if (openTotal === 0 && (o.config_state === 'baseline' || o.config_state === 'applied') && entryOk && staticOk && alive) {
    descParts = ['入口与静态页返回预期正文，后端直连正常；运行版本与磁盘一致（' + shortSha(o.running && o.running.sha256) + '）；采集器心跳 ' + fmtRel(hb.age_ms) + '，' + (alive ? '五源链路就绪' : '采集链路异常') + '。'];
  } else {
    descParts.push('配置 ' + o.config_state_label + ' · 运行 ' + shortSha(o.running && o.running.sha256) + ' ← 磁盘 ' + shortSha(o.disk && o.disk.sha256) + ' · 采集器' + (alive ? '心跳 ' + fmtRel(hb.age_ms) : '心跳异常') + '。');
  }
  const heroActions = h('div', { class: 'hero-actions' });
  if (openTotal > 0) heroActions.append(h('button', { class: 'btn primary small', type: 'button', onclick: () => setView('incidents') }, '查看故障 →'));
  if (o.config_state !== 'applied' && o.config_state !== 'baseline') heroActions.append(h('button', { class: 'btn ghost small', type: 'button', onclick: () => setView('snapshots') }, '查看配置差异 →'));
  heroActions.append(h('button', { class: 'btn ghost small', type: 'button', onclick: () => setView('replay') }, '历史回放'));
  const hero = h('div', { class: 'hero ' + tone },
    h('div', { class: 'hero-left' },
      h('div', { class: 'hero-kicker' }, 'System status'),
      h('div', { class: 'hero-title' }, h('span', { class: 'hero-glyph', 'aria-hidden': 'true' }, glyph), h('span', {}, title)),
      h('p', { class: 'hero-desc' }, ...descParts.flatMap((t, i) => i ? [' ', t] : [t]))
    ),
    h('div', { class: 'hero-right' }, heroActions, h('div', { class: 'hero-meta' }, '更新于 ' + fmtShort(o.generated_at_us), h('br'), 'rule ' + (o.rule_version || '—') + ' · ' + (o.mode || '—')))
  );
  const kpis = h('div', { class: 'kpi-grid' },
    kpiCard('业务目标', (entryOk ? 1 : 0) + (staticOk ? 1 : 0) + '/2', '正常', '入口 /health ' + (entryOk ? '正常' : '异常') + ' · 静态页 ' + (staticOk ? '正常' : '异常'), (entryOk && staticOk) ? 'good' : 'bad'),
    kpiCard('配置一致性', (o.config_state === 'baseline' ? '基线一致' : o.config_state === 'applied' ? '已生效' : o.config_state === 'modified_unapplied' ? '已改未生效' : o.config_state === 'publish_failed' || o.config_state === 'check_failed' ? '发布失败' : '待确认'), '', '运行 ' + shortSha(o.running && o.running.sha256) + ' ← 磁盘 ' + shortSha(o.disk && o.disk.sha256), (o.config_state === 'baseline' || o.config_state === 'applied') ? 'good' : (o.config_state === 'modified_unapplied' || o.config_state === 'unknown') ? 'warn' : 'bad'),
    kpiCard('未关闭故障', String(openTotal), '条', '业务 ' + (inc.open_business || 0) + ' · 发布 ' + (inc.open_publish || 0) + ' · 近1h 新开 ' + (met.incidents_opened !== undefined ? met.incidents_opened : '—'), openTotal > 0 ? 'bad' : 'good'),
    kpiCard('采集链路', alive ? '存活' : '异常', '', '心跳 ' + fmtRel(hb.age_ms) + ' · ' + (hb.cycles ?? '—') + ' 周期 · 缺口 ' + ((col.gaps && col.gaps.count) || 0), alive ? 'good' : 'bad')
  );

  /* probes */
  const probes = o.probes || {};
  const probeDefs = [['entry', '固定入口 /health', '业务目标'], ['static', '静态页 /static/check.txt', '业务目标'], ['backend', '后端直连 19090 /health', '诊断证据'], ['candidate', '候选入口 18081 /health', '生效验证']];
  const probeNodes = probeDefs.map(([name, label, role]) => {
    const p = probes[name] || null; const info = probeTone(name, p);
    return h('div', { class: 'probe ' + info.tone, title: role + ' · ' + label },
      h('div', { class: 'probe-top' }, h('span', { class: 'probe-role' }, role), h('span', { class: 'probe-badge', 'aria-hidden': 'true' }, info.badge)),
      h('div', { class: 'probe-label' }, label),
      h('div', { class: 'probe-state' }, info.state, p && p.status_code !== null && p.status_code !== undefined ? h('span', { class: 'probe-code' }, 'HTTP ' + p.status_code) : null),
      h('div', { class: 'probe-foot' }, h('span', { class: 'lat' }, p && p.elapsed_ms !== null && p.elapsed_ms !== undefined ? Number(p.elapsed_ms).toFixed(2) + ' ms' : '—'), h('span', {}, p ? fmtShort(p.ts_us) : '—'))
    );
  });
  const probesCard = h('section', { class: 'card card-probes' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Probes'), h('div', { class: 'card-title' }, '业务与依赖探测'), h('div', { class: 'card-sub' }, '1s 采样 · 新连接 · HTTP 200 + 精确正文')),
      h('div', { class: 'card-head-right' }, h('span', { class: 'pill ' + ((entryOk && staticOk) ? 'pill-green' : 'pill-red') }, '业务 ', (entryOk && staticOk) ? '正常' : '异常'))),
    h('div', { class: 'probe-grid' }, ...probeNodes),
    h('div', { class: 'probe-note' }, h('b', {}, '判读口径：'), '业务目标 = 固定入口 + 静态页；后端直连只作诊断证据；候选入口只用于验证迁移/生效，不作为业务约定入口（基线时拒绝连接是预期）。')
  );

  /* config */
  const disk = o.disk || {}; const running = o.running || {};
  const stateClass = (o.config_state === 'baseline' || o.config_state === 'applied') ? 'state-good' : (o.config_state === 'modified_unapplied' || o.config_state === 'unknown') ? 'state-warn' : 'state-bad';
  const stateIcon = stateClass === 'state-good' ? '✓' : '!';
  const lastReload = o.last_reload;
  const reloadText = lastReload ? ('最近重载 ' + fmtShort(lastReload.ts_us) + ' · ' + (lastReload.outcome || 'unknown')) : '尚无重载动作；运行版本按初始基线推断';
  const configCard = h('section', { class: 'card card-config' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Configuration'), h('div', { class: 'card-title' }, '版本与生效状态'), h('div', { class: 'card-sub' }, '快照为事实 · 不以 nginx -t 代替生效')),
      h('div', { class: 'card-head-right' }, h('span', { class: 'pill ' + (stateClass === 'state-good' ? 'pill-green' : stateClass === 'state-warn' ? 'pill-amber' : 'pill-red') }, o.config_state_label || o.config_state))),
    h('div', { class: 'ver-pair' },
      verCard('磁盘最新', disk.snapshot_id, disk.sha256, disk.state + ' · ' + oct(disk.mode) + ' · ' + (disk.ts_local || fmtShort(disk.ts_us))),
      h('div', { class: 'ver-arrow', 'aria-hidden': 'true' }, '→'),
      verCard('运行版本', running.snapshot_id || '未确认', running.sha256, '来源 ' + (running.source || 'unknown') + ' · ' + (o.rule_version || ''))
    ),
    h('div', { class: 'state-banner ' + stateClass }, h('span', { class: 'sb-icon', 'aria-hidden': 'true' }, stateIcon), h('span', {}, o.config_state_label || o.config_state)),
    h('div', { class: 'config-note' }, h('b', {}, '生效判据：'), '磁盘快照 → 重载动作 → 新 worker 代际 → 入口 / 静态页结果。仅 nginx -t 通过不等于生效；S02（只改未重载）应为 modified_unapplied，而不是发布成功。'),
    h('div', { class: 'config-foot' }, h('span', { class: 'cfg-relaod-line' }, '最近发布：', h('b', {}, reloadText)), h('button', { class: 'link-btn', type: 'button', onclick: () => setView('snapshots') }, '查看差异 →'))
  );

  /* collector */
  const srcDefs = [['audit', 'audit'], ['nginx_error', 'nginx.log'], ['journal', 'journal'], ['bpf', 'eBPF'], ['inotify', 'inotify']];
  const srcPills = srcDefs.map(([key, label]) => {
    const src = (col.sources || {})[key] || {}; const configured = src.configured !== false; const on = key === 'inotify' ? !!src.active : !!src.healthy;
    const cls = !configured ? 'idle' : on ? 'on' : 'off';
    const title = key + ': ' + (!configured ? '未启用' : on ? '健康' : '未就绪') + (src.last_poll_age_ms !== undefined && src.last_poll_age_ms !== null ? ' · 最近轮询 ' + fmtRel(src.last_poll_age_ms) : '');
    return h('span', { class: 'source-pill ' + cls, title: title }, h('span', { class: 'sdot', 'aria-hidden': 'true' }), label);
  });
  const collectorCard = h('section', { class: 'card card-collector' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Telemetry'), h('div', { class: 'card-title' }, '采集链路'), h('div', { class: 'card-sub' }, '五源健康 · 心跳与缺口'))),
    h('div', { class: 'collector-state' }, h('span', { class: 'big' + (alive ? '' : ' bad') }, alive ? '实时采集中' : '心跳过期'), h('span', { class: 'collector-meta' }, '2s 刷新窗口 · 1s 探针周期')),
    h('div', { class: 'source-grid' }, ...srcPills),
    h('div', { class: 'collector-meta' }, '心跳 ' + fmtRel(hb.age_ms) + ' · PID ' + (hb.pid ?? '—') + ' · ' + (hb.cycles ?? '—') + ' 周期' + (col.heartbeat && col.heartbeat.stale_after_ms ? ' · 过期阈值 ' + fmtRel(col.heartbeat.stale_after_ms) : '')),
    h('div', { class: 'collector-facts' }, h('span', {}, '事件 ', h('b', {}, counts.events ?? '—')), h('span', {}, '快照 ', h('b', {}, counts.snapshots ?? '—')), h('span', {}, '故障 ', h('b', {}, counts.incidents ?? '—')), h('span', {}, '采集缺口 ', h('b', {}, (col.gaps && col.gaps.count) || 0)))
  );

  /* pulse */
  const pulseCard = h('section', { class: 'card card-pulse' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Activity'), h('div', { class: 'card-title' }, '系统活动 · 近 60 分钟'), h('div', { class: 'card-sub' }, '每分钟事件趋势 · nginx 错误 · 新开故障（真实指标分桶）'))),
    buildPulse(met)
  );

  /* incidents */
  const openIncs = (inc.open || []);
  const incChildren = [];
  if (openIncs.length) { for (const i of openIncs.slice(0, 4)) incChildren.push(miniIncident(i)); }
  else incChildren.push(h('div', { class: 'zero-state' }, h('span', { class: 'ok-ring', 'aria-hidden': 'true' }, '✓'), h('span', {}, '当前没有未关闭故障。业务探针连续健康，发布链路无失败。')));
  if (resolvedInc.length) {
    incChildren.push(h('div', { class: 'mini-section-label' }, '最近已解决 / 已关闭（' + (counts.incidents || resolvedInc.length) + ' 条历史）'));
    for (const i of resolvedInc.slice(0, 2)) incChildren.push(miniIncident(i));
  }
  const incidentsCard = h('section', { class: 'card card-incidents' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Incidents'), h('div', { class: 'card-title' }, openIncs.length ? '需要关注' : '故障态势'), h('div', { class: 'card-sub' }, '业务故障与发布失败分域 · 分数为规则权重')),
      h('button', { class: 'link-btn', type: 'button', onclick: () => setView('incidents') }, '全部故障 →')),
    h('div', { class: 'mini-list' }, ...incChildren)
  );

  /* recent events */
  const recent = (state.recentEvents || []).slice().reverse();
  const recentChildren = recent.length ? recent.map(ev => h('button', { class: 'recent-item', type: 'button', title: '打开事件时间线', onclick: () => setView('timeline') },
    h('span', { class: 'recent-time' }, fmtShort(ev.ts_us)),
    evSrcEl(ev.source),
    h('span', { class: 'recent-sum' }, (ev.summary || ev.kind || '').replace(/\s+/g, ' ').slice(0, 160))
  )) : [h('div', { class: 'empty' }, '暂无事件。')];
  const recentCard = h('section', { class: 'card card-recent' },
    h('div', { class: 'card-head' }, h('div', {}, h('div', { class: 'eyebrow' }, 'Activity feed'), h('div', { class: 'card-title' }, '最近动态'), h('div', { class: 'card-sub' }, '最近 7 条事件 · 点击进入完整时间线')),
      h('button', { class: 'link-btn', type: 'button', onclick: () => setView('timeline') }, '打开时间线 →')),
    h('div', { class: 'recent-list' }, ...recentChildren)
  );
  const dash = h('div', { class: 'dash-grid' }, probesCard, configCard, collectorCard, pulseCard, incidentsCard, recentCard);
  clear(root); root.append(hero, kpis, dash);
}
async function refreshOverview(light) {
  try {
    if (light) { const ov = await api('/api/overview'); state.overview = ov; renderTop(ov); return; }
    const [ov, met, inc, ev] = await Promise.all([
      api('/api/overview'), api('/api/metrics?range=3600&step=60'), api('/api/incidents?limit=3'), api('/api/events?limit=7&tail=1')
    ]);
    state.overview = ov; state.metrics = met; state.recentIncidents = inc.items || []; state.recentEvents = ev.items || [];
    renderTop(ov); renderOverview();
  } catch (e) {
    console.error(e);
    const cp = $('#collectorPill'); if (cp) { cp.className = 'pill pill-red'; cp.textContent = 'API 不可达'; }
    if (!light && !state.overview) { const root = $('#overview'); if (root) { clear(root); root.append(h('div', { class: 'empty' }, '读取概览失败：' + e.message)); } }
  }
}

/* ---------------- timeline ---------------- */
function fillEventFilters() {
  const sel = $('#eventKind'); if (sel && sel.options.length <= 1) { for (const [v, label] of KIND_OPTIONS) sel.append(h('option', { value: v }, label)); }
  renderSourceChips();
}
function renderSourceChips() {
  const root = $('#eventSources'); if (!root) return; clear(root);
  for (const [value, label] of SOURCE_FILTERS) {
    root.append(h('button', { class: 'chip' + (state.eventSource === value ? ' active' : ''), type: 'button', 'aria-pressed': state.eventSource === value ? 'true' : 'false', onclick: () => { state.eventSource = value; renderSourceChips(); loadEvents(); } }, label));
  }
}
async function loadEvents(opts) {
  const silent = !!(opts && opts.silent);
  try {
    const q = new URLSearchParams(); q.set('limit', String(state.eventLimit)); q.set('tail', '1');
    if (state.eventSource) q.set('source', state.eventSource);
    if (state.eventKind) q.set('kind', state.eventKind);
    const qtext = (state.eventSearch || '').trim();
    if (qtext) q.set('q', qtext);
    const req = ++eventsReqSeq;
    const d = await api('/api/events?' + q.toString());
    if (req !== eventsReqSeq) return;  // a newer request (e.g. q search) superseded this one
    const items = d.items || [];
    const sig = q.toString() + '|' + items.map(e => e.event_id).join('|');
    const changed = sig !== state.eventsSig;
    if (!changed) { if (!state.expanded.size && !state.eventSearch) updateTimelineStats(); return; }
    // Never let an in-flight silent refresh overwrite the "expanded/search paused" UI state.
    if (silent && (state.expanded.size || state.eventSearch)) return;
    if (silent && !qtext && state.events.length && state.eventOrder === 'newest') {
      const known = new Set(state.events.map(e => e.event_id));
      const fresh = items.filter(e => !known.has(e.event_id));
      state.events = items; state.eventsSig = sig;
      if (fresh.length) {
        const list = $('#timelineList'); if (!list) return;
        if (list.querySelector('.empty')) clear(list);
        for (const ev of fresh) list.prepend(eventRow(ev, state.expanded, {}));
        while (list.children.length > state.eventLimit) list.removeChild(list.lastElementChild);
      }
      updateTimelineStats();
      return;
    }
    state.events = items; state.eventsSig = sig;
    renderEvents();
  } catch (e) { console.error(e); $('#timelineMeta').textContent = '事件加载失败：' + e.message; }
}
function updateTimelineStats() {
  const latest = state.events.length ? state.events[state.events.length - 1].ts_us : null;
  const meta = '返回 ' + state.events.length + ' 条（最新在前） · 最新事件 ' + fmtFull(latest) + ' · 每 2 秒自动拉取最新';
  const m = $('#timelineMeta'); if (m) m.textContent = meta;
  const hs = $('#timelineHeadStats'); if (hs) { clear(hs); hs.append(statChip(state.events.length, '条已加载'), statChip(state.eventOrder === 'oldest' ? 'ASC' : 'NEWEST', ''), statChip(state.eventLimit + ' 上限', '')); }
}
function renderEvents() {
  const list = $('#timelineList'); if (!list) return;
  const needle = (state.eventSearch || '').trim();
  const evs = state.events.slice().sort((a, b) => (a.ts_us - b.ts_us) || String(a.event_id).localeCompare(String(b.event_id)));
  if (state.eventOrder !== 'oldest') evs.reverse();
  renderEventList(list, evs, state.expanded, state.eventOrder !== 'oldest');
  const latest = state.events.length ? state.events[state.events.length - 1].ts_us : null;
  const meta = needle
    ? ('全库搜索 “' + needle + '” · 匹配 ' + state.events.length + ' 条（' + (state.eventOrder === 'oldest' ? '时间升序' : '最新匹配在前') + '，上限 ' + state.eventLimit + ' 条） · 服务端 q')
    : ('返回 ' + state.events.length + ' 条（' + (state.eventOrder === 'oldest' ? '时间升序' : '最新在前') + '） · 最新事件 ' + fmtFull(latest) + (state.expanded.size ? ' · 展开中，列表自动刷新暂缓' : ' · 每 2 秒自动拉取最新'));
  $('#timelineMeta').textContent = meta;
  const hs = $('#timelineHeadStats'); if (hs) { clear(hs); hs.append(statChip(state.events.length, '条已加载'), statChip(state.eventOrder === 'oldest' ? 'ASC' : 'NEWEST', ''), statChip(state.eventLimit + ' 上限', '')); }
}
function eventRow(ev, expandedSet, opts) {
  const key = ev.event_id; const isOpen = !!(expandedSet && expandedSet.has(key)); const active = !!(opts && opts.activeId && opts.activeId === key);
  const row = h('div', { class: 'event-row' + (isOpen ? ' expanded' : '') + (active ? ' replay-active' : '') });
  const main = h('button', { class: 'event-main', type: 'button', 'aria-expanded': (opts && opts.replay) ? undefined : (isOpen ? 'true' : 'false') },
    h('span', { class: 'ev-time' }, fmtShort(ev.ts_us)),
    evSrcEl(ev.source),
    h('span', { class: 'ev-body' },
      h('span', { class: 'ev-sum' }, ev.summary || ev.kind || '(无摘要)'),
      h('span', { class: 'ev-sub' }, h('span', {}, ev.kind || '—'), h('span', {}, '·'), h('span', { title: ev.event_id }, String(ev.event_id || '').slice(0, 18)))
    ),
    h('span', { class: 'ev-chevron', 'aria-hidden': 'true' }, (opts && opts.replay) ? '' : (isOpen ? '−' : '+'))
  );
  main.addEventListener('click', () => {
    if (opts && opts.onSelect) { opts.onSelect(opts.index !== undefined ? opts.index : 0, ev); return; }
    if (expandedSet.has(key)) expandedSet.delete(key); else expandedSet.add(key);
    renderEvents();
  });
  row.append(main);
  if (!opts || !opts.replay) row.append(h('pre', { class: 'ev-payload' }, pretty(ev.payload)));
  return row;
}
function renderEventList(container, events, expandedSet, newestFirst, opts) {
  if (!container) return; clear(container);
  if (!events.length) { container.append(h('div', { class: 'empty' }, '没有符合条件的事件。')); return; }
  const o = opts || {};
  events.forEach((ev, idx) => container.append(eventRow(ev, expandedSet, Object.assign({}, o, { index: idx }))));
}

/* ---------------- snapshots ---------------- */
async function loadSnapshots() {
  try {
    const q = new URLSearchParams(); q.set('limit', '200'); if (state.snapRole) q.set('role', state.snapRole);
    const d = await api('/api/snapshots?' + q.toString());
    state.snapshots = d.items || [];
    const ids = state.snapshots.map(s => s.snapshot_id);
    if (!state.activeSnap || !ids.includes(state.activeSnap)) state.activeSnap = state.snapshots.length ? state.snapshots[0].snapshot_id : null;
    renderSnapshotList();
    const hs = $('#snapHeadStats'); if (hs) { clear(hs); const nC = state.snapshots.filter(s => s.role === 'config').length; const nS = state.snapshots.filter(s => s.role === 'static').length; hs.append(statChip(nC, 'config'), statChip(nS, 'static'), statChip(state.snapshots.length, '个版本已加载')); }
    if (state.activeSnap) await loadSnapshotDetail(state.activeSnap); else { clear($('#snapDetail')); $('#snapDetail').append(h('div', { class: 'empty' }, '暂无配置快照。')); }
    syncHash(false);
  } catch (e) { console.error(e); $('#snapList').innerHTML = '<div class="empty">快照加载失败</div>'; }
}
function renderSnapshotList() {
  const root = $('#snapList'); if (!root) return; clear(root);
  if (!state.snapshots.length) { root.append(h('div', { class: 'empty' }, '当前过滤条件下没有快照。')); return; }
  for (const s of state.snapshots) {
    const active = s.snapshot_id === state.activeSnap;
    const btn = h('button', { class: 'snap-item' + (active ? ' active' : ''), type: 'button', 'aria-pressed': active ? 'true' : 'false', onclick: () => { state.activeSnap = s.snapshot_id; renderSnapshotList(); loadSnapshotDetail(s.snapshot_id); syncHash(true); } },
      h('div', { class: 'snap-top' }, h('span', { class: 'snap-id' }, s.snapshot_id), h('span', { class: 'snap-ts' }, s.ts_local || fmtShort(s.ts_us))),
      h('div', { class: 'snap-meta' }, h('span', { class: 'snap-role ' + (s.role === 'static' ? 'static' : '') }, s.role), (s.state || '—') + ' · sha ' + shortSha(s.sha256) + (s.mode !== null && s.mode !== undefined ? ' · ' + oct(s.mode) : '') + (s.previous_id ? ' · ← ' + s.previous_id : ' · 基线'))
    );
    root.append(btn);
  }
}
async function loadSnapshotDetail(id) {
  const root = $('#snapDetail'); if (!root) return; clear(root); root.append(h('div', { class: 'empty' }, '正在加载快照差异…'));
  try { const d = await api('/api/snapshots/' + encodeURIComponent(id) + '/diff'); state.snapDetail = d; renderSnapshotDetail(d); }
  catch (e) { clear(root); root.append(h('div', { class: 'empty' }, '快照差异加载失败：' + e.message)); }
}
function operatorNode(d) {
  const op = d.operator;
  if (!op) return h('div', { class: 'actor-box none' }, '未找到与该快照匹配的 Audit 文件写记录 → 操作身份：未知（不猜测为 root，也不把缺失当无操作）。');
  const who = (op.auid === null || op.auid === undefined ? 'auid 未知' : 'auid=' + op.auid + (op.auid_name ? ' (' + op.auid_name + ')' : '')) + ' → euid=' + op.euid + (op.euid_name ? ' (' + op.euid_name + ')' : '');
  return h('div', { class: 'actor-box' },
    h('div', { class: 'who' }, 'Audit 操作身份：' + who + (d.ambiguous ? ' · 存在多个候选操作者' : '')),
    h('div', { class: 'sub' }, '进程 ' + (op.exe || '—') + ' comm=' + (op.comm || '—') + ' pid=' + (op.pid ?? '—') + ' · syscall ' + (op.syscall || '—') + ' · serial ' + (op.audit_serial ?? '—') + ' · ' + fmtFull(op.ts_us)),
    h('div', { class: 'sub' }, 'Audit 路径: ' + ((op.paths || []).join('  ;  ') || '—'))
  );
}
function semChip(label, changed, detail) { return h('span', { class: 'semchip ' + (changed ? 'changed' : 'same'), title: detail || '' }, label + (detail ? ' ' + detail : '')); }
function semanticChips(diff) {
  const p = diff.semantics_previous || {}; const c = diff.semantics_current || {}; const sd = diff.semantic_diff || {};
  const chips = [];
  if (sd.listen_changed) chips.push(semChip('listen', true, JSON.stringify(sd.listen_before || []) + ' → ' + JSON.stringify(sd.listen_after || [])));
  else chips.push(semChip('listen', false, JSON.stringify(c.listen_ports || [])));
  if (sd.upstream_changed) chips.push(semChip('upstream', true, JSON.stringify(sd.upstream_before || []) + ' → ' + JSON.stringify(sd.upstream_after || [])));
  else chips.push(semChip('upstream', false, JSON.stringify(c.upstreams || [])));
  chips.push(semChip('content', !!diff.content_changed, diff.content_changed ? '内容变化' : '内容未变'));
  for (const m of (diff.metadata_changes || [])) chips.push(semChip(m, true, '元数据变化'));
  return chips;
}
function renderSnapshotDetail(d) {
  const root = $('#snapDetail'); if (!root) return; clear(root);
  const cur = d.snapshot || {}; const base = d.base || {};
  const head = h('div', { class: 'sd-head' },
    h('div', {}, h('h3', {}, cur.snapshot_id + '  ' + (base.snapshot_id ? '↔ ' + base.snapshot_id : '（基线）')), h('div', { class: 'meta-line' }, (cur.role || '—') + ' · ' + (cur.state || '—') + ' · 捕获 ' + fmtFull(cur.ts_us))),
    h('div', { class: 'card-head-right' }, h('span', { class: 'pill ' + (cur.state === 'present' ? 'pill-green' : cur.state === 'deleted' ? 'pill-amber' : 'pill-red') }, cur.state || '—'), h('span', { class: 'pill pill-dark' }, (d.diff && d.diff.content_changed) ? '内容有变化' : '仅元数据 / 无变化'))
  );
  root.append(head);
  root.append(operatorNode(d));
  const kv = h('dl', { class: 'kv' });
  const row = (k, v) => { kv.append(h('dt', {}, k), h('dd', {}, v)); };
  row('SHA-256', (cur.sha256 || '—') + '  ←  ' + (base.sha256 || '—'));
  row('mode / uid / gid', oct(cur.mode) + ' / ' + (cur.uid ?? '—') + ' / ' + (cur.gid ?? '—') + '  ←  ' + oct(base.mode) + ' / ' + (base.uid ?? '—') + ' / ' + (base.gid ?? '—'));
  row('大小 / mtime', (cur.size_bytes === null || cur.size_bytes === undefined ? '—' : cur.size_bytes + ' B') + '  ←  ' + (base.size_bytes === null || base.size_bytes === undefined ? '—' : base.size_bytes + ' B') + ' · mtime ' + (cur.mtime_us ? fmtFull(cur.mtime_us) : '—'));
  row('变更字段', (d.diff.metadata_changes || []).join(', ') || '无元数据变化；内容' + (d.diff.content_changed ? '有变化' : '未变化'));
  row('快照 ID', cur.snapshot_id + '  ←  ' + (base.snapshot_id || '基线（无上一版）'));
  root.append(kv);
  root.append(h('div', { class: 'semchips' }, ...semanticChips(d.diff)));
  root.append(h('div', { class: 'section-title' }, '统一差异（当前 ← 基准）'));
  const box = h('div', { class: 'diffbox' });
  const lines = d.diff.text_diff || [];
  if (!lines.length) box.append(h('div', { class: 'diff-empty' }, d.diff.content_changed ? '（无文本差异可显示；文件状态可能为删除/不可读，详见元数据）' : '内容没有变化（可能只是权限/属主等元数据变化）。'));
  for (const line of lines) {
    let cls = 'diff-line';
    if (line.startsWith('+++') || line.startsWith('---')) cls += ' file';
    else if (line.startsWith('@@')) cls += ' hunk';
    else if (line.startsWith('+')) cls += ' add';
    else if (line.startsWith('-')) cls += ' del';
    box.append(h('div', { class: cls }, line === '' ? ' ' : line));
  }
  root.append(box);
  if (d.diff.text_diff_truncated) root.append(h('div', { class: 'cfg-sub' }, '（diff 过长，已截断至 400 行；原始快照内容在对象库中）'));
  root.append(h('div', { class: 'cfg-sub' }, '语义抽取仅针对受控单文件直接的 listen / proxy_pass；未展开 include 或变量，遇到不支持结构只展示原始 diff。inotify 仅负责触发，版本以稳定快照为事实。'));
}

/* ---------------- incidents ---------------- */
function incSignature() { return state.incidents.map(i => [i.incident_id, i.status, i.revision, (i.summary && i.summary.top_candidate) || '', (i.summary && i.summary.top_score) || 0, (i.summary && i.summary.resolved_by) || '', i.title || i.kind || ''].join('|')).join(';'); }
function updateIncHeadStats() {
  const hs = $('#incHeadStats'); if (!hs) return; clear(hs);
  const openN = state.incidents.filter(i => i.status === 'open').length; const resN = state.incidents.length - openN;
  hs.append(statChip(openN, '未关闭'), statChip(resN, '已解决/已关闭'), statChip(state.incidents.length, '条已加载'));
}
async function loadIncidents(forceDetail) {
  try {
    const q = new URLSearchParams(); q.set('limit', '100'); if ($('#incStatus').value) q.set('status', $('#incStatus').value); if ($('#incDomain').value) q.set('domain', $('#incDomain').value);
    const data = await api('/api/incidents?' + q.toString());
    state.incidents = data.items || []; state.incListSig = incSignature();
    updateIncHeadStats();
    const ids = state.incidents.map(i => i.incident_id);
    if (state.pendingIncident && ids.includes(state.pendingIncident)) { state.activeInc = state.pendingIncident; state.activeIncRev = null; state.incDetail = null; state.pendingIncident = null; } else if (state.pendingIncident) { state.pendingIncident = null; }
    if (!state.activeInc || !ids.includes(state.activeInc)) { state.activeInc = state.incidents.length ? state.incidents[0].incident_id : null; state.activeIncRev = null; state.incDetail = null; }
    renderIncidentList();
    if (state.activeInc) { if (forceDetail || !state.incDetail || state.incDetail.incident_id !== state.activeInc) await loadIncidentDetail(state.activeInc, false); else renderIncidentDetail(state.incDetail); }
    else { clear($('#incDetail')); $('#incDetail').append(h('div', { class: 'empty' }, '当前过滤条件下没有故障。S02“只改未重载”只产生 modified_unapplied，不产生故障；连续失败达到阈值才会打开故障。')); }
    syncHash(false);
  } catch (e) { console.error(e); $('#incList').innerHTML = '<div class="empty">故障加载失败</div>'; }
}
async function refreshIncidentListOnly() {
  try {
    const q = new URLSearchParams(); q.set('limit', '100'); if ($('#incStatus').value) q.set('status', $('#incStatus').value); if ($('#incDomain').value) q.set('domain', $('#incDomain').value);
    const data = await api('/api/incidents?' + q.toString());
    const prevFirst = state.incidents.length ? state.incidents[0].incident_id : null;
    const prevSig = state.incListSig;
    state.incidents = data.items || [];
    const sig = incSignature(); updateIncHeadStats();
    const ids = state.incidents.map(i => i.incident_id);
    if (sig === prevSig && state.activeInc && ids.includes(state.activeInc)) return;
    state.incListSig = sig;
    if (!state.activeInc || !ids.includes(state.activeInc)) { state.activeInc = state.incidents.length ? state.incidents[0].incident_id : null; state.activeIncRev = null; state.incDetail = null; renderIncidentList(); if (state.activeInc) await loadIncidentDetail(state.activeInc, false); else { clear($('#incDetail')); $('#incDetail').append(h('div', { class: 'empty' }, '当前过滤条件下没有故障。')); } return; }
    renderIncidentList();
    // if a newer incident appeared, refresh its detail when it is the active one; keep otherwise
    if (prevFirst && prevFirst !== (state.incidents[0] || {}).incident_id && state.activeInc === (state.incidents[0] || {}).incident_id) await loadIncidentDetail(state.activeInc, false);
  } catch (e) { console.error(e); }
}
function renderIncidentList() {
  const root = $('#incList'); if (!root) return; clear(root);
  if (!state.incidents.length) { root.append(h('div', { class: 'empty' }, '当前过滤条件下没有故障。')); return; }
  for (const i of state.incidents) {
    const s = i.summary || {}; const unconfirmed = s.resolved_by === 'boot_changed';
    const active = i.incident_id === state.activeInc;
    const statusLabel = i.status === 'open' ? '未关闭' : (unconfirmed ? '重启后未确认关闭' : '已恢复');
    const statusCls = i.status === 'open' ? 'open' : (unconfirmed ? 'unconfirmed' : 'resolved');
    const score = Number(s.top_score || 0);
    root.append(h('button', { class: 'inc-item' + (active ? ' active' : ''), type: 'button', 'aria-pressed': active ? 'true' : 'false', onclick: () => { state.activeInc = i.incident_id; state.activeIncRev = null; state.incDetail = null; renderIncidentList(); loadIncidentDetail(i.incident_id, false); syncHash(true); } },
      h('div', { class: 'inc-top-row' }, h('span', { class: 'inc-badge ' + domainClass(i.domain) }, domainLabel(i.domain)), h('span', { class: 'inc-badge ' + statusCls }, statusLabel), h('span', { class: 'inc-ts' }, i.opened_local || fmtShort(i.opened_us))),
      h('div', { class: 'inc-title' }, i.title || i.kind || i.incident_id),
      h('div', { class: 'inc-cand-line' }, h('span', {}, 'top ', h('b', {}, s.top_candidate || '无候选')), h('span', {}, '· ' + score + '/100'), h('span', { class: 'inc-score-mini', 'aria-hidden': 'true' }, h('i', { style: 'width:' + Math.max(0, Math.min(100, score)) + '%' })), kindChip({ classification: s.classification || 'insufficient' })),
      h('div', { class: 'inc-bottom' }, h('span', { class: 'inc-id' }, i.incident_id), h('span', { class: 'inc-ts' }, unconfirmed ? 'resolved_by=boot_changed' : (i.resolved_local ? '恢复 ' + fmtShort(i.resolved_us) : (i.status === 'open' ? '进行中' : ''))))
    ));
  }
}
function openIncident(id) { state.pendingIncident = id; state.activeInc = id; state.activeIncRev = null; if (state.view !== 'incidents') setView('incidents'); else { loadIncidents(true); syncHash(true); } }
async function loadIncidentDetail(id, keep, rev) {
  if (!keep) { const r = $('#incDetail'); if (r) { clear(r); r.append(h('div', { class: 'empty' }, '正在加载故障证据…')); } }
  try {
    const url = '/api/incidents/' + encodeURIComponent(id) + (rev ? '?revision=' + encodeURIComponent(String(rev)) : '');
    const d = await api(url);
    state.incDetail = d; state.activeInc = id; state.activeIncRev = rev || null;
    renderIncidentDetail(d);
  } catch (e) { console.error(e); const r = $('#incDetail'); if (r) { clear(r); r.append(h('div', { class: 'empty' }, '故障详情加载失败：' + e.message)); } }
}
function downloadJson(obj, filename) {
  try {
    const blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' });
    const a = h('a', { href: URL.createObjectURL(blob), download: filename });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(a.href); } catch (e) { /* noop */ } }, 1500);
    toast('已生成证据 JSON：' + filename);
  } catch (e) { toast('下载失败：' + e.message); }
}
function renderCandidate(c) {
  const card = h('div', { class: 'cand ' + c.classification + (c.rank === 1 ? ' top' : '') });
  const ring = h('div', { class: 'score-ring', style: '--score:' + Number(c.score || 0), role: 'img', 'aria-label': '证据得分 ' + c.score + ' / 100' }, h('div', { class: 'score-ring-inner' }, h('b', {}, String(c.score || 0)), h('small', {}, '/100')));
  const head = h('div', { class: 'cand-head' },
    h('div', { class: 'cand-title' },
      h('div', { class: 'cand-rank-name' }, h('span', { class: 'cand-rank' }, '#' + c.rank), h('span', { class: 'cand-name' }, c.candidate), kindChip(c), c.runtime_evidence ? pill('有运行证据', 'pill-blue') : pill('无运行证据', 'pill-grey')),
      h('div', { class: 'cand-summary' }, c.summary || '')
    ), ring
  );
  card.append(head);
  const reasons = c.reasons || [];
  if (reasons.length) {
    const list = h('div', { class: 'reason-list' });
    for (const r of reasons) {
      list.append(h('div', { class: 'reason-row' },
        h('span', { class: 'reason-pts' }, '+' + (r.points !== undefined ? r.points : r.weight)),
        h('span', { class: 'reason-rule', title: r.rule_id }, r.rule_id),
        h('span', { class: 'reason-text' }, r.reason),
        h('span', { class: 'reason-event', title: r.event_id }, (r.event_kind || r.event && r.event.kind || '?') + ' · ' + fmtShort(r.ts_us || r.event_ts_us) + ' · ' + String(r.event_id || '').slice(0, 18))
      ));
    }
    card.append(list);
  }
  for (const ce of (c.counter_evidence || [])) card.append(h('div', { class: 'counter' }, h('b', {}, '反证 / 限定 · ' + (ce.rule_id || '—')), ce.reason || ''));
  for (const me of (c.missing_evidence || [])) card.append(h('div', { class: 'missing' }, h('b', {}, '缺失证据'), me));
  return card;
}
function renderIncidentDetail(inc) {
  const root = $('#incDetail'); if (!root) return; clear(root);
  const s = inc.summary || {};
  const revList = (inc.revisions || []).slice().sort((x, y) => Number(x) - Number(y));
  const latestRev = revList.length ? revList[revList.length - 1] : inc.revision;
  const shownRev = inc.revision;
  const head = h('div', { class: 'inc-head' },
    h('div', {},
      h('div', { class: 'inc-head-badges' },
        h('span', { class: 'inc-badge ' + domainClass(inc.domain) }, domainLabel(inc.domain)),
        h('span', { class: 'inc-badge ' + (inc.status === 'open' ? 'open' : 'resolved') }, inc.status === 'open' ? '未关闭' : '已解决 / 已关闭'),
        s.resolved_by === 'boot_changed' ? h('span', { class: 'inc-badge unconfirmed' }, '重启后未确认关闭') : null,
        h('span', { class: 'inc-badge ' + (inc.domain === 'business' ? 'business' : 'publish') }, inc.target ? 'target=' + inc.target : '')
      ),
      h('h3', {}, inc.title || inc.kind),
      h('div', { class: 'inc-meta' }, inc.incident_id + ' · service=' + (inc.service || '—') + ' · kind=' + (inc.kind || '—') + ' · rule ' + (inc.rule_version || '—'))
    ),
    h('div', { class: 'inc-actions' },
      h('button', { class: 'btn small', type: 'button', onclick: () => openReplay(inc.incident_id) }, '在只读回放中打开 →'),
      h('button', { class: 'btn small', type: 'button', onclick: () => downloadJson(inc, inc.incident_id + '.json') }, '下载 JSON')
    )
  );
  root.append(head);
  const timebar = h('div', { class: 'inc-timebar' });
  const tp = (label, val, cls) => h('div', { class: 'timepoint ' + (cls || '') }, h('div', { class: 'tp-label' }, label), h('div', { class: 'tp-value' }, val));
  timebar.append(tp('首次失败 / opened', fmtFull(inc.opened_us)), tp('判定 / detected', fmtFull(inc.detected_us)), tp(inc.status === 'open' ? '恢复 / resolved' : (s.resolved_by === 'boot_changed' ? '关闭 / boot_changed' : '恢复 / resolved'), inc.resolved_us ? fmtFull(inc.resolved_us) : '尚未恢复'));
  timebar.append(h('div', { class: 'tp-delay' }, h('span', {}, '检测延迟 ', h('b', {}, s.detection_delay_ms !== undefined ? fmtRel(s.detection_delay_ms) : '—')), h('span', {}, '·'), h('span', {}, '候选 ', h('b', {}, s.candidate_count ?? (inc.candidates || []).length)), h('span', {}, '·'), h('span', {}, '首位 ', h('b', {}, s.top_candidate || '无候选'), ' ' + (s.top_score ?? 0) + '/100'), h('span', {}, '·'), h('span', {}, '修订 r' + shownRev + (inc.revisions && inc.revisions.length > 1 ? ' / 最新 r' + latestRev : ''))));
  root.append(timebar);
  if (s.resolved_by === 'boot_changed' || s.resolution_confirmed === false) {
    root.append(h('div', { class: 'notice warn' }, h('b', {}, '重启后未确认关闭：'), '该故障因系统重启 / boot_id 变化被标记为 ', h('b', {}, 'resolved_by=boot_changed'), '、', h('b', {}, 'resolution_confirmed=false'), '。旧 boot 的连续成功恢复未被观察到；证据与候选保留供复盘，不代表已确认恢复。' + (s.resolved_reason ? ' 原因：' + s.resolved_reason : '')));
  }
  if ((inc.missing_sources || []).length) root.append(h('div', { class: 'notice warn' }, h('b', {}, '缺失来源：'), inc.missing_sources.join(', ') + '（显示为未知；不把缺失证据当反证）'));
  if ((inc.revisions || []).length > 1) {
    const rp = h('div', { class: 'rev-picker' }, h('span', {}, '证据修订历史：'));
    for (const r of inc.revisions) {
      const isActive = Number(r) === Number(shownRev);
      rp.append(h('button', { class: 'rev-btn' + (isActive ? ' active' : ''), type: 'button', title: '查看 revision ' + r, onclick: () => loadIncidentDetail(inc.incident_id, false, Number(r) === Number(latestRev) ? null : r) }, 'r' + r + (Number(r) === Number(latestRev) ? ' · 最新' : '')));
    }
    root.append(rp);
    root.append(h('div', { class: 'cfg-sub' }, '修订由迟到或更完整的证据触发；旧 revision 保留不被覆盖。当前显示 r' + shownRev + '。'));
  }
  const cands = inc.candidates || [];
  if (cands.length > 1) {
    const compat = h('div', { class: 'inc-compat' }, h('div', { class: 'compat-head' }, '候选对比（按证据分排序）'));
    for (const c of cands) compat.append(h('span', { class: 'pill ' + (c.classification === 'strong' ? 'pill-green' : c.classification === 'moderate' ? 'pill-amber' : 'pill-grey') }, '#' + c.rank + ' ' + c.candidate + ' · ' + c.score + '/100'));
    root.append(compat);
  }
  if (!cands.length) root.append(h('div', { class: 'empty' }, '证据不足：未生成达到展示门槛的候选。请查看时间线原始事件。'));
  else for (const c of cands) root.append(renderCandidate(c));
  const acts = (inc.recovery_actions || []).filter(a => a.ts_us >= inc.opened_us - 2_000_000 && a.ts_us <= (inc.resolved_us || Date.now() * 1000) + 20_000_000 && ['reload', 'restore', 'check'].includes(a.kind));
  if (acts.length) {
    root.append(h('div', { class: 'section-title' }, '恢复 / 发布动作（按时间）'));
    const tl = h('div', { class: 'action-timeline' });
    for (const a of acts) tl.append(h('div', { class: 'action-item' }, fmtShort(a.ts_us) + ' · ' + h('b', {}, a.kind) + ' rc=' + a.rc + ' ok=' + Boolean(a.ok) + ' · ' + ((a.command || []).join(' ')).slice(0, 160) + ' · ' + a.action_id));
    root.append(tl);
  }
}

/* ---------------- replay ---------------- */
async function fetchEventsRange(from, to, cap) {
  const out = []; let cursor = null; const max = cap || 1600;
  for (let page = 0; page < 12 && out.length < max; page++) {
    const q = new URLSearchParams(); q.set('from', String(from)); q.set('to', String(to)); q.set('limit', '200'); if (cursor) q.set('cursor', cursor);
    const d = await api('/api/events?' + q.toString());
    const items = d.items || []; out.push(...items);
    if (!d.next_cursor || !items.length) break;
    cursor = d.next_cursor;
  }
  return out;
}
async function loadReplayOptions() {
  try {
    const data = await api('/api/incidents?limit=200'); const incs = data.items || []; const sel = $('#replaySelect');
    clear(sel);
    if (!incs.length) { sel.append(h('option', { value: '' }, '（暂无历史故障）')); state.replayId = null; $('#replayBanner').textContent = '历史实测回放（只读）— 暂无历史故障可回放'; clear($('#replayBody')).append(h('div', { class: 'empty' }, '没有可回放的故障记录。')); return; }
    for (const i of incs) sel.append(h('option', { value: i.incident_id }, '[' + domainLabel(i.domain) + '] ' + (i.opened_local || fmtShort(i.opened_us)) + ' · ' + (i.title || i.kind) + ' · ' + (i.status === 'open' ? '未关闭' : '已解决')));
    const ids = incs.map(i => i.incident_id); if (!state.replayId || !ids.includes(state.replayId)) state.replayId = ids[0]; sel.value = state.replayId;
    await loadReplay(); syncHash(false);
  } catch (e) { console.error(e); $('#replayBanner').textContent = '回放选项加载失败：' + e.message; }
}
function stopReplayPlayback() {
  if (state.replayTimer) { clearInterval(state.replayTimer); state.replayTimer = null; }
  state.replayPlaying = false;
  updateReplayControls();
}
async function loadReplay() {
  stopReplayPlayback();
  const id = state.replayId || $('#replaySelect').value;
  const banner = $('#replayBanner'); const body = $('#replayBody'); const focus = $('#replayFocus'); const controls = $('#replayControls');
  if (!id) { banner.textContent = '历史实测回放（只读）— 暂无历史故障可回放'; clear(controls); clear(focus); clear(body).append(h('div', { class: 'empty' }, '没有可回放的故障记录。')); return; }
  try {
    const inc = await api('/api/incidents/' + encodeURIComponent(id)); state.replayDetail = inc;
    const range = state.replayRange;
    let from = (inc.opened_us || 0) - 120_000_000; let to = inc.detected_us || inc.opened_us;
    if (range === 'resolved') to = inc.resolved_us || inc.detected_us || inc.opened_us;
    if (range === 'wide') to = Math.max(Date.now() * 1000, inc.resolved_us || 0, inc.detected_us || 0);
    const evs = await fetchEventsRange(from, to, 1600);
    state.replayEvents = evs; state.replayIndex = 0; state.replayPlaying = false;
    clear(banner);
    banner.append(h('span', { class: 'rb-tag' }, '历史实测回放 · 只读'), h('b', {}, inc.incident_id), ' · ' + (inc.title || inc.kind), h('span', { class: 'rb-meta' }, '窗口 ' + fmtShort(from) + ' → ' + fmtShort(to) + ' · ' + evs.length + ' 条真实事件 · 规则 ' + inc.rule_version + ' · 不随采集器推进'));
    buildReplayControls();
    clear(body);
    const left = h('div', { class: 'evbox' }, h('h4', {}, '事件链 · 原始时间顺序（' + evs.length + ' 条）'), h('div', { class: 'event-list', id: 'replayEvents' }));
    const right = h('div', { class: 'evbox' }, h('h4', {}, '冻结于判定时刻的候选与证据'), h('div', { class: 'inc-meta', style: 'margin-bottom:7px' }, '首次失败 ' + fmtFull(inc.opened_us) + ' → 判定 ' + fmtFull(inc.detected_us) + (inc.resolved_us ? ' → 恢复/关闭 ' + fmtFull(inc.resolved_us) : '') + ' · 修订 r' + inc.revision));
    if (!inc.candidates || !inc.candidates.length) right.append(h('div', { class: 'empty' }, '冻结时刻无候选'));
    for (const c of (inc.candidates || [])) right.append(renderCandidate(c));
    if (inc.recovery_actions && inc.recovery_actions.length) {
      const acts = inc.recovery_actions.filter(a => ['reload', 'restore', 'check'].includes(a.kind));
      if (acts.length) { right.append(h('div', { class: 'section-title' }, '动作记录（与判定独立）')); const tl = h('div', { class: 'action-timeline' }); for (const a of acts) tl.append(h('div', { class: 'action-item' }, fmtShort(a.ts_us) + ' · ' + h('b', {}, a.kind) + ' rc=' + a.rc + ' ok=' + Boolean(a.ok) + ' · ' + a.action_id)); right.append(tl); }
    }
    body.append(left, right);
    renderReplayEventList();
    setReplayIndex(0, false);
  } catch (e) { console.error(e); banner.textContent = '回放加载失败：' + e.message; }
}
function buildReplayControls() {
  const c = $('#replayControls'); if (!c) return; clear(c);
  const btn = (label, title, handler, cls) => h('button', { class: 'btn ' + (cls || 'ghost') + ' small play-btn', type: 'button', title: title, 'aria-label': title, onclick: handler }, label);
  c.append(
    btn('⏮', '第一条事件', () => { stopPlaybackOnly(); setReplayIndex(0, true); }),
    btn('◀', '上一条事件', () => { stopPlaybackOnly(); setReplayIndex(state.replayIndex - 1, true); }),
    btn('▶ 播放', '自动逐步播放事件链', () => toggleReplayPlayback(), 'primary main'),
    btn('▶', '下一条事件', () => { stopPlaybackOnly(); setReplayIndex(state.replayIndex + 1, true); }),
    btn('⏭', '最后一条事件', () => { stopPlaybackOnly(); setReplayIndex(state.replayEvents.length - 1, true); }),
    h('input', { class: 'replay-slider', id: 'replaySlider', type: 'range', min: '0', max: String(Math.max(0, state.replayEvents.length - 1)), value: String(state.replayIndex), step: '1', 'aria-label': '回放事件进度' }),
    h('span', { class: 'replay-position', id: 'replayPosition' }, '事件 ' + (state.replayEvents.length ? (state.replayIndex + 1) : 0) + ' / ' + state.replayEvents.length)
  );
  const slider = $('#replaySlider'); if (slider) slider.addEventListener('input', (e) => { stopPlaybackOnly(); setReplayIndex(Number(e.target.value), true); });
}
function updateReplayControls() {
  const pos = $('#replayPosition'); if (pos) pos.textContent = '事件 ' + (state.replayEvents.length ? (state.replayIndex + 1) : 0) + ' / ' + state.replayEvents.length;
  const slider = $('#replaySlider'); if (slider && document.activeElement !== slider) slider.value = String(state.replayIndex);
  const play = $('#replayControls .main'); if (play) play.textContent = state.replayPlaying ? '❚❚ 暂停' : '▶ 播放';
}
function stopPlaybackOnly() { if (state.replayTimer) { clearInterval(state.replayTimer); state.replayTimer = null; } state.replayPlaying = false; updateReplayControls(); }
function toggleReplayPlayback() {
  if (!state.replayEvents.length) return;
  if (state.replayPlaying) { stopPlaybackOnly(); return; }
  if (state.replayIndex >= state.replayEvents.length - 1) setReplayIndex(0, true);
  state.replayPlaying = true;
  state.replayTimer = setInterval(() => {
    if (state.replayIndex >= state.replayEvents.length - 1) { stopPlaybackOnly(); return; }
    setReplayIndex(state.replayIndex + 1, true);
  }, 850);
  updateReplayControls();
}
function renderReplayEventList() {
  const el = $('#replayEvents'); if (!el) return;
  clear(el);
  if (!state.replayEvents.length) { el.append(h('div', { class: 'empty' }, '窗口内没有事件。')); return; }
  state.replayEvents.forEach((ev, idx) => el.append(eventRow(ev, new Set(), { replay: true, activeId: idx === state.replayIndex ? ev.event_id : null, index: idx, onSelect: (i) => { stopPlaybackOnly(); setReplayIndex(i, false); } })));
}
function renderReplayFocus(ev) {
  const f = $('#replayFocus'); if (!f) return; clear(f);
  if (!ev) { f.className = 'replay-focus empty-focus'; f.textContent = '选择一条事件查看摘要与原始 payload。'; return; }
  f.className = 'replay-focus';
  f.append(
    h('div', { class: 'rf-head' }, h('span', { class: 'ev-src src-' + srcClass(ev.source) }, srcLabel(ev.source)), h('span', { class: 'inc-meta' }, fmtFull(ev.ts_us) + ' · ' + (ev.kind || '') + ' · ' + ev.event_id), h('span', { class: 'rb-tag' }, '当前焦点')),
    h('div', { class: 'rf-summary' }, ev.summary || ev.kind || ''),
    h('pre', { class: 'rf-payload' }, pretty(ev.payload))
  );
}
function setReplayIndex(idx, scroll) {
  if (!state.replayEvents.length) { updateReplayControls(); return; }
  state.replayIndex = Math.max(0, Math.min(state.replayEvents.length - 1, idx));
  const ev = state.replayEvents[state.replayIndex];
  $$('#replayEvents .event-row').forEach((row, i) => { row.classList.toggle('replay-active', i === state.replayIndex); });
  renderReplayFocus(ev);
  updateReplayControls();
  if (scroll) { const row = $$('#replayEvents .event-row')[state.replayIndex]; if (row && row.scrollIntoView) row.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
}
function openReplay(id) {
  state.replayId = id;
  if (state.view !== 'replay') setView('replay'); else { loadReplayOptions(); syncHash(true); }
}

/* ---------------- command palette ---------------- */
function cmdCollectItems() {
  const items = [];
  for (const [key, v] of Object.entries(VIEWS)) {
    items.push({ kind: 'view', icon: '↗', title: v.label, sub: '页面 · ' + key, keywords: (v.label + ' ' + key + ' ' + v.sub).toLowerCase(), run: () => setView(key) });
  }
  for (const i of (state.incidents || [])) {
    const s = i.summary || {};
    items.push({ kind: 'incident', icon: '!', title: i.title || i.kind || i.incident_id, sub: '故障 · ' + i.incident_id + ' · ' + (s.top_candidate || '无候选') + ' ' + (s.top_score || 0) + '/100', keywords: ((i.title || '') + ' ' + i.incident_id + ' ' + i.kind + ' ' + (s.top_candidate || '') + ' ' + i.status).toLowerCase(), run: () => openIncident(i.incident_id) });
  }
  for (const sn of (state.snapshots || [])) {
    items.push({ kind: 'snapshot', icon: '▤', title: sn.snapshot_id + ' · ' + (sn.role || 'snapshot'), sub: '快照 · ' + (sn.state || '—') + ' · ' + fmtShort(sn.ts_us), keywords: ((sn.snapshot_id || '') + ' ' + (sn.role || '') + ' snapshot 快照 ' + (sn.state || '')).toLowerCase(), run: () => { state.snapRole = ''; const sr = $('#snapRole'); if (sr) sr.value = ''; state.activeSnap = sn.snapshot_id; if (state.view === 'snapshots') { loadSnapshots(); syncHash(true); } else setView('snapshots'); } });
  }
  return items;
}
async function openCommandPalette() {
  if (cmdData.open) return;
  cmdData.open = true; const el = $('#commandPalette'); if (!el) return; el.hidden = false; const inp = $('#cmdInput'); if (inp) { inp.value = ''; }
  const root = $('#cmdResults'); if (root) { clear(root); root.append(h('div', { class: 'cmd-empty' }, '正在加载可跳转对象…')); }
  try {
    const [incs, snaps] = await Promise.all([api('/api/incidents?limit=100'), api('/api/snapshots?limit=200')]);
    if (!state.incidents.length) state.incidents = incs.items || [];
    if (!state.snapshots.length) state.snapshots = snaps.items || [];
  } catch (e) { /* palette degrades to page navigation */ }
  cmdData.items = cmdCollectItems(); cmdData.index = 0;
  if (inp && cmdData.open) { inp.focus(); renderCmdResults(''); }
}
function closeCommandPalette() {
  cmdData.open = false; const el = $('#commandPalette'); if (el) el.hidden = true; cmdData.visible = []; cmdData.index = 0;
}
function cmdFiltered(q) {
  const needle = (q || '').trim().toLowerCase(); const all = cmdData.items;
  if (!needle) return all.slice(0, 14);
  const parts = needle.split(/\s+/);
  return all.filter(it => parts.every(part => it.keywords.includes(part))).slice(0, 14);
}
function setCmdActive(i) {
  const items = cmdData.visible || []; if (!items.length) return;
  cmdData.index = Math.max(0, Math.min(items.length - 1, i));
  $('#cmdResults .cmd-result').forEach((el, idx) => el.classList.toggle('active', idx === cmdData.index));
  const active = $('#cmdResults .cmd-result')[cmdData.index];
  if (active && active.scrollIntoView) active.scrollIntoView({ block: 'nearest' });
  const inp = $('#cmdInput'); if (inp && active) inp.setAttribute('aria-activedescendant', active.id);
}
function runCmdItem(it) { if (!it) return; closeCommandPalette(); if (it.run) it.run(); }
function renderCmdResults(q) {
  const root = $('#cmdResults'); if (!root) return; clear(root);
  const items = cmdFiltered(q); cmdData.visible = items;
  if (!items.length) { root.append(h('div', { class: 'cmd-empty' }, '没有匹配的页面、故障或快照')); return; }
  if (cmdData.index < 0 || cmdData.index >= items.length) cmdData.index = 0;
  let lastKind = '';
  items.forEach((it, i) => {
    if (it.kind !== lastKind) { lastKind = it.kind; root.append(h('div', { class: 'cmd-group' }, it.kind === 'view' ? '页面' : it.kind === 'incident' ? '故障' : '快照')); }
    const row = h('button', { class: 'cmd-result' + (i === cmdData.index ? ' active' : ''), type: 'button', role: 'option', id: 'cmd-opt-' + i, onclick: () => runCmdItem(it) },
      h('span', { class: 'cmd-ico', 'aria-hidden': 'true' }, it.icon),
      h('span', { class: 'cmd-result-main' }, h('span', { class: 'cmd-result-title' }, it.title), h('span', { class: 'cmd-result-sub' }, it.sub)),
      h('span', { class: 'cmd-result-kind' }, it.kind === 'view' ? '页面' : it.kind === 'incident' ? '故障' : '快照'));
    row.addEventListener('mouseenter', () => { if (cmdData.index !== i) setCmdActive(i); });
    root.append(row);
  });
}
function bindCommandPalette() {
  const btn = $('#commandBtn'); if (btn) btn.addEventListener('click', openCommandPalette);
  const ov = $('#commandPalette'); if (ov) ov.addEventListener('mousedown', (e) => { if (e.target === ov) closeCommandPalette(); });
  const inp = $('#cmdInput');
  if (inp) {
    inp.addEventListener('input', () => { cmdData.index = 0; renderCmdResults(inp.value); });
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); closeCommandPalette(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); const n = (cmdData.visible || []).length; if (n) setCmdActive((cmdData.index + 1) % n); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); const n = (cmdData.visible || []).length; if (n) setCmdActive((cmdData.index - 1 + n) % n); }
      else if (e.key === 'Enter') { e.preventDefault(); const it = (cmdData.visible || [])[cmdData.index]; if (it) runCmdItem(it); }
    });
  }
}

/* ---------------- navigation / routing / refresh ---------------- */
function parseRoute() {
  let raw = (location.hash || '').replace(/^#\/?/, '');
  if (!raw) return { view: 'overview', id: null };
  const parts = raw.split('/').map(s => { try { return decodeURIComponent(s); } catch (e) { return s; } });
  const v = parts[0] || 'overview';
  if (!VIEWS[v]) return { view: 'overview', id: null };
  return { view: v, id: parts[1] || null };
}
function routeHash() {
  let h = '#/' + state.view;
  if (state.view === 'incidents' && state.activeInc) h += '/' + encodeURIComponent(state.activeInc);
  if (state.view === 'snapshots' && state.activeSnap) h += '/' + encodeURIComponent(state.activeSnap);
  if (state.view === 'replay' && state.replayId) h += '/' + encodeURIComponent(state.replayId);
  return h;
}
function syncHash(push) {
  const h = routeHash();
  if (location.hash === h) { if (push) history.replaceState({ lt: true }, '', h); return; }
  if (push) history.pushState({ lt: true }, '', h); else history.replaceState({ lt: true }, '', h);
}
function applyRouteFromLocation() {
  const r = parseRoute();
  if (r.view === 'incidents') {
    if (state.view !== 'incidents') { $('#incStatus').value = ''; $('#incDomain').value = ''; }
    state.pendingIncident = r.id; state.activeInc = r.id || null; state.activeIncRev = null; state.incDetail = null;
  } else if (r.view === 'snapshots') {
    state.snapRole = ''; $('#snapRole').value = ''; state.activeSnap = r.id || null; state.snapDetail = null;
  } else if (r.view === 'replay') {
    if (r.id) state.replayId = r.id;
  }
  setView(r.view, { fromRoute: true });
}
function setView(name, opts) {
  if (!VIEWS[name]) return;
  opts = opts || {};
  const prev = state.view;
  if (prev === 'replay' && name !== 'replay') stopReplayPlayback();
  if (name === 'replay' && prev !== 'replay') { state.priorPaused = state.userPaused; state.userPaused = true; }
  if (prev === 'replay' && name !== 'replay') { state.userPaused = state.priorPaused || false; state.priorPaused = false; }
  state.view = name; state.tab = name;
  $$('.nav-item').forEach(b => { const on = b.dataset.view === name; b.classList.toggle('active', on); if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  $$('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + name));
  const cr = $('#viewCrumb'); const sub = $('#viewSub'); if (cr) cr.textContent = VIEWS[name].label; if (sub) sub.textContent = VIEWS[name].sub;
  updatePauseBtn(); updateLiveIndicator();
  if (name === 'overview') refreshOverview(false);
  else if (name === 'timeline') loadEvents();
  else if (name === 'snapshots') loadSnapshots();
  else if (name === 'incidents') loadIncidents(true);
  else if (name === 'replay') loadReplayOptions();
  syncHash(!opts.fromRoute);
  window.scrollTo({ top: 0, behavior: 'auto' });
}
async function tick() {
  updateClock();
  if (document.hidden || autoPaused() || state.autoBusy) return;
  state.autoBusy = true;
  try {
    if (state.view === 'overview') await refreshOverview(false);
    else { await refreshOverview(true); if (state.view === 'timeline') { if (!state.expanded.size && !state.eventSearch && state.eventOrder === 'newest' && !state.timelineHold && (Date.now() - state.lastTimelineTouch) > 2500) await loadEvents({ silent: true }); } else if (state.view === 'incidents') await refreshIncidentListOnly(); }
  } finally { state.autoBusy = false; updateLiveIndicator(); }
}
async function manualRefresh() {
  toast('正在刷新…', 900);
  if (state.view === 'overview') { await refreshOverview(false); }
  else if (state.view === 'timeline') { await refreshOverview(true); await loadEvents(); }
  else if (state.view === 'snapshots') { await refreshOverview(true); await loadSnapshots(); }
  else if (state.view === 'incidents') { await refreshOverview(true); await loadIncidents(false); }
  else if (state.view === 'replay') { await loadReplayOptions(); }
  toast('已刷新 · ' + fmtShort(Date.now() * 1000));
}
function exportCurrentEvents() {
  const evs = state.events.slice().sort((x, y) => (x.ts_us - y.ts_us) || String(x.event_id).localeCompare(String(y.event_id)));
  if (state.eventOrder !== 'oldest') evs.reverse();
  if (!evs.length) { toast('当前没有可导出的事件'); return; }
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  const payload = {
    exported_at_us: Date.now() * 1000, exported_at_iso: new Date().toISOString(),
    filters: { source: state.eventSource || null, kind: state.eventKind || null, q: (state.eventSearch || '').trim() || null, order: state.eventOrder, limit: state.eventLimit },
    count: evs.length, events: evs
  };
  downloadJson(payload, 'linuxtrace-events-' + stamp + '.json');
}
function bind() {
  fillEventFilters();
  bindCommandPalette();
  $$('.nav-item').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
  const brand = document.querySelector('.brand'); if (brand) brand.addEventListener('click', (e) => { e.preventDefault(); setView('overview'); });
  $('#themeBtn').addEventListener('click', toggleTheme);
  const es = $('#eventSearch');
  es.addEventListener('input', (e) => {
    state.eventSearch = e.target.value; clearTimeout(searchTimer);
    const v = e.target.value.trim();
    if (!v) { loadEvents(); return; }
    const m = $('#timelineMeta'); if (m) m.textContent = '正在全库搜索 “' + v + '” …（匹配 payload / kind / source / service / event_id）';
    searchTimer = setTimeout(() => loadEvents(), 320);
  });
  es.addEventListener('keydown', (e) => { if (e.key === 'Escape') { es.value = ''; state.eventSearch = ''; clearTimeout(searchTimer); loadEvents(); e.stopPropagation(); } });
  const ex = $('#exportEvents'); if (ex) ex.addEventListener('click', exportCurrentEvents);
  $('#eventKind').addEventListener('change', (e) => { state.eventKind = e.target.value; loadEvents(); });
  $('#eventOrder').addEventListener('change', (e) => { state.eventOrder = e.target.value; renderEvents(); });
  $('#eventLimit').addEventListener('change', (e) => { state.eventLimit = Number(e.target.value); loadEvents(); });
  const tlRoot = $('#timelineList'); if (tlRoot) { tlRoot.addEventListener('mouseenter', () => { state.timelineHold = true; }); tlRoot.addEventListener('mouseleave', () => { state.timelineHold = false; }); tlRoot.addEventListener('pointerdown', () => { state.lastTimelineTouch = Date.now(); }); }
  $('#snapRole').addEventListener('change', (e) => { state.snapRole = e.target.value; state.activeSnap = null; loadSnapshots(); });
  $('#incStatus').addEventListener('change', () => loadIncidents(true));
  $('#incDomain').addEventListener('change', () => loadIncidents(true));
  $('#replaySelect').addEventListener('change', (e) => { state.replayId = e.target.value; syncHash(true); loadReplay(); });
  $('#replayRange').addEventListener('change', (e) => { state.replayRange = e.target.value; loadReplay(); });
  $('#pauseBtn').addEventListener('click', () => { if (state.view === 'replay') return; state.userPaused = !state.userPaused; updatePauseBtn(); if (!state.userPaused) tick(); else toast('已暂停自动刷新；仍可手动「刷新」。'); });
  $('#refreshBtn').addEventListener('click', manualRefresh);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !autoPaused()) tick(); });
  window.addEventListener('popstate', () => { applyRouteFromLocation(); });
  document.addEventListener('keydown', (e) => {
    const t = e.target; const tag = t && t.tagName ? t.tagName.toLowerCase() : '';
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCommandPalette(); return; }
    if (cmdData.open && e.key === 'Escape') { e.preventDefault(); closeCommandPalette(); return; }
    if (tag === 'input' || tag === 'select' || tag === 'textarea' || (e.ctrlKey || e.metaKey || e.altKey)) return;
    const map = { '1': 'overview', '2': 'timeline', '3': 'snapshots', '4': 'incidents', '5': 'replay' };
    if (e.key === '/') { e.preventDefault(); if (state.view !== 'timeline') setView('timeline'); setTimeout(() => { const el = $('#eventSearch'); if (el) el.focus(); }, 80); return; }
    if (map[e.key]) { e.preventDefault(); setView(map[e.key]); }
    else if (e.key === 'p' || e.key === 'P') { e.preventDefault(); $('#pauseBtn').click(); }
    else if (e.key === 'r' || e.key === 'R') { e.preventDefault(); manualRefresh(); }
    else if (e.key === 't' || e.key === 'T') { e.preventDefault(); toggleTheme(); }
    else if (state.view === 'replay' && e.key === ' ') { e.preventDefault(); toggleReplayPlayback(); }
    else if (state.view === 'replay' && e.key === 'ArrowRight') { e.preventDefault(); stopPlaybackOnly(); setReplayIndex(state.replayIndex + 1, true); }
    else if (state.view === 'replay' && e.key === 'ArrowLeft') { e.preventDefault(); stopPlaybackOnly(); setReplayIndex(state.replayIndex - 1, true); }
  });
}
async function init() {
  initTheme(); bind(); updateClock(); updatePauseBtn(); updateLiveIndicator();
  setInterval(updateClock, 1000); setInterval(tick, 2000);
  await refreshOverview(false);
  const route = parseRoute();
  if (route.view && route.view !== 'overview') {
    if (route.view === 'incidents' && route.id) { state.pendingIncident = route.id; state.activeInc = route.id; }
    if (route.view === 'snapshots' && route.id) state.activeSnap = route.id;
    if (route.view === 'replay' && route.id) state.replayId = route.id;
    setView(route.view, { fromRoute: true });
    syncHash(false);
  } else {
    try { await loadEvents(); } catch (e) { console.error(e); }
    syncHash(false);
  }
}
document.addEventListener('DOMContentLoaded', init);
