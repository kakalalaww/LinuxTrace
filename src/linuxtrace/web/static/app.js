/* LinuxTrace read-only UI. Vanilla JS, no external resources; all dynamic text is inserted via textContent. */
'use strict';

const TZ = 'Asia/Shanghai';
const state = {
  tab: 'timeline',
  userPaused: false,
  priorPaused: false,
  autoBusy: false,
  overview: null,
  events: [],
  expanded: new Set(),
  eventSource: '',
  eventLimit: 60,
  snapshots: [],
  snapRole: '',
  activeSnap: null,
  baseSnap: '',
  incidents: [],
  activeInc: null,
  replayId: null,
  replayRange: 'incident',
  incidentsOptionsLoaded: false,
  toastTimer: null,
};

const $ = (sel) => document.querySelector(sel);
const dtFull = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const dtShort = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const dtClock = new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

function fmtFull(us) { if (!us) return '—'; const d = new Date(Math.floor(us / 1000)); let s = dtFull.format(d).replace(/\//g, '-'); return s; }
function fmtShort(us) { if (!us) return '—'; const d = new Date(Math.floor(us / 1000)); return dtShort.format(d).replace(/\//g, '-'); }
function fmtRel(ms) { if (ms === null || ms === undefined) return '—'; if (ms < 1000) return Math.round(ms) + ' ms'; if (ms < 60000) return (ms / 1000).toFixed(1) + ' s'; return (ms / 60000).toFixed(1) + ' min'; }
function shortSha(s) { return s ? String(s).slice(0, 12) : '—'; }
function oct(m) { if (m === null || m === undefined) return '—'; return '0' + Number(m).toString(8); }
function pretty(v) { try { return typeof v === 'string' ? v : JSON.stringify(v, null, 2); } catch (e) { return String(v); } }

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
      else if (k === 'html') e.innerHTML = v;
      else e.setAttribute(k, v === true ? '' : String(v));
    }
  }
  const add = (c) => { if (c === null || c === undefined || c === false) return; if (Array.isArray(c)) c.forEach(add); else e.append(c instanceof Node ? c : document.createTextNode(String(c))); };
  children.forEach(add);
  return e;
}
function pill(text, cls, dot) { return h('span', { class: 'pill ' + (cls || 'pill-grey') }, dot ? h('span', { class: 'dot' }) : null, text); }
function kindChip(c) { const map = { strong: '强候选', moderate: '待核实', insufficient: '证据不足' }; return h('span', { class: 'kindchip kind-' + c.classification }, map[c.classification] || c.classification); }
function domainLabel(d) { return d === 'publish' ? '发布' : '业务'; }
function domainClass(d) { return d === 'publish' ? 'publish' : 'business'; }

function toast(msg, ms) {
  const t = $('#toast'); if (!t) return; t.textContent = msg; t.classList.add('show');
  if (state.toastTimer) clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => t.classList.remove('show'), ms || 3500);
}

async function api(path) {
  const r = await fetch(path, { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
  let data = null;
  try { data = await r.json(); } catch (e) {}
  if (!r.ok) { const msg = data && data.error ? data.error.message : ('HTTP ' + r.status); throw new Error(msg); }
  return data;
}

function updateClock() { const c = $('#clock'); if (c) c.textContent = dtClock.format(new Date()).replace(/\//g, '-') + ' CST'; }
function isPaused() { return state.userPaused || state.tab === 'replay'; }
function updatePauseBtn() { const b = $('#pauseBtn'); if (!b) return; if (state.tab === 'replay') { b.textContent = '回放只读 · 自动刷新已暂停'; } else if (state.userPaused) { b.textContent = '恢复自动刷新'; } else { b.textContent = '暂停自动刷新'; } }

const RESULT_LABEL = { ok: '正常', body_mismatch: '正文不符', http_error: 'HTTP 错误', conn_refused: '拒绝连接', timeout: '超时', conn_reset: '连接重置', remote_disconnected: '连接被断开', error: '探测错误', skipped: '已跳过' };
const TARGET_LABEL = { entry: '固定入口 /health', static: '静态页 /static/check.txt', backend: '后端直连 /health', candidate: '候选入口 /health' };

function probeBox(target, p, ov) {
  const ok = p && p.result === 'ok';
  const isBusiness = target === 'entry' || target === 'static';
  let cls = 'probe-box ';
  if (ok) cls += 'ok';
  else if (isBusiness || target === 'backend') cls += 'bad';
  else cls += 'warn';
  const stateTxt = p ? (RESULT_LABEL[p.result] || p.result) : '无数据';
  const code = p && p.status_code !== null && p.status_code !== undefined ? 'HTTP ' + p.status_code : (p && p.error_kind ? p.error_kind : '—');
  return h('div', { class: cls },
    h('div', { class: 'ptitle' }, h('b', { text: TARGET_LABEL[target] || target }), h('span', { class: 'mono', text: p ? (p.elapsed_ms !== null ? p.elapsed_ms + ' ms' : '') : '' })),
    h('div', { class: 'pbig' }, h('span', { class: 'pstate' }, stateTxt), h('span', { class: 'pmeta' }, code)),
    h('div', { class: 'pmeta' }, p ? (fmtShort(p.ts_us) + (p.detail ? ' · ' + String(p.detail).slice(0, 48) : '')) : '等待采集器首个采样周期')
  );
}

function renderOverview(ov) {
  state.overview = ov;
  const root = $('#overview'); root.innerHTML = '';
  const b = ov.business || {}; const cfgState = ov.config_state || 'unknown';
  const cfgLabel = ov.config_state_label || '';
  const probes = ov.probes || {};
  // --- probe card
  const probeCard = h('div', { class: 'ov-card probes' },
    h('h3', {}, '业务与依赖探测', h('span', { class: 'pill pill-grey' }, '1s 采样 · ' + (TARGET_LABEL.entry ? '' : ''))),
    h('div', { class: 'probe-grid' },
      probeBox('entry', probes.entry, ov), probeBox('static', probes.static, ov),
      probeBox('backend', probes.backend, ov), probeBox('candidate', probes.candidate, ov)),
    h('div', { class: 'cfg-sub' }, '业务健康判定：固定入口 ', h('b', { text: b.entry_ok ? '正常' : '异常' }), '；静态页 ', h('b', { text: b.static_ok ? '正常' : '异常' }), '；业务契约 = HTTP 200 + 正文精确匹配。'),
    h('div', { class: 'cfg-sub' }, '候选入口仅用于生效验证，不作为业务约定入口；后端直连仅作诊断证据。')
  );
  // --- config card
  const disk = ov.disk || {}; const run = ov.running || {};
  const cfgCard = h('div', { class: 'ov-card' },
    h('h3', {}, '配置版本与生效状态', pill({ applied: '已生效', baseline: '基线运行', modified_unapplied: '已改未生效', publish_failed: '发布失败', check_failed: '校验失败', unreadable: '磁盘异常' }[cfgState] || cfgState, { applied: 'pill-green', baseline: 'pill-green', modified_unapplied: 'pill-amber', publish_failed: 'pill-red', check_failed: 'pill-red', unreadable: 'pill-red' }[cfgState] || 'pill-grey')),
    h('div', { class: 'configpair' },
      h('div', { class: 'cpbox' }, h('div', { class: 'lab' }, '磁盘最新版本'), h('div', { class: 'v' }, disk.snapshot_id || '（无）'), h('div', { class: 'sub' }, 'sha ' + shortSha(disk.sha256) + ' · ' + (disk.ts_local || '—'))),
      h('div', { class: 'cpbox' }, h('div', { class: 'lab' }, '有证据的运行版本'), h('div', { class: 'v' }, run.snapshot_id || '未确认'), h('div', { class: 'sub' }, 'sha ' + shortSha(run.sha256) + ' · ' + ({ applied_reload: '重载生效证据', baseline: '初始基线', unknown: '未知' }[run.source] || run.source)))
    ),
    h('div', { class: 'cfglabel ' + cfgState }, h('span', { class: 'dot', style: 'width:8px;height:8px;border-radius:50%;background:currentColor;display:inline-block' }), cfgLabel),
    h('div', { class: 'cfg-sub' }, ov.last_reload ? ['最近重载 ', h('b', {}, ov.last_reload.action_id), ' · 结果 ', h('b', {}, ({ applied: '已生效', failed: '失败', unknown: '未确认' }[ov.last_reload.outcome] || ov.last_reload.outcome)), ' · ', fmtShort(ov.last_reload.ts_us)] : '尚无重载动作；当前运行版本按初始基线推断。')
  );
  // --- collector card
  const col = ov.collector || {}; const hb = col.heartbeat || {}; const srcs = col.sources || {}; const gaps = col.gaps || {};
  const alive = hb.present && !hb.stale;
  const chip = (name, label) => { const s = srcs[name] || {}; const on = (s.healthy !== undefined) ? !!s.healthy : (name === 'inotify' ? !!s.active : !!(s.cursor_present && s.configured)); return h('span', { class: 'srcchip ' + (on ? 'on' : (s.configured ? 'off' : '')), title: name + ': ' + (on ? '正常' : (s.configured ? '未就绪' : '未启用')) }, (on ? '● ' : '○ ') + label); };
  const colCard = h('div', { class: 'ov-card' },
    h('h3', {}, '采集健康', alive ? pill('采集器存活', 'pill-green', true) : pill('采集器停止/心跳过期', 'pill-red', true)),
    h('div', { class: 'healthline' }, h('span', { class: 'big' }, alive ? '实时采集中' : '采集中断/已停止'), h('span', { class: 'meta-line', style: 'margin:0' }, '心跳间隔 ' + fmtRel(hb.age_ms) + ' · 周期 ' + (hb.cycles || 0) + ' · PID ' + (hb.pid || '—'))),
    h('div', { class: 'srcchips' }, chip('inotify', 'inotify'), chip('audit', 'auditd'), chip('nginx_error', 'nginx.log'), chip('journal', 'journald'), chip('bpf', 'eBPF.bind')),
    h('div', { class: 'cfg-sub' }, '采集缺口 ', h('b', { text: String(gaps.count || 0) }), gaps.last_gap ? ' 次；最近 ' + fmtShort(gaps.last_gap_us) + ' 缺失 ' + gaps.last_gap.gap_ms + 'ms' : '；没有检测到采集器停机缺口。'),
    h('div', { class: 'cfg-sub' }, '事件 ', h('b', { text: String(ov.counts.events) }), ' 条 · 快照 ', h('b', { text: String(ov.counts.snapshots) }), ' 个 · 故障 ', h('b', { text: String(ov.counts.incidents) }), ' 条')
  );
  // --- open incidents card
  const open = (ov.incidents && ov.incidents.open) || [];
  const incCard = h('div', { class: 'ov-card ov-incidents' },
    h('h3', {}, '当前未关闭故障', pill(open.length ? '有 ' + open.length + ' 条待处理' : '无未关闭故障', open.length ? 'pill-red' : 'pill-green', true)),
    open.length === 0 ? h('div', { class: 'ov-empty' }, '✓ 业务/发布均无未关闭故障；固定入口与静态页的连续健康由探针确认。') : null,
    ...open.map(i => {
      const s = i.summary || {};
      return h('div', { class: 'ov-inc-item', onclick: () => openIncident(i.incident_id) },
        h('div', { class: 'left' }, h('div', { class: 'title' }, h('span', { class: 'inc-badge ' + domainClass(i.domain) }, domainLabel(i.domain)), ' ', i.title || i.incident_id), h('div', { class: 'meta-line', style: 'margin:2px 0 0' }, i.incident_id + ' · top=' + (s.top_candidate || '—') + ' (' + (s.top_score || 0) + ', ' + (s.classification || '—') + ')')),
        h('span', { class: 'pill pill-grey' }, '查看 →'));
    })
  );
  root.append(probeCard, cfgCard, colCard, incCard);
  // top pills
  $('#modePill').textContent = '模式 ' + ov.mode + ' · 规则 ' + (ov.rule_version || (state.overview && 'v1') || '—');
  const cp = $('#collectorPill');
  if (alive) { cp.className = 'pill pill-green'; cp.innerHTML = '<span class="dot"></span>采集器存活'; }
  else { cp.className = 'pill pill-red'; cp.innerHTML = '<span class="dot"></span>采集器异常'; }
}

async function refreshOverview() {
  try { const ov = await api('/api/overview'); renderOverview(ov); }
  catch (e) { $('#collectorPill').className = 'pill pill-red'; $('#collectorPill').textContent = 'API 不可达'; console.error(e); }
}

// ---------------- timeline ----------------
const SOURCES = ['', 'inotify', 'reconcile', 'audit', 'nginx_error', 'probe', 'state', 'port', 'action', 'journal', 'collector', 'bpf'];
function fillSourceOptions() { const sel = $('#eventSource'); if (sel.options.length > 1) return; SOURCES.slice(1).forEach(s => { const o = h('option', { value: s }, s); sel.append(o); }); }

function eventRow(ev, expandedSet) {
  const row = h('div', { class: 'event-row' + (expandedSet.has(ev.event_id) ? ' expanded' : ''), dataset: { eventId: ev.event_id } });
  const nowrap = h('div', { class: 'ev-time', title: ev.ts_iso || '' }, fmtShort(ev.ts_us));
  const src = h('div', { class: 'ev-src ' + (ev.source || '') , title: ev.source }, ev.source || '?');
  const sum = h('div', { class: 'ev-sum' }, ev.summary || '', h('span', { class: 'ev-kind' }, ev.kind || ''));
  const main = h('div', { class: 'event-main', onclick: () => { if (expandedSet.has(ev.event_id)) expandedSet.delete(ev.event_id); else expandedSet.add(ev.event_id); row.classList.toggle('expanded'); } }, nowrap, src, sum);
  const pre = h('pre', { class: 'ev-payload' }, (ev.payload ? JSON.stringify(ev.payload, null, 2) : '(no payload)'));
  row.append(main, pre);
  return row;
}

function renderEventList(container, events, expandedSet, newestFirst) {
  container.innerHTML = '';
  if (!events || !events.length) { container.append(h('div', { class: 'empty' }, '暂无事件。等待采集器采样或检查过滤条件。')); return; }
  const list = newestFirst ? events.slice().reverse() : events.slice();
  for (const ev of list) container.append(eventRow(ev, expandedSet));
}

async function loadEvents() {
  try {
    const q = new URLSearchParams(); q.set('limit', String(state.eventLimit)); q.set('tail', '1'); if (state.eventSource) q.set('source', state.eventSource);
    const data = await api('/api/events?' + q.toString());
    state.events = data.items || [];
    renderEventList($('#timelineList'), state.events, state.expanded, true);
    const latest = state.events.length ? state.events[state.events.length - 1].ts_us : null;
    $('#timelineMeta').textContent = '返回 ' + state.events.length + ' 条（最新在前）' + (latest ? ' · 最新事件 ' + fmtFull(latest) : '') + ' · ' + (isPaused() ? '自动刷新已暂停' : '每 2 秒自动刷新');
  } catch (e) { console.error(e); }
}

// ---------------- snapshots ----------------
async function loadSnapshots(preserve) {
  try {
    const q = new URLSearchParams(); q.set('limit', '60'); if (state.snapRole) q.set('role', state.snapRole);
    const data = await api('/api/snapshots?' + q.toString());
    state.snapshots = data.items || [];
    const ids = state.snapshots.map(s => s.snapshot_id);
    if (!state.activeSnap || !ids.includes(state.activeSnap)) { state.activeSnap = state.snapshots.length ? state.snapshots[0].snapshot_id : null; state.baseSnap = ''; }
    renderSnapshotList();
    if (state.activeSnap) await loadSnapshotDetail(state.activeSnap, state.baseSnap); else { $('#snapDetail').innerHTML = '<div class="empty">还没有快照。启动采集器后会建立基线。</div>'; }
  } catch (e) { console.error(e); }
}

function renderSnapshotList() {
  const root = $('#snapList'); root.innerHTML = '';
  if (!state.snapshots.length) { root.append(h('div', { class: 'empty' }, '暂无快照')); return; }
  for (const s of state.snapshots) {
    const item = h('div', { class: 'snap-item' + (s.snapshot_id === state.activeSnap ? ' active' : ''), onclick: () => { state.activeSnap = s.snapshot_id; state.baseSnap = ''; renderSnapshotList(); loadSnapshotDetail(s.snapshot_id, ''); } },
      h('div', { class: 'top' }, h('span', { class: 'sid' }, s.snapshot_id), h('span', { class: 'ts' }, s.ts_local || fmtShort(s.ts_us))),
      h('div', { class: 'meta' }, (s.role === 'static' ? 'static' : 'config') + ' · ' + (s.state || '?') + ' · mode ' + oct(s.mode) + ' · sha ' + shortSha(s.sha256) + (s.previous_id ? ' ← ' + s.previous_id : ' · baseline') + (s.gap ? ' · GAP' : ''))
    );
    root.append(item);
  }
}

function semChips(diff) {
  const sd = diff.semantic_diff || {}; const sem = diff.semantics_current || {}; const prev = diff.semantics_previous || {};
  const out = [];
  const lc = sd.listen_changed; const uc = sd.upstream_changed;
  out.push(h('span', { class: 'semchip ' + (lc ? 'changed' : 'same') }, 'listen ' + (prev.listen_ports || []).join(',') + ' → ' + (sem.listen_ports || []).join(',') + (lc ? ' （变更）' : ' （未变）')));
  out.push(h('span', { class: 'semchip ' + (uc ? 'changed' : 'same') }, 'upstream ' + (prev.upstreams || []).join(',') + ' → ' + (sem.upstreams || []).join(',') + (uc ? ' （变更）' : ' （未变）')));
  const mc = diff.metadata_changes || [];
  if (mc.length) out.push(h('span', { class: 'semchip changed' }, '元数据: ' + mc.join(', ')));
  return out;
}

async function loadSnapshotDetail(id, base) {
  const root = $('#snapDetail');
  try {
    const q = new URLSearchParams(); if (base) q.set('base', base);
    const data = await api('/api/snapshots/' + encodeURIComponent(id) + '/diff' + (q.toString() ? '?' + q.toString() : ''));
    renderSnapshotDetail(data);
  } catch (e) { root.innerHTML = ''; root.append(h('div', { class: 'empty' }, '加载差异失败：' + e.message)); }
}

function renderSnapshotDetail(data) {
  const root = $('#snapDetail'); root.innerHTML = '';
  const cur = data.snapshot || {}; const base = data.base || {}; const diff = data.diff || {};
  const head = h('div', { class: 'sd-head' }, h('h3', {}, cur.snapshot_id + '  ↔  ' + (base ? base.snapshot_id : '（基线，无前版）')), pill(cur.role + ' / ' + cur.state, cur.state === 'present' ? 'pill-green' : 'pill-red'));
  const baseSel = h('select', { onchange: (e) => { state.baseSnap = e.target.value; loadSnapshotDetail(cur.snapshot_id, state.baseSnap); } }, h('option', { value: '' }, '对照上一版（默认）'), ...state.snapshots.filter(s => s.snapshot_id !== cur.snapshot_id && s.role === cur.role).map(s => h('option', { value: s.snapshot_id, selected: state.baseSnap === s.snapshot_id ? 'selected' : null }, '对照 ' + s.snapshot_id + ' · ' + fmtShort(s.ts_us))));
  baseSel.value = state.baseSnap || '';
  root.append(head, h('div', { class: 'filters', style: 'margin:4px 0' }, h('label', {}, '基准版本 ', baseSel), h('span', { class: 'meta-line', style: 'margin:0' }, '当前捕获 ' + (cur.ts_local || fmtShort(cur.ts_us)) + ' · event ' + (cur.event_id || '—'))))
  // actor
  if (data.operator) {
    const o = data.operator;
    root.append(h('div', { class: 'actor-box' }, h('div', { class: 'who' }, 'Audit 操作身份：auid=' + (o.auid === null ? '未知' : o.auid) + ' (' + (o.auid_name || (o.auid === null ? '未设置/未知' : '未知用户')) + ') → euid=' + o.euid + ' (' + (o.euid_name || '?') + ')'), h('div', { class: 'sub' }, '进程 ' + (o.exe || '?') + ' comm=' + (o.comm || '?') + ' pid=' + (o.pid || '?') + ' · syscall ' + (o.syscall || '?') + ' · audit serial ' + (o.audit_serial || a(o)) + ' · ' + (o.ts_iso || '') + (data.ambiguous ? ' · ⚠ 同窗口存在多候选身份，请人工核对' : '')), h('div', { class: 'sub' }, 'Audit 路径: ' + (o.paths || []).join(' ; '))));
  } else {
    root.append(h('div', { class: 'actor-box none' }, '未找到与该快照匹配的 Audit 文件写记录 → 操作身份：未知（不猜测为 root，也不把缺失当无操作）。'));
  }
  function a(o) { return o.audit_serial || '?'; }
  const kv = h('dl', { class: 'kv' });
  const row = (k, v) => { kv.append(h('dt', {}, k), h('dd', {}, v)); };
  row('SHA-256', (cur.sha256 || '—') + '  ←  ' + (base.sha256 || '—'));
  row('mode / uid / gid', oct(cur.mode) + ' / ' + (cur.uid === null ? '—' : cur.uid) + ' / ' + (cur.gid === null ? '—' : cur.gid) + '  ←  ' + oct(base.mode) + ' / ' + (base.uid === null ? '—' : base.uid) + ' / ' + (base.gid === null ? '—' : base.gid));
  row('大小 / mtime', (cur.size_bytes === null ? '—' : cur.size_bytes + ' B') + '  ←  ' + (base.size_bytes === null ? '—' : base.size_bytes + ' B') + ' · mtime ' + (cur.mtime_us ? fmtFull(cur.mtime_us) : '—'));
  row('变更字段', (diff.metadata_changes || []).join(', ') || '无元数据变化；内容' + (diff.content_changed ? '有变化' : '未变化'));
  root.append(kv, h('div', { class: 'semchips' }, ...semChips(diff)));
  root.append(h('div', { class: 'section-title' }, '统一差异（当前 ← 基准）：'));
  const box = h('div', { class: 'diffbox' });
  const lines = diff.text_diff || [];
  if (!lines.length) box.append(h('div', { class: 'diff-empty' }, diff.content_changed ? '（无文本差异可显示；文件状态可能为删除/不可读，详见元数据）' : '内容没有变化（可能只是权限/属主等元数据变化）。'));
  for (const line of lines) {
    let cls = 'diff-line';
    if (line.startsWith('+++') || line.startsWith('---')) cls += ' file';
    else if (line.startsWith('@@')) cls += ' hunk';
    else if (line.startsWith('+')) cls += ' add';
    else if (line.startsWith('-')) cls += ' del';
    box.append(h('div', { class: cls }, line === '' ? ' ' : line));
  }
  root.append(box);
  if (diff.text_diff_truncated) root.append(h('div', { class: 'cfg-sub' }, '（diff 过长，已截断至 400 行；原始快照内容在对象库中）'));
  if (base && base.snapshot_id) {
    const bsam = diff.semantics_previous || {}; const csam = diff.semantics_current || {};
    root.append(h('div', { class: 'cfg-sub' }, '语义抽取（仅受控单文件）：listen=' + JSON.stringify(csam.listen_ports) + '，upstream=' + JSON.stringify(csam.upstreams) + '；未解析 include/变量，遇到不支持结构仅展示原始 diff。'));
  }
}

// ---------------- incidents ----------------
async function loadIncidents(forceDetail) {
  try {
    const q = new URLSearchParams(); q.set('limit', '100'); if ($('#incStatus').value) q.set('status', $('#incStatus').value); if ($('#incDomain').value) q.set('domain', $('#incDomain').value);
    const data = await api('/api/incidents?' + q.toString());
    state.incidents = data.items || [];
    const ids = state.incidents.map(i => i.incident_id);
    if (!state.activeInc || !ids.includes(state.activeInc)) state.activeInc = state.incidents.length ? state.incidents[0].incident_id : null;
    renderIncidentList();
    if (state.activeInc) await loadIncidentDetail(state.activeInc, true); else $('#incDetail').innerHTML = '<div class="empty">暂无故障记录。S02（只改未重载）只产生“已修改未生效”，不产生故障；连续失败达到阈值才打开故障。</div>';
  } catch (e) { console.error(e); }
}

function renderIncidentList() {
  const root = $('#incList'); root.innerHTML = '';
  if (!state.incidents.length) { root.append(h('div', { class: 'empty' }, '当前过滤条件下没有故障。')); return; }
  for (const i of state.incidents) {
    const s = i.summary || {};
    root.append(h('div', { class: 'inc-item' + (i.incident_id === state.activeInc ? ' active' : ''), onclick: () => { state.activeInc = i.incident_id; renderIncidentList(); loadIncidentDetail(i.incident_id, false); } },
      h('div', { class: 'top' }, h('span', { class: 'inc-badge ' + domainClass(i.domain) }, domainLabel(i.domain)), h('span', { class: 'ts' }, i.opened_local || fmtShort(i.opened_us))),
      h('div', { class: 'title' }, i.title || i.kind),
      h('div', { class: 'topc' }, (s.top_candidate || '无候选') + ' · ' + (s.top_score || 0) + '/100 · ' + ({ strong: '强候选', moderate: '待核实', insufficient: '证据不足' }[s.classification] || '—')),
      h('div', { class: 'top' }, h('span', { class: 'inc-badge ' + (i.status === 'open' ? 'open' : 'resolved') }, i.status === 'open' ? '未关闭' : '已恢复'), h('span', { class: 'ts' }, i.incident_id))
    ));
  }
}

function eventRef(e) {
  return h('span', { class: 'evref' }, (e.event_kind || '') + ' · ' + fmtShort(e.ts_us) + ' · ' + (e.event_id || '').slice(0, 14));
}

function renderCandidate(c) {
  const card = h('div', { class: 'cand' + (c.rank === 1 ? ' top' : '') });
  const head = h('div', { class: 'cand-head' },
    h('div', {}, h('span', { class: 'cand-name' }, '#' + c.rank + ' ' + c.candidate), ' ', kindChip(c), ' ', c.runtime_evidence ? pill('有运行证据', 'pill-blue') : pill('无运行证据', 'pill-grey')),
    h('div', { class: 'cand-score' }, c.score + ' / ' + (c.max_score || 100)));
  card.append(head, h('div', { class: 'scorebar' }, h('span', { style: 'width:' + Math.min(100, c.score) + '%' })), h('div', { class: 'cand-summary' }, c.summary || ''));
  if (c.reasons && c.reasons.length) {
    const tbl = h('table', { class: 'reason-table' }, h('thead', {}, h('tr', {}, h('th', {}, '分值'), h('th', {}, '规则'), h('th', {}, '证据与解释'), h('th', {}, '事件'))));
    const tb = h('tbody', {});
    for (const r of c.reasons) {
      tb.append(h('tr', {}, h('td', { class: 'pts' }, '+' + r.points), h('td', { class: 'ruleid' }, r.rule_id), h('td', {}, r.reason || ''), h('td', {}, eventRef(r))));
    }
    tbl.append(tb); card.append(tbl);
  }
  for (const ce of (c.counter_evidence || [])) card.append(h('div', { class: 'counter' }, '反证 / 限定  [' + (ce.rule_id || '') + '] ' + (ce.reason || '')));
  for (const me of (c.missing_evidence || [])) card.append(h('div', { class: 'missing' }, '缺失证据：' + me));
  return card;
}

async function loadIncidentDetail(id, keep) {
  const root = $('#incDetail');
  try {
    const inc = await api('/api/incidents/' + encodeURIComponent(id));
    if (state.activeInc !== id) return;
    state.activeIncDetail = inc;
    renderIncidentDetail(root, inc);
  } catch (e) { if (keep) { /* list may have refreshed; don't wipe */ } console.error(e); }
}

function renderIncidentDetail(root, inc) {
  root.innerHTML = '';
  const s = inc.summary || {};
  const head = h('div', { class: 'inc-head' },
    h('div', {},
      h('div', {}, h('span', { class: 'inc-badge ' + domainClass(inc.domain) }, domainLabel(inc.domain)), ' ', h('span', { class: 'inc-badge ' + (inc.status === 'open' ? 'open' : 'resolved') }, inc.status === 'open' ? '未关闭' : '已恢复'), ' ', pill('revision ' + inc.revision, 'pill-grey'), ' ', pill('rule ' + inc.rule_version, 'pill-grey')),
      h('h3', {}, inc.title || inc.kind),
      h('div', { class: 'inc-meta' }, inc.incident_id + ' · service=' + inc.service + ' · target=' + inc.target + ' · kind=' + inc.kind)),
    h('button', { class: 'btn small', onclick: () => openReplay(inc.incident_id) }, '在只读回放中打开 →'));
  root.append(head);
  root.append(h('div', { class: 'inc-meta', style: 'margin:6px 0' }, '首次失败 ' + fmtFull(inc.opened_us) + ' → 判定 ' + fmtFull(inc.detected_us) + (inc.resolved_us ? ' → 恢复 ' + fmtFull(inc.resolved_us) : '') + ' · 检测延迟 ' + (s.detection_delay_ms !== undefined ? s.detection_delay_ms + ' ms' : '—') + ' · 候选 ' + (s.candidate_count || 0) + ' 个'));
  if ((inc.missing_sources || []).length) root.append(h('div', { class: 'missing' }, '缺失来源：' + inc.missing_sources.join(', ') + '（不把缺失证据当反证；显示为未知）'));
  if (!inc.candidates || !inc.candidates.length) {
    root.append(h('div', { class: 'empty' }, '证据不足：未生成达到展示门槛的候选。请查看时间线原始事件。'));
  } else {
    for (const c of inc.candidates) root.append(renderCandidate(c));
  }
  // recovery actions
  if (inc.recovery_actions && inc.recovery_actions.length) {
    const limitUs = (inc.resolved_us || Date.now() * 1000) + 20_000_000;
    const acts = inc.recovery_actions.filter(a => a.ts_us >= inc.opened_us - 2_000_000 && a.ts_us <= limitUs && ['reload', 'restore', 'check'].includes(a.kind));
    if (acts.length) {
      root.append(h('div', { class: 'section-title' }, '恢复 / 发布动作（按时间）'));
      for (const a of acts) root.append(h('div', { class: 'cfg-sub' }, h('span', { class: 'evref' }, fmtShort(a.ts_us) + ' '), h('b', {}, a.kind), ' rc=' + a.rc + ' ok=' + Boolean(a.ok) + ' · ' + ((a.command || []).join(' ')).slice(0, 160) + ' · ' + a.action_id));
    }
  }
}

function openIncident(id) {
  state.activeInc = id;
  setTab('incidents', true);
}

// ---------------- replay ----------------
async function loadReplayOptions() {
  try {
    const data = await api('/api/incidents?limit=200');
    const incs = data.items || [];
    const sel = $('#replaySelect'); const current = state.replayId || sel.value;
    sel.innerHTML = '';
    if (!incs.length) { sel.append(h('option', { value: '' }, '（暂无历史故障）')); state.replayId = null; return; }
    for (const i of incs) sel.append(h('option', { value: i.incident_id }, '[' + domainLabel(i.domain) + '] ' + i.incident_id + ' · ' + (i.title || i.kind)));
    const ids = incs.map(i => i.incident_id);
    if (!current || !ids.includes(current)) state.replayId = ids[0]; else state.replayId = current;
    sel.value = state.replayId || '';
    await loadReplay();
  } catch (e) { console.error(e); }
}

async function loadReplay() {
  const body = $('#replayBody'); const banner = $('#replayBanner');
  const id = state.replayId || $('#replaySelect').value;
  if (!id) { banner.textContent = '历史实测回放（只读）— 暂无历史故障可回放'; body.innerHTML = '<div class="empty">没有可回放的故障记录。</div>'; return; }
  try {
    const inc = await api('/api/incidents/' + encodeURIComponent(id));
    const r = $('#replayRange').value || 'incident';
    let from = (inc.opened_us || 0) - 120_000_000; let to = inc.detected_us || inc.opened_us;
    if (r === 'resolved') to = inc.resolved_us || (Date.now() * 1000);
    if (r === 'wide') to = Date.now() * 1000;
    const q = new URLSearchParams(); q.set('from', String(from)); q.set('to', String(to)); q.set('limit', '200');
    const evd = await api('/api/events?' + q.toString());
    const evs = evd.items || [];
    banner.innerHTML = '';
    banner.append('历史实测回放（只读）｜ ', h('b', {}, inc.incident_id), ' · ' + (inc.title || inc.kind) + ' · 窗口 ' + fmtShort(from) + ' → ' + fmtShort(to) + ' · ' + evs.length + ' 条真实事件 · 规则 ' + inc.rule_version + '（不随采集器推进，不使用当前时间重新关联）');
    body.innerHTML = '';
    const left = h('div', { class: 'evbox' }, h('h4', {}, '事件链（原始时间顺序）'), h('div', { class: 'event-list', id: 'replayEvents' }));
    const right = h('div', { class: 'evbox' }, h('h4', {}, '冻结于判定时刻的候选与证据'), h('div', { class: 'inc-meta', style: 'margin-bottom:6px' }, '首次失败 ' + fmtFull(inc.opened_us) + ' → 判定 ' + fmtFull(inc.detected_us) + (inc.resolved_us ? ' → 恢复 ' + fmtFull(inc.resolved_us) : '') + ' · 修订 ' + inc.revision));
    if (!inc.candidates || !inc.candidates.length) right.append(h('div', { class: 'empty' }, '无候选'));
    for (const c of inc.candidates) right.append(renderCandidate(c));
    body.append(left, right);
    renderEventList($('#replayEvents'), evs, new Set(), false);
  } catch (e) { console.error(e); banner.textContent = '回放加载失败：' + e.message; }
}

function openReplay(id) {
  state.replayId = id;
  state.replayRange = $('#replayRange').value || 'incident';
  setTab('replay', true);
}

// ---------------- tabs & refresh ----------------
function setTab(name, skipLoad) {
  if (name === state.tab && !skipLoad && name === 'replay') { loadReplay(); return; }
  if (state.tab === 'replay' && name !== 'replay') { state.userPaused = state.priorPaused || false; }
  if (name === 'replay' && state.tab !== 'replay') { state.priorPaused = state.userPaused; state.userPaused = true; }
  state.tab = name;
  document.querySelectorAll('.tab').forEach(b => { const on = b.dataset.tab === name; b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false'); });
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + name));
  updatePauseBtn();
  if (name === 'timeline') loadEvents();
  if (name === 'snapshots') loadSnapshots();
  if (name === 'incidents') loadIncidents();
  if (name === 'replay') loadReplayOptions();
}

async function tick() {
  updateClock();
  if (document.hidden || isPaused() || state.autoBusy) return;
  state.autoBusy = true;
  try {
    await refreshOverview();
    if (state.tab === 'timeline') await loadEvents();
    else if (state.tab === 'incidents') await loadIncidents();
  } finally { state.autoBusy = false; }
}

function bind() {
  fillSourceOptions();
  $('#eventSource').addEventListener('change', (e) => { state.eventSource = e.target.value; loadEvents(); });
  $('#eventLimit').addEventListener('change', (e) => { state.eventLimit = Number(e.target.value); loadEvents(); });
  $('#snapRole').addEventListener('change', (e) => { state.snapRole = e.target.value; state.activeSnap = null; loadSnapshots(); });
  $('#incStatus').addEventListener('change', () => loadIncidents());
  $('#incDomain').addEventListener('change', () => loadIncidents());
  $('#replaySelect').addEventListener('change', (e) => { state.replayId = e.target.value; loadReplay(); });
  $('#replayRange').addEventListener('change', () => loadReplay());
  document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => setTab(b.dataset.tab)));
  $('#pauseBtn').addEventListener('click', () => { if (state.tab === 'replay') return; state.userPaused = !state.userPaused; updatePauseBtn(); if (!state.userPaused) tick(); else toast('已暂停自动刷新；仍可手动“立即刷新”。'); });
  $('#refreshBtn').addEventListener('click', async () => { await refreshOverview(); if (state.tab === 'timeline') await loadEvents(); else if (state.tab === 'snapshots') await loadSnapshots(); else if (state.tab === 'incidents') await loadIncidents(); else if (state.tab === 'replay') await loadReplayOptions(); toast('已刷新'); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !isPaused()) tick(); });
}

async function init() {
  bind(); updateClock(); updatePauseBtn();
  setInterval(updateClock, 1000);
  await refreshOverview();
  await loadEvents();
  setInterval(tick, 2000);
}
document.addEventListener('DOMContentLoaded', init);
