/* ==========================================================================
   观澜 · 公众号工作台 —— 前端交互
   ========================================================================== */
'use strict';

const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

const VIEW_META = {
  overview: { title: '数据总览', eyebrow: 'OVERVIEW' },
  articles: { title: '内容库', eyebrow: 'CONTENT LIBRARY' },
  collect: { title: '数据采集', eyebrow: 'DATA COLLECTION' },
  studio: { title: '内容工坊', eyebrow: 'CONTENT STUDIO' },
  exports: { title: '导出与看板', eyebrow: 'EXPORT & REPORT' },
};

const CH_COLORS = ['#1f4d3f', '#dd5837', '#c9973f', '#6f8f7c', '#9c6b4e', '#3d6b7d', '#b7a58f', '#8d6d8f'];
const DRAFT_STATUS = { idea: '选题', draft: '草稿', ready: '待发布', published: '已发布' };
const STAGE_LABEL = {
  queued: '排队中', probe: '校验会话', list: '读取发表记录', stats: '读取文章统计', growth: '读取粉丝增长',
  trend: '解析渠道趋势', save: '写入本地数据库', export: '生成导出文件', done: '同步完成', error: '同步失败',
  prepare: '准备演示数据', articles: '生成文章数据',
};
const SORT_LABEL = { latest: '最新发布', reads: '阅读人数最高', interaction: '互动率最高', finish: '完读率最高', shares: '分享人数最多' };

const state = {
  days: 90,
  view: 'overview',
  overview: null,
  session: { connected: false },
  articles: null,
  articlesKey: '',
  artSeq: 0,
  art: { q: '', tag: '', original: '', year: '', month: '', day: '', sort: 'latest', page: 1, page_size: 10 },
  drafts: [],
  currentDraftId: null,
  currentDraft: null,
  draftDirty: false,
  draftVersion: 0,
  draftMode: 'split',
  draftSaving: false,
  saveTimer: null,
  exports: null,
  meta: {},
  counts: {},
  connTab: 'cdp',
  cdpBrowser: 'chrome',
  syncOpts: { days: 90, growth: true, trend: true, start: defaultSyncDate(-89), end: defaultSyncDate(0) },
  job: null,
  pollTimer: null,
  drawer: null,
  charts: {},
  modalResolve: null,
};

/* --------------------------------------------------------------------------
   基础工具
   -------------------------------------------------------------------------- */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function fmt(n, digits) {
  if (n === null || n === undefined || n === '' || isNaN(Number(n))) return '—';
  const d = digits === undefined ? 0 : digits;
  return Number(n).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtCompact(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return '—';
  const v = Number(n);
  if (Math.abs(v) >= 100000000) return (v / 100000000).toFixed(1).replace(/\.0$/, '') + '亿';
  if (Math.abs(v) >= 10000) return (v / 10000).toFixed(1).replace(/\.0$/, '') + '万';
  return fmt(v);
}
function pct(v, digits) {
  if (v === null || v === undefined || isNaN(Number(v))) return '—';
  return (Number(v) * 100).toFixed(digits === undefined ? 1 : digits) + '%';
}
function signed(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return '—';
  return (Number(n) > 0 ? '+' : '') + fmt(n);
}
function shortDate(s) { return s ? String(s).slice(5, 16) : '—'; }
function formatSize(bytes) {
  const b = Number(bytes || 0);
  if (b >= 1048576) return (b / 1048576).toFixed(2) + ' MB';
  if (b >= 1024) return (b / 1024).toFixed(1) + ' KB';
  return b + ' B';
}
function debounce(fn, wait) {
  let t;
  return function () { const args = arguments; clearTimeout(t); t = setTimeout(() => fn.apply(this, args), wait); };
}
function clone(obj) { return JSON.parse(JSON.stringify(obj)); }
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
function parseTagsInput(str) {
  const out = [];
  String(str || '').split(/[,，\n]/).forEach(raw => {
    let t = raw.trim().replace(/^#+/, '').slice(0, 20);
    if (t && !out.includes(t) && out.length < 8) out.push(t);
  });
  return out;
}
function toneFor(item) {
  const key = (item.tags && item.tags[0]) || '未分类';
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) >>> 0;
  return h % 6;
}

async function api(url, options) {
  const opts = Object.assign({ headers: {} }, options || {});
  if (opts.body && typeof opts.body === 'string') opts.headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetch(url, opts);
  } catch (e) {
    throw new Error('无法连接本地服务，请确认工作台仍在运行。');
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok || !data || data.ok === false) {
    const err = new Error((data && data.error) || ('请求失败（HTTP ' + res.status + '）'));
    err.status = res.status;
    err.hint = data && data.hint;
    throw err;
  }
  return data;
}

function toast(message, type, duration) {
  const root = $('#toast-root');
  const el = document.createElement('div');
  el.className = 'toast ' + (type || 'success');
  const icon = type === 'error' ? 'i-alert' : (type === 'info' ? 'i-info' : 'i-check');
  el.innerHTML = '<svg class="ic"><use href="#' + icon + '"></use></svg><span>' + esc(message) + '</span>';
  root.appendChild(el);
  const ms = duration || (type === 'error' ? 4800 : 3200);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 280); }, ms);
}

function setButtonBusy(btn, busy, text) {
  if (!btn) return;
  if (busy) {
    if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span>' + esc(text || '处理中…') + '</span>';
  } else {
    btn.disabled = false;
    if (btn.dataset.origHtml) { btn.innerHTML = btn.dataset.origHtml; delete btn.dataset.origHtml; }
  }
}

function setInlineMsg(el, text, type) {
  if (!el) return;
  if (!text) { el.className = 'inline-msg'; el.textContent = ''; return; }
  el.className = 'inline-msg ' + (type || 'success');
  el.textContent = text;
}

/* --------------------------------------------------------------------------
   弹窗：确认 / 设置
   -------------------------------------------------------------------------- */
function closeModal(value) {
  const root = $('#modal-root');
  root.innerHTML = '';
  document.body.style.overflow = state.drawer ? 'hidden' : '';
  if (state.modalResolve) { const r = state.modalResolve; state.modalResolve = null; r(value); }
}
function confirmDialog(opts) {
  return new Promise(resolve => {
    state.modalResolve = resolve;
    const root = $('#modal-root');
    root.innerHTML =
      '<div class="modal-backdrop" data-modal-backdrop>' +
        '<div class="modal" role="dialog" aria-modal="true">' +
          '<h3>' + esc(opts.title || '请确认') + '</h3>' +
          '<p>' + esc(opts.message || '') + '</p>' +
          '<div class="modal-actions">' +
            '<button class="btn btn-ghost" data-modal-cancel>' + esc(opts.cancelText || '取消') + '</button>' +
            '<button class="btn ' + (opts.danger ? 'btn-danger' : 'btn-primary') + '" data-modal-ok>' + esc(opts.confirmText || '确认') + '</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    $('[data-modal-cancel]', root).addEventListener('click', () => closeModal(false));
    $('[data-modal-ok]', root).addEventListener('click', () => closeModal(true));
    $('[data-modal-backdrop]', root).addEventListener('click', e => { if (e.target === e.currentTarget) closeModal(false); });
  });
}
function openSettingsModal() {
  const m = state.meta || {};
  const root = $('#modal-root');
  root.innerHTML =
    '<div class="modal-backdrop" data-modal-backdrop>' +
      '<div class="modal" role="dialog" aria-modal="true">' +
        '<h3>公众号信息与看板标题</h3>' +
        '<p>这些文字会显示在侧边栏、独立 HTML 看板与导出文件中。</p>' +
        '<label class="field-label" for="modal-account">公众号名称</label>' +
        '<input class="text-input" id="modal-account" maxlength="40" value="' + esc(m.account_name || '') + '">' +
        '<label class="field-label" for="modal-tagline">一句话简介</label>' +
        '<input class="text-input" id="modal-tagline" maxlength="80" value="' + esc(m.account_tagline || '') + '">' +
        '<label class="field-label" for="modal-title">看板标题</label>' +
        '<input class="text-input" id="modal-title" maxlength="60" value="' + esc(m.report_title || '') + '">' +
        '<div class="modal-actions">' +
          '<button class="btn btn-ghost" data-modal-cancel>取消</button>' +
          '<button class="btn btn-primary" id="modal-save-settings">保存并更新看板</button>' +
        '</div>' +
      '</div>' +
    '</div>';
  $('[data-modal-cancel]', root).addEventListener('click', () => closeModal(false));
  $('[data-modal-backdrop]', root).addEventListener('click', e => { if (e.target === e.currentTarget) closeModal(false); });
  const btn = $('#modal-save-settings', root);
  btn.addEventListener('click', async () => {
    const payload = {
      account_name: $('#modal-account', root).value.trim(),
      account_tagline: $('#modal-tagline', root).value.trim(),
      report_title: $('#modal-title', root).value.trim(),
    };
    if (!payload.account_name) { toast('公众号名称不能为空', 'error'); return; }
    setButtonBusy(btn, true, '保存中…');
    try {
      const res = await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) });
      Object.assign(state.meta, res.data);
      closeModal(true);
      toast('设置已保存，HTML 看板已同步更新');
      await loadExports();
      await loadOverview();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      if ($('#modal-root').innerHTML) setButtonBusy(btn, false);
    }
  });
}

/* --------------------------------------------------------------------------
   图表与迷你图形
   -------------------------------------------------------------------------- */
function disposeChart(key) {
  if (state.charts[key]) {
    try { state.charts[key].dispose(); } catch (e) { /* ignore */ }
    delete state.charts[key];
  }
}
function disposeCharts(keys) { keys.forEach(disposeChart); }
function mountChart(key, elId, option) {
  const dom = document.getElementById(elId);
  if (!dom) return null;
  disposeChart(key);
  const chart = echarts.init(dom);
  chart.setOption(option);
  state.charts[key] = chart;
  return chart;
}
function resizeCharts() {
  Object.keys(state.charts).forEach(k => { try { state.charts[k].resize(); } catch (e) { /* ignore */ } });
}
function chartBase() {
  return {
    textStyle: { fontFamily: '"PingFang SC","Microsoft YaHei",sans-serif', color: '#33453c' },
    tooltip: { trigger: 'axis', backgroundColor: '#17231d', borderWidth: 0, textStyle: { color: '#fffdf8', fontSize: 12 }, padding: [9, 12], confine: true },
    grid: { left: 6, right: 12, top: 34, bottom: 4, containLabel: true },
  };
}
function emptyChart(elId, text, icon) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.innerHTML = '<div class="chart-empty"><svg class="ic"><use href="#' + (icon || 'i-chart') + '"></use></svg><span>' + esc(text) + '</span></div>';
}

function sparklineSvg(values, opts) {
  const o = opts || {};
  const color = o.color || '#1f4d3f';
  const w = 90, h = 44, pad = 4;
  const v = (values && values.length) ? values.map(x => Number(x) || 0) : [0, 0];
  const max = Math.max.apply(null, v.concat([1]));
  const min = Math.min.apply(null, v.concat([0]));
  if (o.type === 'bar') {
    const gap = (w - 2 * pad) / v.length;
    const bw = Math.max(2, gap * 0.52);
    let bars = '';
    v.forEach((x, i) => {
      const hh = Math.max(2, (x / max) * (h - 2 * pad));
      const xpos = pad + i * gap + (gap - bw) / 2;
      bars += '<rect x="' + xpos.toFixed(1) + '" y="' + (h - pad - hh).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + hh.toFixed(1) + '" rx="' + Math.min(2, bw / 2).toFixed(1) + '" fill="' + color + '" opacity="' + (0.3 + 0.6 * (v.length > 1 ? i / (v.length - 1) : 1)).toFixed(2) + '"></rect>';
    });
    return '<svg viewBox="0 0 90 44" aria-hidden="true">' + bars + '</svg>';
  }
  const denom = Math.max(1, v.length - 1);
  const pts = v.map((x, i) => [pad + (i / denom) * (w - 2 * pad), h - pad - ((x - min) / Math.max(1, max - min)) * (h - 2 * pad)]);
  let d = 'M' + pts[0][0].toFixed(1) + ',' + pts[0][1].toFixed(1);
  for (let i = 1; i < pts.length; i++) {
    const p = pts[i - 1], c = pts[i], mx = (p[0] + c[0]) / 2;
    d += ' C' + mx.toFixed(1) + ',' + p[1].toFixed(1) + ' ' + mx.toFixed(1) + ',' + c[1].toFixed(1) + ' ' + c[0].toFixed(1) + ',' + c[1].toFixed(1);
  }
  const last = pts[pts.length - 1];
  const area = d + ' L' + last[0].toFixed(1) + ',' + (h - pad) + ' L' + pts[0][0].toFixed(1) + ',' + (h - pad) + ' Z';
  return '<svg viewBox="0 0 90 44" aria-hidden="true"><path d="' + area + '" fill="' + color + '" opacity=".12"></path><path d="' + d + '" fill="none" stroke="' + color + '" stroke-width="1.8" stroke-linecap="round"></path><circle cx="' + last[0].toFixed(1) + '" cy="' + last[1].toFixed(1) + '" r="2.3" fill="' + color + '"></circle></svg>';
}
function ringSvg(ratio, color) {
  const r = 15.5, c = 2 * Math.PI * r, clamped = Math.max(0, Math.min(1, Number(ratio) || 0));
  return '<svg viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="' + r + '" fill="none" stroke="#ece7dc" stroke-width="5"></circle><circle cx="22" cy="22" r="' + r + '" fill="none" stroke="' + color + '" stroke-width="5" stroke-linecap="round" stroke-dasharray="' + c.toFixed(1) + '" stroke-dashoffset="' + (c * (1 - clamped)).toFixed(1) + '" transform="rotate(-90 22 22)"></circle></svg>';
}

/* --------------------------------------------------------------------------
   数据加载与全局 UI
   -------------------------------------------------------------------------- */
function updateRangeButtons() {
  $$('#global-range button').forEach(b => b.classList.toggle('active', Number(b.dataset.days) === state.days));
}
function updateChrome() {
  const m = state.meta || {};
  const name = m.account_name || '我的公众号';
  $('#account-name').textContent = name;
  $('#account-avatar').textContent = name.trim().slice(0, 1) || '公';
  $('#account-tagline').textContent = m.account_tagline || '内容与数据工作台';
  const src = m.data_source || 'none';
  const map = { live: ['实时数据', 'live'], demo: ['演示数据', 'demo'], none: ['等待同步', 'none'] };
  const info = map[src] || map.none;
  $('#source-label').textContent = info[0];
  $('#source-dot').className = 'dot ' + info[1];
  const counts = state.counts || {};
  $('#nav-art-count').textContent = fmt(counts.articles || 0);
  $('#side-sync-time').textContent = m.last_sync_at ? shortDate(m.last_sync_at) : '尚未同步';
  $('#side-sync-meta').textContent = (counts.articles ? fmt(counts.articles) + ' 篇内容 · ' + fmt(counts.article_stats || 0) + ' 条统计' : '还没有数据，去「数据采集」开始');
  document.title = name + ' · 观澜工作台';
  const savingInputs = ['#set-account', '#set-tagline', '#set-title'];
  if (document.activeElement && savingInputs.includes('#' + document.activeElement.id)) { /* 不覆盖正在编辑的输入框 */ }
  else {
    if ($('#set-account')) $('#set-account').value = m.account_name || '';
    if ($('#set-tagline')) $('#set-tagline').value = m.account_tagline || '';
    if ($('#set-title')) $('#set-title').value = m.report_title || '';
  }
}
async function loadOverview() {
  const res = await api('/api/overview?days=' + state.days);
  const d = res.data;
  state.overview = d;
  state.meta = Object.assign({}, state.meta, d.meta || {});
  state.counts = d.counts || state.counts;
  if (d.session) state.session = d.session;
  if (d.exports) state.exports = d.exports;
  updateChrome();
  if (state.view === 'overview') renderOverview();
  if (state.view === 'collect') renderCollect();
  if (state.view === 'exports') renderExportsInfoOnly();
}
async function loadSession() {
  try {
    const res = await api('/api/session/status');
    state.session = res.data;
  } catch (e) { state.session = { connected: false }; }
  updateSessionUI();
}
async function loadExports() {
  try {
    const res = await api('/api/exports');
    state.exports = res.data;
  } catch (e) { /* keep previous */ }
  if (state.view === 'exports') renderExports();
}

/* --------------------------------------------------------------------------
   视图切换
   -------------------------------------------------------------------------- */
function setView(view, force) {
  if (!VIEW_META[view]) return;
  state.view = view;
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  $$('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + view));
  const meta = VIEW_META[view];
  $('#page-eyebrow').textContent = meta.eyebrow;
  $('#page-title').textContent = meta.title;
  $('#global-range').classList.toggle('hidden', !(view === 'overview' || view === 'articles'));
  $('#btn-export-quick').classList.toggle('hidden', view === 'exports');
  if (view === 'overview' && state.overview) {
    setTimeout(renderOverview, 20);
  } else if (view === 'articles') {
    const key = articlesKey();
    if (!state.articles || state.articlesKey !== key) loadArticles(); else renderArticles();
  } else if (view === 'collect') {
    renderCollect();
  } else if (view === 'studio') {
    renderStudio();
  } else if (view === 'exports') {
    renderExports();
    loadExports().then(() => { if (state.view === 'exports') renderExports(); });
  }
  window.scrollTo(0, 0);
  setTimeout(resizeCharts, 80);
}

/* --------------------------------------------------------------------------
   总览
   -------------------------------------------------------------------------- */
function deltaBadge(v) {
  if (v === null || v === undefined || isNaN(Number(v))) return '<span class="delta flat">— 无上期对比</span>';
  const n = Number(v);
  const dir = n > 0.05 ? 'up' : (n < -0.05 ? 'down' : 'flat');
  const arrow = n > 0.05 ? '↑' : (n < -0.05 ? '↓' : '→');
  return '<span class="delta ' + dir + '">' + arrow + ' ' + Math.abs(n).toFixed(1) + '%</span>';
}
function renderOverview() {
  const d = state.overview;
  if (!d) return;
  const k = d.kpis || {};
  const c = d.compare || {};
  const f = k.followers || {};
  const trend = d.trend || [];
  const followers = d.followers || [];
  const last14 = trend.slice(-14);
  const fanVals = followers.slice(-14).map(x => x.cumulate_user);

  const kpis = [
    {
      cls: 'acc-pine', icon: 'i-file', label: '已发表内容', value: fmt(k.articles), unit: '篇',
      visual: sparklineSvg(last14.map(x => x.articles), { type: 'bar', color: '#1f4d3f' }),
      foot: deltaBadge(c.count) + '<span>较上期</span><span>原创 ' + fmt(k.original_count) + ' 篇 · 原创率 ' + pct(k.original_rate, 0) + '</span>'
    },
    {
      cls: 'acc-coral', icon: 'i-eye', label: '累计阅读人数', value: fmtCompact(k.reads_total), unit: 'UV',
      visual: sparklineSvg(last14.map(x => x.reads), { type: 'line', color: '#dd5837' }),
      foot: deltaBadge(c.reads) + '<span>较上期</span><span>覆盖 ' + fmt(k.articles_with_stats) + ' 篇有统计内容</span>'
    },
    {
      cls: 'acc-gold', icon: 'i-spark', label: '互动率', value: pct(k.engagement_rate, 2), unit: '',
      visual: ringSvg((k.engagement_rate || 0) / 0.2, '#c9973f'),
      foot: '<span>分享 ' + fmt(k.shares) + '</span><span>在看 ' + fmt(k.wow) + '</span><span>点赞 ' + fmt(k.likes) + '</span><span>留言 ' + fmt(k.comments) + '</span>'
    },
    {
      cls: 'acc-blue', icon: 'i-wifi', label: '粉丝净增', value: (f.net === null || f.net === undefined) ? '—' : signed(f.net), unit: f.net === null || f.net === undefined ? '' : '人',
      visual: fanVals.length ? sparklineSvg(fanVals, { type: 'line', color: '#3d6b7d' }) : '',
      foot: (f.pct !== null && f.pct !== undefined ? deltaBadge(f.pct) : '') + '<span>当前累计 ' + fmt(f.current) + ' 人</span>'
    }
  ];
  $('#ov-kpis').innerHTML = kpis.map(x =>
    '<div class="kpi-card ' + x.cls + '">' +
      '<div class="kpi-head"><span class="kpi-label">' + x.label + '</span><span class="kpi-icon"><svg class="ic"><use href="#' + x.icon + '"></use></svg></span></div>' +
      '<div class="kpi-main"><div class="kpi-value">' + x.value + (x.unit ? '<small>' + x.unit + '</small>' : '') + '</div><div class="kpi-visual">' + x.visual + '</div></div>' +
      '<div class="kpi-foot">' + x.foot + '</div>' +
    '</div>'
  ).join('');

  const q = [
    ['篇均阅读', fmt(k.avg_reads) + ' UV'],
    ['阅读中位数', fmt(k.median_reads) + ' UV'],
    ['完读率中位', pct(k.finish_median, 1)],
    ['送达阅读率中位', pct(k.read_rate_median, 1)],
    ['周均发文', (k.publish_per_week === undefined ? '—' : Number(k.publish_per_week).toFixed(1)) + ' 篇'],
    ['统计覆盖率', pct(k.coverage, 0)],
  ];
  $('#ov-quality').innerHTML = q.map(x => '<div class="q-cell"><span>' + x[0] + '</span><b>' + x[1] + '</b></div>').join('');

  const insStyles = [
    ['var(--coral)', 'var(--coral-soft)', 'i-eye'],
    ['var(--pine)', 'var(--pine-soft)', 'i-spark'],
    ['var(--gold)', 'var(--gold-soft)', 'i-calendar'],
  ];
  const insights = d.insights || [];
  $('#ov-insights').innerHTML = insights.map((x, i) => {
    const st = insStyles[i % insStyles.length];
    return '<div class="insight-card" style="--ins:' + st[0] + ';--ins-soft:' + st[1] + '">' +
      '<div class="insight-ico"><svg class="ic"><use href="#' + st[2] + '"></use></svg></div>' +
      '<div class="insight-body"><div class="kicker">' + esc(x.kicker) + '</div><h4>' + esc(x.title) + '</h4><p>' + esc(x.text) + '</p></div>' +
    '</div>';
  }).join('') || '<div class="insight-card"><div class="insight-body"><h4>暂无足够数据生成洞察</h4><p>同步更多内容后，这里会自动给出阅读结构、标签与更新节奏方面的提示。</p></div></div>';

  const rangeLabel = state.days === 0 ? '全部数据' : '近 ' + state.days + ' 天';
  $('#ov-range-note').textContent = rangeLabel;
  $('#ov-trend-sub').textContent = d.trend_fallback ? '按文章发布日汇总的阅读人数（未取得渠道趋势时的回退口径）' : '每日阅读人数（UV）与发文篇数';
  $('#ov-fans-delta').textContent = (f.pct !== null && f.pct !== undefined) ? '区间 ' + (f.pct >= 0 ? '+' : '') + f.pct.toFixed(1) + '%' : '累计关注人数';

  renderOverviewCharts(d);
  renderOverviewTop(d);
  renderOverviewTags(d);
  renderChannelLegend(d);
}

function renderOverviewCharts(d) {
  const trend = d.trend || [];
  const dates = trend.map(x => (x.date || '').slice(5));
  // 趋势
  if (!trend.length) {
    disposeChart('ov-trend'); emptyChart('chart-trend', '暂无趋势数据');
  } else {
    const opt = chartBase();
    opt.legend = { top: 0, right: 0, itemWidth: 10, itemHeight: 10, itemGap: 14, icon: 'roundRect', textStyle: { fontSize: 11, color: '#7d857d' }, data: ['阅读人数', '发文篇数'] };
    opt.grid = { left: 4, right: 10, top: 36, bottom: 4, containLabel: true };
    opt.xAxis = { type: 'category', data: dates, boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: '#e6e0d4' } }, axisLabel: { color: '#969c94', fontSize: 10, interval: Math.max(0, Math.floor(dates.length / 6) - 1), hideOverlap: true } };
    opt.yAxis = [
      { type: 'value', name: '阅读人数', nameTextStyle: { color: '#a2a79f', fontSize: 10, padding: [0, 0, 0, -24] }, splitLine: { lineStyle: { type: 'dashed', color: '#ece7dd' } }, axisLabel: { color: '#969c94', fontSize: 10, formatter: v => v >= 10000 ? (v / 10000).toFixed(1).replace(/\.0$/, '') + 'w' : v } },
      { type: 'value', splitLine: { show: false }, splitNumber: 2, axisTick: { show: false }, axisLabel: { color: '#b3a999', fontSize: 9.5, formatter: v => Number.isInteger(v) ? v : '' }, max: value => Math.max(2, Math.ceil((value.max || 1) * 1.9)) }
    ];
    opt.series = [
      { name: '发文篇数', type: 'bar', yAxisIndex: 1, data: trend.map(x => x.articles), barMaxWidth: 5, itemStyle: { color: '#dd5837', borderRadius: [2, 2, 0, 0], opacity: 0.5 }, z: 1 },
      { name: '阅读人数', type: 'line', data: trend.map(x => x.reads), smooth: 0.35, showSymbol: false, symbol: 'circle', symbolSize: 6, lineStyle: { width: 2.5, color: '#1f4d3f' }, itemStyle: { color: '#1f4d3f' }, areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(31,77,63,.24)' }, { offset: 1, color: 'rgba(31,77,63,.015)' }]) }, z: 3 }
    ];
    opt.tooltip.formatter = function (params) {
      const row = trend[params[0].dataIndex];
      return '<b>' + esc(row.date) + '</b><br>阅读人数：' + fmt(row.reads) + ' UV<br>发文篇数：' + fmt(row.articles) + ' 篇';
    };
    mountChart('ov-trend', 'chart-trend', opt);
  }

  // 粉丝
  const followers = d.followers || [];
  if (!followers.length) {
    disposeChart('ov-fans'); emptyChart('chart-fans', '暂无粉丝数据。同步时勾选「粉丝增长」，或到「数据采集」载入演示数据。', 'i-wifi');
  } else {
    const opt = chartBase();
    opt.grid = { left: 4, right: 12, top: 16, bottom: 4, containLabel: true };
    opt.xAxis = { type: 'category', data: followers.map(x => (x.date || '').slice(5)), boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: '#e6e0d4' } }, axisLabel: { color: '#969c94', fontSize: 10, interval: Math.max(0, Math.floor(followers.length / 4) - 1), hideOverlap: true } };
    opt.yAxis = { type: 'value', scale: true, splitLine: { lineStyle: { type: 'dashed', color: '#ece7dd' } }, axisLabel: { color: '#969c94', fontSize: 10, formatter: v => v >= 10000 ? (v / 10000).toFixed(1).replace(/\.0$/, '') + 'w' : v } };
    opt.series = [{ name: '累计粉丝', type: 'line', data: followers.map(x => x.cumulate_user), smooth: 0.3, showSymbol: false, symbolSize: 6, lineStyle: { width: 2.4, color: '#c9973f' }, itemStyle: { color: '#c9973f' }, areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(201,151,63,.32)' }, { offset: 1, color: 'rgba(201,151,63,.02)' }]) } }];
    opt.tooltip.formatter = function (params) {
      const row = followers[params[0].dataIndex];
      return '<b>' + esc(row.date) + '</b><br>累计粉丝：' + fmt(row.cumulate_user) + ' 人<br>当日净增：' + signed(row.netgain_user) + ' 人';
    };
    mountChart('ov-fans', 'chart-fans', opt);
  }

  // 渠道
  const channels = d.channels || [];
  if (!channels.length) {
    disposeChart('ov-channel'); emptyChart('chart-channel', '暂无渠道数据。同步时勾选「渠道趋势」，即可看到各传播渠道占比。');
  } else {
    const total = channels.reduce((s, x) => s + (x.reads || 0), 0) || 1;
    const opt = {
      color: CH_COLORS,
      tooltip: { trigger: 'item', backgroundColor: '#17231d', borderWidth: 0, textStyle: { color: '#fffdf8', fontSize: 12 }, padding: [9, 12], formatter: p => '<b>' + esc(p.name) + '</b><br>阅读人数：' + fmt(p.value) + '<br>占比：' + p.percent.toFixed(1) + '%' },
      title: { text: fmtCompact(total), subtext: '渠道阅读', left: 'center', top: '35%', textAlign: 'center', textStyle: { fontFamily: '"Noto Serif SC","Songti SC",serif', fontSize: 22, fontWeight: 700, color: '#17231d' }, subtextStyle: { fontSize: 10, color: '#9aa198' } },
      series: [{
        type: 'pie', radius: ['50%', '74%'], center: ['50%', '46%'], avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fffdf8', borderWidth: 3, borderRadius: 4 },
        label: { show: false }, labelLine: { show: false },
        emphasis: { scale: true, scaleSize: 4, label: { show: true, formatter: '{b}\n{d}%', fontFamily: '"Noto Serif SC","Songti SC",serif', fontSize: 14, fontWeight: 700, color: '#17231d', lineHeight: 20 } },
        data: channels.map(x => ({ name: x.channel, value: x.reads }))
      }]
    };
    mountChart('ov-channel', 'chart-channel', opt);
  }

  // 散点
  const pts = (d.scatter || []).map(x => [x.finish, x.reads, x.title, x.publish_date, x.interactions, (x.tag || '未分类'), x.msgid]);
  if (!pts.length) {
    disposeChart('ov-scatter'); emptyChart('chart-scatter', '暂无同时具备阅读人数与完读率的数据。当日新发内容 T+1 出数后会自动出现。');
  } else {
    const readsArr = pts.map(x => x[1]).sort((a, b) => a - b);
    const finArr = pts.map(x => x[0]).sort((a, b) => a - b);
    const medR = readsArr[Math.floor(readsArr.length / 2)];
    const medF = finArr[Math.floor(finArr.length / 2)];
    const maxI = Math.max.apply(null, pts.map(x => x[4] || 1).concat([1]));
    const opt = chartBase();
    opt.grid = { left: 4, right: 20, top: 24, bottom: 22, containLabel: true };
    opt.tooltip = { trigger: 'item', backgroundColor: '#17231d', borderWidth: 0, textStyle: { color: '#fffdf8', fontSize: 12 }, confine: true, padding: [9, 12], formatter: p => '<b style="display:inline-block;max-width:230px;white-space:normal">' + esc(p.value[2]) + '</b><br>' + p.value[3] + ' · ' + esc(p.value[5]) + '<br>阅读人数：' + fmt(p.value[1]) + ' UV<br>完读率：' + pct(p.value[0], 1) + '<br>互动数：' + fmt(p.value[4]) };
    opt.xAxis = { type: 'value', name: '完读率', nameLocation: 'middle', nameGap: 24, nameTextStyle: { color: '#a2a79f', fontSize: 10 }, axisLabel: { color: '#969c94', fontSize: 10, formatter: v => Math.round(v * 100) + '%' }, splitLine: { lineStyle: { type: 'dashed', color: '#ece7dd' } }, axisLine: { show: false } };
    opt.yAxis = { type: 'value', name: '阅读人数', nameTextStyle: { color: '#a2a79f', fontSize: 10 }, axisLabel: { color: '#969c94', fontSize: 10, formatter: v => v >= 10000 ? (v / 10000).toFixed(1).replace(/\.0$/, '') + 'w' : v }, splitLine: { lineStyle: { type: 'dashed', color: '#ece7dd' } }, axisLine: { show: false } };
    opt.series = [{
      type: 'scatter', data: pts, symbolSize: d => 8 + Math.sqrt((d[4] || 0) / maxI) * 16,
      itemStyle: { color: '#1f4d3f', opacity: 0.74, borderColor: '#fffdf8', borderWidth: 1 },
      emphasis: { itemStyle: { color: '#dd5837', opacity: 1, borderColor: '#fff' }, scale: 1.25 },
      markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: '#c9973f', width: 1, opacity: 0.85 }, label: { show: false }, data: [{ yAxis: medR }, { xAxis: medF }] }
    }];
    const chart = mountChart('ov-scatter', 'chart-scatter', opt);
    if (chart) {
      chart.off('click');
      chart.on('click', p => { if (p && p.value && p.value[6]) openArticleDrawer(p.value[6]); });
    }
  }
}
function renderChannelLegend(d) {
  const channels = d.channels || [];
  const total = channels.reduce((s, x) => s + (x.reads || 0), 0) || 1;
  $('#ov-channel-legend').innerHTML = channels.length ? channels.map((x, i) =>
    '<span class="cl-item"><i class="cl-dot" style="background:' + CH_COLORS[i % CH_COLORS.length] + '"></i>' + esc(x.channel) + ' <b>' + (x.reads / total * 100).toFixed(0) + '%</b></span>'
  ).join('') : '';
}
function renderOverviewTags(d) {
  const tags = (d.tag_performance || []).slice().sort((a, b) => b.reads_median - a.reads_median).slice(0, 7);
  if (!tags.length) {
    $('#ov-tags').innerHTML = '<div class="chart-empty" style="height:180px"><svg class="ic"><use href="#i-file"></use></svg><span>暂无标签数据</span></div>';
    return;
  }
  const max = Math.max.apply(null, tags.map(x => x.reads_median || 0).concat([1]));
  $('#ov-tags').innerHTML = tags.map(x =>
    '<div class="tag-row"><div class="tag-name" title="' + esc(x.tag) + '">' + esc(x.tag) + '<em>' + x.count + '篇</em></div>' +
    '<div class="tag-track"><i style="width:' + Math.max(5, x.reads_median / max * 100).toFixed(1) + '%"></i></div>' +
    '<div class="tag-val">' + fmt(x.reads_median) + '</div></div>'
  ).join('') + '<div class="tag-foot">数值为阅读人数中位数；可在「内容库」点击文章修改标签。</div>';
}
function renderOverviewTop(d) {
  const list = d.top_articles || [];
  if (!list.length) {
    $('#ov-top').innerHTML = '<div class="chart-empty" style="height:160px;grid-column:1/-1"><svg class="ic"><use href="#i-file"></use></svg><span>当前范围内暂无已发表内容</span></div>';
    return;
  }
  const max = Math.max.apply(null, list.map(x => x.reads || 0).concat([1]));
  $('#ov-top').innerHTML = list.slice(0, 6).map((x, i) => {
    const tag = (x.tags && x.tags[0]) ? '<span class="pill">' + esc(x.tags[0]) + '</span>' : '<span class="pill gray">未分类</span>';
    return '<button class="top-card" data-article="' + esc(x.msgid) + '">' +
      '<div class="top-card-top"><div class="top-rank">' + String(i + 1).padStart(2, '0') + '</div><div class="top-reads">' + fmt(x.reads) + '<small>阅读人数 UV</small></div></div>' +
      '<div class="top-title">' + esc(x.title) + '</div>' +
      '<div class="top-meta">' + tag + '<span>' + esc(x.publish_date) + '</span><span>完读 ' + pct(x.finish_read_rate, 0) + '</span></div>' +
      '<div class="top-bar"><i style="width:' + Math.max(5, x.reads / max * 100).toFixed(1) + '%"></i></div>' +
    '</button>';
  }).join('');
}

/* --------------------------------------------------------------------------
   内容库
   -------------------------------------------------------------------------- */
function articlesKey() {
  const a = state.art;
  return [state.days, a.q, a.tag, a.original, a.year, a.month, a.day, a.sort, a.page, a.page_size].join('|');
}
function artDateActive() {
  const a = state.art;
  return !!(a.year || a.month || a.day);
}
function artDateText() {
  const a = state.art;
  return (a.year ? a.year + '年' : '') + (a.month ? Number(a.month) + '月' : '') + (a.day ? Number(a.day) + '日' : '');
}
function daysInMonth(year, month) {
  if (!month) return 31;
  if (!year) return month === 2 ? 29 : ([4, 6, 9, 11].includes(month) ? 30 : 31);
  return new Date(year, month, 0).getDate();
}
function clampArtDay() {
  const a = state.art;
  if (!a.day) return;
  if (!a.month) { a.day = ''; return; }
  if (Number(a.day) > daysInMonth(Number(a.year) || 0, Number(a.month) || 0)) a.day = '';
}
function renderArtDateControls(data) {
  const a = state.art;
  clampArtDay();
  const years = (data.date_years || []).slice();
  if (a.year && !years.includes(Number(a.year))) years.unshift(Number(a.year));
  years.sort((x, y) => y - x);
  const yearSel = $('#art-year');
  yearSel.innerHTML = '<option value="">全部年份</option>' + years.map(y => '<option value="' + y + '">' + y + ' 年</option>').join('');
  yearSel.value = a.year || '';

  const monthSel = $('#art-month');
  let monthsHtml = '<option value="">全部月份</option>';
  for (let m = 1; m <= 12; m++) monthsHtml += '<option value="' + m + '">' + m + ' 月</option>';
  monthSel.innerHTML = monthsHtml;
  monthSel.value = a.month || '';

  const daySel = $('#art-day');
  const maxDay = daysInMonth(Number(a.year) || 0, Number(a.month) || 0);
  let daysHtml = '<option value="">全部日期</option>';
  if (a.month) for (let d = 1; d <= maxDay; d++) daysHtml += '<option value="' + d + '">' + d + ' 日</option>';
  daySel.innerHTML = daysHtml;
  daySel.disabled = !a.month;
  daySel.title = a.month ? '按日期筛选' : '请先选择月份';
  daySel.value = a.day || '';

  yearSel.classList.toggle('is-active', !!a.year);
  monthSel.classList.toggle('is-active', !!a.month);
  daySel.classList.toggle('is-active', !!a.day);
  $('#art-date-clear').classList.toggle('hidden', !artDateActive());
  $('#art-date-hint').innerHTML = artDateActive()
    ? '已选 <b>' + esc(artDateText()) + '</b> · 不受顶部时间范围影响'
    : '选年份或月份缩小范围，再按日精确定位';
}
async function loadArticles() {
  const a = state.art;
  const params = new URLSearchParams({
    days: state.days, q: a.q, tag: a.tag, original: a.original,
    year: a.year, month: a.month, day: a.day,
    sort: a.sort, page: a.page, page_size: a.page_size,
  });
  const seq = ++state.artSeq;
  state.articlesKey = articlesKey();
  try {
    const res = await api('/api/articles?' + params.toString());
    if (seq !== state.artSeq) return;
    state.articles = res.data;
    if (res.data.page !== state.art.page) state.art.page = res.data.page;
    renderArticles();
  } catch (e) {
    if (seq !== state.artSeq) return;
    toast(e.message, 'error');
  }
}
function renderArticles() {
  const data = state.articles;
  if (!data) return;
  // 标签下拉
  const sel = $('#art-tag');
  const tags = (data.all_tags || []).slice();
  if (state.art.tag && !tags.includes(state.art.tag)) tags.unshift(state.art.tag);
  sel.innerHTML = '<option value="">全部标签</option>' + tags.map(t => '<option value="' + esc(t) + '">' + esc(t) + '</option>').join('');
  sel.value = state.art.tag || '';
  // 筛选态
  $$('#art-original button').forEach(b => b.classList.toggle('active', b.dataset.v === state.art.original));
  $('#art-sort').value = state.art.sort;
  if (document.activeElement !== $('#art-search')) $('#art-search').value = state.art.q || '';
  renderArtDateControls(data);

  const total = data.total || 0;
  const pages = data.pages || 1;
  const page = data.page || 1;
  const startIdx = total ? (page - 1) * data.page_size + 1 : 0;
  const endIdx = Math.min(total, page * data.page_size);
  const filterDesc = [];
  if (state.art.q) filterDesc.push('关键词「' + state.art.q + '」');
  if (state.art.tag) filterDesc.push('标签「' + state.art.tag + '」');
  if (state.art.original === '1') filterDesc.push('仅原创');
  if (state.art.original === '0') filterDesc.push('仅转载');
  if (artDateActive()) filterDesc.push('发表日期 ' + artDateText());
  $('#art-result-meta').innerHTML = '<span>共 <b>' + fmt(total) + '</b> 篇内容' + (filterDesc.length ? ' · ' + esc(filterDesc.join(' · ')) : '') + ' · 按' + SORT_LABEL[state.art.sort] + '排序</span><span>' + (total ? '显示第 ' + startIdx + '–' + endIdx + ' 条' : '') + '</span>';

  const tbody = $('#art-tbody');
  if (!data.items || !data.items.length) {
    tbody.innerHTML = '<tr><td colspan="8"><div class="table-empty"><svg class="ic"><use href="#i-search"></use></svg><b>没有找到匹配的内容</b><span>试试更换关键词、标签或发表日期。</span></div></td></tr>';
  } else {
    tbody.innerHTML = data.items.map(a => {
      const tone = toneFor(a);
      const first = (a.title || '文').trim().slice(0, 1);
      const coverImg = (a.cover && state.meta.data_source === 'live') ? '<img src="' + esc(a.cover) + '" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">' : '';
      const tagsHtml = (a.tags && a.tags.length) ? a.tags.slice(0, 3).map(t => '<span class="pill">' + esc(t) + '</span>').join('') : '<span class="pill gray">未分类</span>';
      const finish = (a.finish_read_rate !== null && a.finish_read_rate !== undefined)
        ? '<div class="mini-progress"><i style="width:' + Math.min(100, Math.max(0, a.finish_read_rate * 100)).toFixed(0) + '%"></i></div><div class="mini-val">' + pct(a.finish_read_rate, 1) + '</div>'
        : '<span class="reads-none">暂无统计</span>';
      const reads = (a.reads !== null && a.reads !== undefined) ? '<span class="reads-num">' + fmt(a.reads) + '</span>' : '<span class="reads-none">—</span>';
      const time = (a.publish_datetime || '').slice(11, 16);
      return '<tr data-msgid="' + esc(a.msgid) + '">' +
        '<td><div class="art-cell"><div class="art-cover tone-' + tone + '">' + coverImg + '<span>' + esc(first) + '</span></div><div class="art-text"><div class="art-title" title="' + esc(a.title) + '">' + esc(a.title) + '</div><div class="art-digest" title="' + esc(a.digest) + '">' + (a.digest ? esc(a.digest) : '暂无摘要') + '</div></div></div></td>' +
        '<td><div class="art-date">' + esc(a.publish_date || '—') + '<small>' + esc(time || '') + (a.is_original ? ' · 原创' : '') + '</small></div></td>' +
        '<td class="tag-cell">' + tagsHtml + '</td>' +
        '<td class="num">' + reads + '</td>' +
        '<td>' + finish + '</td>' +
        '<td class="num">' + fmt(a.share) + '</td>' +
        '<td class="num">' + pct(a.interaction_rate, 2) + '</td>' +
        '<td><span class="row-arrow"><svg class="ic"><use href="#i-chev-r"></use></svg></span></td>' +
      '</tr>';
    }).join('');
  }

  // 分页
  const pag = $('#art-pagination');
  if (!total) {
    pag.innerHTML = '';
    return;
  }
  let nums = [];
  const addPage = n => { if (!nums.includes(n) && n >= 1 && n <= pages) nums.push(n); };
  addPage(1); for (let n = page - 1; n <= page + 1; n++) addPage(n); addPage(pages);
  nums.sort((a, b) => a - b);
  let btns = '<button data-page="' + (page - 1) + '" ' + (page <= 1 ? 'disabled' : '') + ' aria-label="上一页"><svg class="ic"><use href="#i-chev-l"></use></svg></button>';
  let prev = 0;
  nums.forEach(n => {
    if (prev && n - prev > 1) btns += '<button disabled>…</button>';
    btns += '<button data-page="' + n + '" class="' + (n === page ? 'active' : '') + '">' + n + '</button>';
    prev = n;
  });
  btns += '<button data-page="' + (page + 1) + '" ' + (page >= pages ? 'disabled' : '') + ' aria-label="下一页"><svg class="ic"><use href="#i-chev-r"></use></svg></button>';
  pag.innerHTML = '<span>第 ' + page + ' / ' + pages + ' 页</span><div class="page-btns">' + btns + '</div>';
}

/* --------------------------------------------------------------------------
   文章详情抽屉
   -------------------------------------------------------------------------- */
function drawerMetric(label, value) {
  return '<div class="m-tile"><span>' + label + '</span><b>' + value + '</b></div>';
}
function renderDrawer() {
  const dr = state.drawer;
  if (!dr) { $('#drawer-root').innerHTML = ''; document.body.style.overflow = ''; return; }
  const a = dr.item;
  const isDemo = state.meta.data_source === 'demo' || !a.link || a.link.includes('/demo_');
  const linkBtn = isDemo
    ? '<button class="btn btn-ghost btn-sm" disabled title="演示数据不含真实原文链接"><svg class="ic"><use href="#i-external"></use></svg><span>演示数据无原文</span></button>'
    : '<a class="btn btn-primary btn-sm" href="' + esc(a.link) + '" target="_blank" rel="noopener"><svg class="ic"><use href="#i-external"></use></svg><span>打开原文</span></a>';
  const orig = a.is_original ? '<span class="pill gold">原创</span>' : '<span class="pill gray">转载</span>';
  const tags = dr.tags.map(t => '<span class="edit-tag">' + esc(t) + '<button type="button" data-remove-tag="' + esc(t) + '" aria-label="移除标签 ' + esc(t) + '"><svg class="ic"><use href="#i-x"></use></svg></button></span>').join('');
  const finish = (a.finish_read_rate !== null && a.finish_read_rate !== undefined) ? Math.min(100, Math.max(0, a.finish_read_rate * 100)) : 0;
  $('#drawer-root').innerHTML =
    '<div class="drawer-backdrop" data-close-drawer></div>' +
    '<aside class="drawer" role="dialog" aria-modal="true" aria-label="文章详情">' +
      '<div class="drawer-head">' +
        '<div><div class="drawer-kicker">CONTENT DETAIL</div><h2>' + esc(a.title) + '</h2>' +
        '<div class="drawer-meta"><span>' + esc(a.publish_datetime || a.publish_date) + '</span>' + orig + (a.author ? '<span>作者 ' + esc(a.author) + '</span>' : '') + '<span>' + (a.tags[0] ? esc(a.tags[0]) : '未分类') + '</span></div></div>' +
        '<button class="drawer-close" type="button" data-close-drawer aria-label="关闭"><svg class="ic"><use href="#i-x"></use></svg></button>' +
      '</div>' +
      '<div class="drawer-body">' +
        '<div class="drawer-top-actions">' + linkBtn + '<button class="btn btn-ghost btn-sm" id="drawer-copy-title"><svg class="ic"><use href="#i-copy"></use></svg><span>复制标题</span></button></div>' +
        '<div class="metric-tiles">' +
          drawerMetric('阅读人数 UV', fmt(a.reads)) +
          drawerMetric('完读率', pct(a.finish_read_rate, 1)) +
          drawerMetric('分享人数', fmt(a.share)) +
          drawerMetric('互动率', pct(a.interaction_rate, 2)) +
          drawerMetric('在看数', fmt(a.wow)) +
          drawerMetric('点赞数', fmt(a.likes)) +
          drawerMetric('留言数', fmt(a.comments)) +
          drawerMetric('送达阅读率', pct(a.read_rate, 1)) +
        '</div>' +
        '<div class="finish-block">' +
          '<div class="finish-top"><span>完读率</span><b>' + pct(a.finish_read_rate, 1) + '</b></div>' +
          '<div class="finish-track"><i style="width:' + finish.toFixed(1) + '%"></i></div>' +
          '<div class="finish-foot"><span>读完人数占阅读人数的比例</span><span>互动数 ' + fmt(a.interactions) + ' · 列表阅读数 ' + fmt(a.read_num) + '</span></div>' +
        '</div>' +
        '<div class="drawer-section">' +
          '<div class="section-label">文章标签 <small>最多 8 个，回车添加，点击 × 移除</small></div>' +
          '<div class="tag-editor" id="drawer-tag-editor">' + tags + '<input id="drawer-tag-input" maxlength="20" placeholder="' + (dr.tags.length >= 8 ? '已达 8 个上限' : '添加标签…') + '" ' + (dr.tags.length >= 8 ? 'disabled' : '') + '></div>' +
        '</div>' +
        '<div class="drawer-section">' +
          '<div class="section-label">运营备注 <small>只保存在本机，不影响公众号后台</small></div>' +
          '<textarea class="note-area" id="drawer-note" maxlength="2000" placeholder="记录这篇内容的表现原因、复用思路或待办…">' + esc(a.note || '') + '</textarea>' +
        '</div>' +
        '<div class="drawer-section">' +
          '<div class="section-label">摘要</div>' +
          '<p style="margin:0;font-size:12px;line-height:1.75;color:#667168">' + (a.digest ? esc(a.digest) : '暂无摘要') + '</p>' +
        '</div>' +
      '</div>' +
      '<div class="drawer-foot"><span class="drawer-msg" id="drawer-msg"></span><button class="btn btn-ghost btn-sm" type="button" data-close-drawer>关闭</button><button class="btn btn-primary btn-sm" type="button" id="drawer-save"><svg class="ic"><use href="#i-save"></use></svg><span>保存修改</span></button></div>' +
    '</aside>';
  document.body.style.overflow = 'hidden';
  setTimeout(() => { const inp = $('#drawer-tag-input'); if (inp) inp.focus(); }, 40);
}
function renderDrawerTags() {
  const dr = state.drawer;
  if (!dr) return;
  const editor = $('#drawer-tag-editor');
  if (!editor) return;
  const tags = dr.tags.map(t => '<span class="edit-tag">' + esc(t) + '<button type="button" data-remove-tag="' + esc(t) + '" aria-label="移除标签 ' + esc(t) + '"><svg class="ic"><use href="#i-x"></use></svg></button></span>').join('');
  editor.innerHTML = tags + '<input id="drawer-tag-input" maxlength="20" placeholder="' + (dr.tags.length >= 8 ? '已达 8 个上限' : '添加标签…') + '" ' + (dr.tags.length >= 8 ? 'disabled' : '') + '>';
  const inp = $('#drawer-tag-input');
  if (inp) inp.focus();
}
async function openArticleDrawer(msgid) {
  try {
    const res = await api('/api/articles/' + encodeURIComponent(msgid));
    state.drawer = { item: res.data, tags: (res.data.tags || []).slice() };
    renderDrawer();
  } catch (e) { toast(e.message, 'error'); }
}
function closeDrawer() {
  state.drawer = null;
  $('#drawer-root').innerHTML = '';
  if (!$('#modal-root').innerHTML) document.body.style.overflow = '';
}
function addDrawerTag() {
  const dr = state.drawer;
  const inp = $('#drawer-tag-input');
  if (!dr || !inp) return;
  const parts = inp.value.split(/[,，]/).map(s => s.trim().replace(/^#+/, '').slice(0, 20)).filter(Boolean);
  if (!parts.length) return;
  for (const t of parts) {
    if (dr.tags.includes(t)) continue;
    if (dr.tags.length >= 8) { toast('每篇文章最多添加 8 个标签', 'info'); break; }
    dr.tags.push(t);
  }
  renderDrawerTags();
}
async function saveDrawer() {
  const dr = state.drawer;
  if (!dr) return;
  const btn = $('#drawer-save');
  const msg = $('#drawer-msg');
  const note = ($('#drawer-note') && $('#drawer-note').value) || '';
  const pending = $('#drawer-tag-input');
  if (pending && pending.value.trim()) addDrawerTag();
  setButtonBusy(btn, true, '保存中…');
  if (msg) { msg.textContent = ''; }
  try {
    const res = await api('/api/articles/' + encodeURIComponent(dr.item.msgid) + '/meta', { method: 'PUT', body: JSON.stringify({ tags: dr.tags, note: note }) });
    dr.item.tags = res.data.tags.slice(); dr.tags = res.data.tags.slice(); dr.item.note = res.data.note;
    state.articlesKey = '';
    if (msg) { msg.style.color = '#1c6344'; msg.textContent = '已保存'; }
    toast('标签与备注已保存');
    // 标签会影响洞察与导出，后台刷新
    loadOverview().catch(() => {});
    api('/api/exports/build', { method: 'POST' }).then(r => { state.exports = r.data; }).catch(() => {});
    if (state.view === 'articles') loadArticles();
  } catch (e) {
    if (msg) { msg.style.color = '#b0462c'; msg.textContent = e.message; }
    toast(e.message, 'error');
  } finally {
    setButtonBusy(btn, false);
  }
}

/* --------------------------------------------------------------------------
   数据采集与会话
   -------------------------------------------------------------------------- */
function setConnTab(tab) {
  if (!['cdp', 'manual', 'demo'].includes(tab)) return;
  state.connTab = tab;
  $$('#conn-tabs button').forEach(b => b.classList.toggle('active', b.dataset.conn === tab));
  ['cdp', 'manual', 'demo'].forEach(t => { const el = $('#pane-' + t); if (el) el.classList.toggle('hidden', t !== tab); });
  updateSyncHint();
  const btn = $('#btn-start-sync');
  if (btn && !btn.dataset.origHtml) btn.querySelector('span').textContent = tab === 'demo' ? '载入演示数据并生成看板' : '开始同步';
}
function sessionCardHtml(s) {
  return '<div class="sess-head"><span class="sess-title"><i class="sess-dot"></i>' + (s.mode === 'cdp' ? '浏览器会话已连接' : '手动会话已连接') + '</span><button type="button" class="sess-disconnect" data-disconnect-session>断开连接</button></div>' +
    '<div class="sess-grid">' +
      '<div><span>来源</span><b>' + esc(s.browser || '—') + '</b></div>' +
      '<div><span>token</span><b>' + esc(s.token_masked || '—') + '</b></div>' +
      '<div><span>Cookie</span><b>' + fmt(s.cookie_count) + ' 项（仅驻留内存）</b></div>' +
      '<div><span>连接时间</span><b>' + esc((s.connected_at || '').slice(5)) + '</b></div>' +
      '<div><span>标签页</span><b>' + esc(s.tab_title || '—') + '</b></div>' +
      '<div><span>连通性</span><b>已通过校验</b></div>' +
    '</div>';
}
function updateSessionUI() {
  const s = state.session || { connected: false };
  const ready = !!s.connected;
  [['#cdp-session', ready], ['#manual-session', ready]].forEach(pair => {
    const el = $(pair[0]);
    if (!el) return;
    el.classList.toggle('show', pair[1]);
    if (pair[1]) el.innerHTML = sessionCardHtml(s);
  });
  const cdpBtn = $('#btn-connect-cdp');
  if (cdpBtn && !cdpBtn.dataset.origHtml) cdpBtn.innerHTML = '<svg class="ic"><use href="#i-wifi"></use></svg><span>' + (ready && s.mode === 'cdp' ? '重新连接 Chrome' : '检测并连接 Chrome') + '</span>';
  const manBtn = $('#btn-connect-manual');
  if (manBtn && !manBtn.dataset.origHtml) manBtn.innerHTML = '<svg class="ic"><use href="#i-check"></use></svg><span>' + (ready && s.mode === 'manual' ? '重新验证会话' : '验证并连接会话') + '</span>';
  updateSyncHint();
  updateSyncProgressUI();
}
function pad2(n) { return String(n).padStart(2, '0'); }
function defaultSyncDate(offsetDays) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return { y: String(d.getFullYear()), m: String(d.getMonth() + 1), d: String(d.getDate()) };
}
function clampSyncDate(which) {
  const p = state.syncOpts[which];
  if (!p) return;
  const max = daysInMonth(Number(p.y), Number(p.m));
  if (!p.d || Number(p.d) > max || Number(p.d) < 1) p.d = String(max);
}
function renderSyncDateRange() {
  const wrap = $('#sync-date-range');
  if (!wrap) return;
  const o = state.syncOpts;
  const curY = new Date().getFullYear();
  ['start', 'end'].forEach(which => {
    clampSyncDate(which);
    const p = o[which];
    const ySel = $('#sync-' + which + '-year');
    const mSel = $('#sync-' + which + '-month');
    const dSel = $('#sync-' + which + '-day');
    if (!ySel || !mSel || !dSel) return;
    let yh = '';
    for (let y = curY; y >= 2018; y--) yh += '<option value="' + y + '">' + y + ' 年</option>';
    ySel.innerHTML = yh;
    ySel.value = p.y;
    let mh = '';
    for (let m = 1; m <= 12; m++) mh += '<option value="' + m + '">' + m + ' 月</option>';
    mSel.innerHTML = mh;
    mSel.value = p.m;
    const max = daysInMonth(Number(p.y), Number(p.m));
    let dh = '';
    for (let d = 1; d <= max; d++) dh += '<option value="' + d + '">' + d + ' 日</option>';
    dSel.innerHTML = dh;
    dSel.value = p.d;
  });
  updateSyncRangeError();
}
function syncCustomRange() {
  const s = state.syncOpts.start, e = state.syncOpts.end;
  if (!s || !e || !s.y || !s.m || !s.d || !e.y || !e.m || !e.d) {
    return { ok: false, error: '请完整选择开始与结束日期的年、月、日。' };
  }
  const start = s.y + '-' + pad2(s.m) + '-' + pad2(s.d);
  const end = e.y + '-' + pad2(e.m) + '-' + pad2(e.d);
  if (start > end) return { ok: false, error: '开始日期不能晚于结束日期。' };
  const now = new Date();
  const today = now.getFullYear() + '-' + pad2(now.getMonth() + 1) + '-' + pad2(now.getDate());
  if (end > today) return { ok: false, error: '结束日期不能晚于今天。' };
  if (start < '2018-01-01') return { ok: false, error: '开始日期不能早于 2018 年 1 月 1 日。' };
  return { ok: true, start, end };
}
function syncRangeLabelHtml() {
  const o = state.syncOpts;
  if (o.days === 'custom') {
    const r = syncCustomRange();
    if (!r.ok) return '自选日期（待调整）';
    const fmt = d => { const p = d.split('-'); return p[0] + '年' + Number(p[1]) + '月' + Number(p[2]) + '日'; };
    const txt = r.start === r.end ? fmt(r.start) : fmt(r.start) + ' 至 ' + fmt(r.end);
    return '<b>' + esc(txt) + '</b>';
  }
  const label = o.days === 0 ? '全部历史' : '近 ' + o.days + ' 天';
  return '<b>' + label + '</b>';
}
function updateSyncRangeError() {
  const el = $('#sync-date-error');
  if (!el) return;
  let msg = '';
  if (state.syncOpts.days === 'custom') {
    const r = syncCustomRange();
    if (!r.ok) msg = r.error;
  }
  el.textContent = msg;
  el.classList.toggle('show', !!msg);
}
function updateSyncHint() {
  const el = $('#sync-hint');
  if (!el) return;
  const s = state.session || { connected: false };
  if (state.connTab === 'demo') {
    el.className = 'sync-mode-hint';
    el.innerHTML = '将重新生成演示数据并覆盖当前文章与统计，草稿保留。演示数据固定为近 6 个月，不按上方所选日期裁剪。';
  } else if (s.connected) {
    el.className = 'sync-mode-hint ready';
    const customRangeOk = state.syncOpts.days !== 'custom' || syncCustomRange().ok;
    el.innerHTML = '<b>' + esc(s.browser || '会话') + '</b> 已连接，将按约 1.0–1.5 秒 / 次的间隔采集，避免触发后台频率限制。采集范围：' + syncRangeLabelHtml() + '。' +
      (state.syncOpts.days === 'custom' && customRangeOk ? ' 只保留所选发表日期区间内的文章、统计、粉丝与渠道趋势。' : '');
  } else {
    el.className = 'sync-mode-hint warn';
    el.innerHTML = '尚未连接公众号后台会话。请先在左侧「Chrome 浏览器」完成连接，或改用「Cookie 手动」粘贴会话。';
  }
  updateSyncRangeError();
}
function renderCollect() {
  const d = state.overview || {};
  state.counts = d.counts || state.counts;
  state.meta = Object.assign({}, state.meta, d.meta || {});
  setConnTab(state.connTab);
  // 同步范围与选项
  $$('#sync-days button').forEach(b => b.classList.toggle('active', b.dataset.days === String(state.syncOpts.days)));
  const rangeWrap = $('#sync-date-range');
  if (rangeWrap) {
    const custom = state.syncOpts.days === 'custom';
    rangeWrap.classList.toggle('hidden', !custom);
    if (custom) renderSyncDateRange();
  }
  const og = $('#opt-growth'), ot = $('#opt-trend');
  if (og) og.checked = !!state.syncOpts.growth;
  if (ot) ot.checked = !!state.syncOpts.trend;
  updateSessionUI();
  // 仓库
  const c = state.counts || {};
  const src = state.meta.data_source || 'none';
  const srcLabel = src === 'live' ? '实时数据' : (src === 'demo' ? '演示数据' : '暂无数据');
  const items = [
    ['文章内容', fmt(c.articles || 0), '篇已落盘'],
    ['文章统计', fmt(c.article_stats || 0), '条记录'],
    ['粉丝日数据', fmt(c.user_growth || 0), '天'],
    ['渠道日数据', fmt(c.daily_reads || 0), '条（含全部）'],
    ['草稿与选题', fmt(c.drafts || 0), '篇'],
    ['数据来源', srcLabel, state.meta.last_sync_at ? '更新于 ' + shortDate(state.meta.last_sync_at) : '尚未同步'],
  ];
  $('#warehouse-grid').innerHTML = items.map(x => '<div class="wh-item"><span>' + x[0] + '</span><b>' + esc(x[1]) + '</b><em>' + esc(x[2]) + '</em></div>').join('');
  // 历史
  const hist = d.history || [];
  const statusMap = { success: '成功', failed: '失败', running: '进行中', closed: '已合并' };
  const modeMap = { live: '真实同步', demo: '演示数据' };
  $('#history-list').innerHTML = hist.length ? hist.slice(0, 8).map(r =>
    '<div class="hist-row"><div class="hist-time">' + esc(shortDate(r.started_at)) + '<small>' + esc(modeMap[r.mode] || r.mode || '—') + ' · ' + esc(r.scope || '') + '</small></div>' +
    '<span class="hist-status ' + esc(r.status || 'closed') + '">' + esc(statusMap[r.status] || r.status) + '</span>' +
    '<div class="hist-msg">' + esc(r.message || '—') + '</div></div>'
  ).join('') : '<div class="history-empty">还没有同步记录。连接后台后发起第一次同步，或载入演示数据体验。</div>';
  updateSyncProgressUI();
}
function updateSyncProgressUI() {
  const job = state.job;
  const running = !!(job && job.status === 'running');
  // 顶栏按钮
  const quick = $('#btn-sync-quick');
  if (quick) {
    if (running) {
      quick.disabled = true;
      quick.innerHTML = '<svg class="ic spin"><use href="#i-refresh"></use></svg><span>同步中 ' + (job.progress || 0) + '%</span>';
    } else {
      quick.disabled = false;
      quick.innerHTML = '<svg class="ic"><use href="#i-refresh"></use></svg><span>立即同步</span>';
    }
  }
  const dot = $('#nav-sync-dot');
  if (dot) dot.classList.toggle('show', running);
  // 进度面板
  const box = $('#sync-progress-box');
  if (box) {
    const show = !!(job && job.logs && job.logs.length);
    box.classList.toggle('hidden', !show);
    if (show) {
      box.classList.toggle('failed', job.status === 'failed');
      $('#sync-stage').textContent = STAGE_LABEL[job.stage] || job.stage || '处理中';
      $('#sync-percent').textContent = (job.progress || 0) + '%';
      $('#sync-bar').style.width = Math.max(0, Math.min(100, job.progress || 0)) + '%';
      const logs = job.logs || [];
      const list = $('#sync-logs');
      const wasNearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
      list.innerHTML = logs.map(l => '<div class="log-line' + (String(l.text).indexOf('失败') >= 0 || String(l.text).indexOf('中止') >= 0 ? ' error' : '') + '"><time>' + esc(l.time || '') + '</time><span>' + esc(l.text) + '</span></div>').join('');
      if (wasNearBottom || list.dataset.lastCount !== String(logs.length)) list.scrollTop = list.scrollHeight;
      list.dataset.lastCount = String(logs.length);
    }
  }
  // 按钮状态
  const startBtn = $('#btn-start-sync');
  if (startBtn) {
    if (running) {
      startBtn.disabled = true;
      startBtn.innerHTML = '<span class="btn-spinner"></span><span>同步中 ' + (job.progress || 0) + '%</span>';
    } else if (!startBtn.dataset.origHtml) {
      startBtn.disabled = false;
      const label = state.connTab === 'demo' ? '载入演示数据并生成看板' : '开始同步';
      startBtn.innerHTML = '<svg class="ic"><use href="#i-refresh"></use></svg><span>' + label + '</span>';
    }
  }
  const demoBtn = $('#btn-load-demo');
  if (demoBtn) { demoBtn.disabled = running; }
  $$('#pane-cdp button, #pane-manual button, #pane-demo button, [data-disconnect-session]').forEach(b => { if (b.id !== 'btn-load-demo') { if (b.dataset.origHtml === undefined) b.disabled = running; } });
  if (running && startBtn) startBtn.disabled = true;
  if (running) { const b = $('#btn-connect-cdp'); if (b) b.disabled = true; const m = $('#btn-connect-manual'); if (m) m.disabled = true; }
  else { const b = $('#btn-connect-cdp'); if (b && !b.dataset.origHtml) b.disabled = false; const m = $('#btn-connect-manual'); if (m && !m.dataset.origHtml) m.disabled = false; }
}

async function connectCdp() {
  const btn = $('#btn-connect-cdp');
  const msg = $('#cdp-msg');
  setInlineMsg(msg, '', '');
  setButtonBusy(btn, true, '等待浏览器授权…');
  try {
    const res = await api('/api/session/connect', { method: 'POST', body: JSON.stringify({ mode: 'cdp', browser: state.cdpBrowser }) });
    state.session = res.data;
    setInlineMsg(msg, res.message || '已连接浏览器会话', 'success');
    toast('Chrome 会话已连接，可以开始同步');
  } catch (e) {
    let text = e.message || '连接失败';
    if (e.hint === 'chrome_debug') text += ' 如果已经打开开关，请保持 Chrome 在前台，并在弹出的授权提示中点击「允许」。';
    setInlineMsg(msg, text, 'error');
    toast('连接 Chrome 失败，请查看左侧提示', 'error');
  } finally {
    setButtonBusy(btn, false);
    updateSessionUI();
    updateSyncHint();
  }
}
async function connectManual() {
  const btn = $('#btn-connect-manual');
  const msg = $('#manual-msg');
  const tokenInput = $('#manual-token');
  const cookieInput = $('#manual-cookie');
  setInlineMsg(msg, '', '');
  if (!tokenInput.value.trim() || !cookieInput.value.trim()) {
    setInlineMsg(msg, '请同时填写后台地址（或 token）与 Cookie。', 'error');
    return;
  }
  setButtonBusy(btn, true, '验证会话中…');
  try {
    const res = await api('/api/session/connect', { method: 'POST', body: JSON.stringify({ mode: 'manual', token: tokenInput.value.trim(), cookie: cookieInput.value.trim() }) });
    state.session = res.data;
    cookieInput.value = '';
    setInlineMsg(msg, res.message || '会话验证通过', 'success');
    toast('手动会话已连接，可以开始同步');
  } catch (e) {
    setInlineMsg(msg, e.message || '会话验证失败', 'error');
    toast('会话验证失败，请检查 token / Cookie 是否过期', 'error');
  } finally {
    setButtonBusy(btn, false);
    updateSessionUI();
    updateSyncHint();
  }
}
async function disconnectSession() {
  if (state.job && state.job.status === 'running') { toast('同步进行中，暂时不能断开连接', 'info'); return; }
  try {
    await api('/api/session/disconnect', { method: 'POST', body: '{}' });
    state.session = { connected: false };
    updateSessionUI();
    updateSyncHint();
    setInlineMsg($('#cdp-msg'), '', ''); setInlineMsg($('#manual-msg'), '', '');
    toast('已断开连接，内存中的凭证已清除', 'info');
  } catch (e) { toast(e.message, 'error'); }
}
async function startSync(mode) {
  if (state.job && state.job.status === 'running') { toast('当前已有同步任务在运行', 'info'); return; }
  if (mode === 'live' && !(state.session && state.session.connected)) {
    toast('请先连接公众号后台会话', 'error');
    setConnTab('cdp');
    return;
  }
  if (mode === 'live' && state.syncOpts.days === 'custom') {
    const range = syncCustomRange();
    if (!range.ok) {
      updateSyncRangeError();
      if (state.view !== 'collect') setView('collect'); else updateSyncHint();
      toast(range.error, 'error');
      return;
    }
  }
  if (mode === 'demo') {
    const ok = await confirmDialog({ title: '载入演示数据？', message: '演示数据会覆盖当前的文章、统计数据、粉丝与渠道数据，并重新生成 CSV 与看板；已有草稿会保留。', confirmText: '载入演示数据' });
    if (!ok) return;
  }
  const btn = mode === 'demo' ? $('#btn-load-demo') : $('#btn-start-sync');
  setButtonBusy(btn, true, mode === 'demo' ? '准备载入…' : '启动同步…');
  try {
    const payload = { mode: mode, include_trend: !!state.syncOpts.trend, include_growth: !!state.syncOpts.growth, delay: 1.2 };
    if (mode === 'live' && state.syncOpts.days === 'custom') {
      const range = syncCustomRange();
      payload.days = 0;
      payload.start_date = range.start;
      payload.end_date = range.end;
    } else {
      payload.days = state.syncOpts.days === 'custom' ? 0 : state.syncOpts.days;
    }
    const res = await api('/api/sync', { method: 'POST', body: JSON.stringify(payload) });
    state.job = { id: res.job_id, mode: mode, status: 'running', progress: 0, stage: 'queued', logs: [], error: null };
    updateSyncProgressUI();
    if (state.view !== 'collect' && mode === 'demo') setView('collect');
    startJobPolling(res.job_id);
    toast('同步任务已启动', 'info', 1800);
  } catch (e) {
    toast(e.message, 'error');
  } finally {
    setButtonBusy(btn, false);
    updateSyncProgressUI();
  }
}
function stopJobPolling() {
  if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; }
}
function startJobPolling(jobId) {
  stopJobPolling();
  const tick = async () => {
    try {
      const res = await api('/api/sync/status/' + jobId);
      state.job = res.data;
      updateSyncProgressUI();
      if (res.data.status === 'running') {
        state.pollTimer = setTimeout(tick, 600);
      } else {
        await onJobFinished(res.data);
      }
    } catch (e) {
      toast(e.message, 'error');
      state.pollTimer = setTimeout(tick, 1600);
    }
  };
  tick();
}
async function onJobFinished(job) {
  updateSyncProgressUI();
  if (job.status === 'success') {
    toast(job.mode === 'demo' ? '演示数据已载入，看板与导出已更新' : '同步完成，数据与看板已更新', 'success', 4200);
    state.articlesKey = '';
    try {
      await loadOverview();
      await loadSession();
      await loadExports();
    } catch (e) { toast(e.message, 'error'); }
    if (state.view === 'articles') loadArticles();
    if (state.view === 'collect') renderCollect();
  } else {
    toast(job.error || '同步失败', 'error', 5600);
    try { await loadSession(); await loadOverview(); } catch (e) { /* ignore */ }
    if (state.view === 'collect') renderCollect();
  }
}
function handleQuickSync() {
  if (state.job && state.job.status === 'running') { setView('collect'); return; }
  if (state.view === 'collect') {
    startSync(state.connTab === 'demo' ? 'demo' : 'live');
    return;
  }
  if (state.session && state.session.connected) {
    startSync('live');
  } else {
    setView('collect');
    setConnTab('cdp');
    toast('请先连接 Chrome 公众号后台会话，或切换到「演示数据」体验。', 'info', 4200);
  }
}

/* --------------------------------------------------------------------------
   内容工坊：草稿与 Markdown 排版
   -------------------------------------------------------------------------- */
function draftStatusPill(status) {
  return '<span class="draft-status ' + esc(status || 'draft') + '">' + esc(DRAFT_STATUS[status] || status || '草稿') + '</span>';
}
function renderDraftList() {
  const root = $('#draft-list');
  if (!root) return;
  if (!state.drafts.length) {
    root.innerHTML = '<div class="draft-empty">还没有草稿。<br>点击右上角「新建」，写下第一个选题。</div>';
    return;
  }
  root.innerHTML = state.drafts.map(d => {
    const active = d.id === state.currentDraftId;
    const dateTxt = (d.planned_date || '').slice(5) || (d.updated_at || '').slice(5, 10) || '未排期';
    return '<button type="button" class="draft-item ' + (active ? 'active' : '') + '" data-draft-id="' + d.id + '">' +
      '<div class="draft-item-top">' + draftStatusPill(d.status) + '<span class="draft-item-date">' + esc(dateTxt) + '</span></div>' +
      '<div class="draft-item-title">' + esc(d.title || '未命名草稿') + '</div>' +
      '<div class="draft-item-meta"><span>' + esc((d.tags || []).slice(0, 2).join(' · ') || '未加标签') + '</span><span>' + fmt(d.word_count || 0) + ' 字</span></div>' +
    '</button>';
  }).join('');
}
function fillDraftFields() {
  const d = state.currentDraft;
  if (!d) return;
  $('#editor-empty').classList.add('hidden');
  $('#editor-wrap').classList.remove('hidden');
  $('#draft-title').value = d.title || '';
  $('#draft-status').value = d.status || 'draft';
  $('#draft-date').value = d.planned_date || '';
  $('#draft-author').value = d.author || '';
  $('#draft-theme').value = d.theme || 'ink';
  $('#draft-tags').value = (d.tags || []).join(', ');
  $('#draft-digest').value = d.digest || '';
  $('#draft-body').value = d.body_md || '';
  $('#draft-preview').className = 'preview-paper theme-' + (d.theme || 'ink');
  setDraftMode(state.draftMode || 'split');
  updatePreviewAndStats();
  setSaveState('已保存', 'saved');
}
function renderStudio() {
  renderDraftList();
  if (!state.currentDraft) {
    $('#editor-empty').classList.remove('hidden');
    $('#editor-wrap').classList.add('hidden');
    return;
  }
  fillDraftFields();
}
function setSaveState(text, cls) {
  const el = $('#draft-save-state');
  if (!el) return;
  el.textContent = text;
  el.className = 'save-state' + (cls === 'saving' ? ' saving' : (cls === 'dirty' ? ' dirty' : ''));
}
function setDraftMode(mode) {
  state.draftMode = mode || 'split';
  $$('#editor-mode button').forEach(b => b.classList.toggle('active', b.dataset.mode === state.draftMode));
  const body = $('#editor-body');
  if (body) body.className = 'editor-body mode-' + state.draftMode;
}
function updatePreviewAndStats() {
  const d = state.currentDraft;
  if (!d) return;
  const preview = $('#draft-preview');
  preview.className = 'preview-paper theme-' + (d.theme || 'ink');
  const title = (d.title || '').trim() || '未命名草稿';
  const digest = (d.digest || '').trim();
  const html = markdownToHtml(d.body_md || '');
  preview.innerHTML = '<div class="ph-title">' + esc(title) + '</div>' + (digest ? '<div class="ph-digest">' + esc(digest) + '</div>' : '') + (html || '<div class="md-placeholder">在左侧写下正文，这里会实时呈现排版效果。</div>');
  const chars = (d.body_md || '').replace(/\s/g, '').length;
  const minutes = Math.max(1, Math.ceil(chars / 380));
  const stats = $('#draft-stats');
  if (stats) stats.textContent = fmt(chars) + ' 字 · 约 ' + minutes + ' 分钟读完';
}
function updateCurrentDraft(prop, value) {
  const d = state.currentDraft;
  if (!d) return;
  d[prop] = value;
  state.draftDirty = true;
  state.draftVersion++;
  if (prop === 'tags') d.tags = parseTagsInput(value);
  const listIdx = state.drafts.findIndex(x => x.id === d.id);
  if (listIdx >= 0) {
    const row = state.drafts[listIdx];
    if (prop === 'title') row.title = value;
    if (prop === 'tags') row.tags = d.tags.slice();
    if (prop === 'status') row.status = value;
    if (prop === 'planned_date') row.planned_date = value;
    if (prop === 'body_md') row.word_count = (value || '').replace(/\s/g, '').length;
  }
  if (prop === 'theme' || prop === 'body_md' || prop === 'title' || prop === 'digest') updatePreviewAndStats();
  renderDraftList();
  setSaveState('未保存', 'dirty');
  scheduleDraftSave();
}
function scheduleDraftSave() {
  if (state.saveTimer) clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => { saveDraft(true); }, 2200);
}
function currentDraftPayload() {
  const d = state.currentDraft;
  return {
    title: d.title || '', digest: d.digest || '', author: d.author || '', tags: parseTagsInput($('#draft-tags').value || ''),
    body_md: d.body_md || '', theme: d.theme || 'ink', status: d.status || 'draft', planned_date: d.planned_date || '',
  };
}
async function saveDraft(silent) {
  const d = state.currentDraft;
  if (!d) return false;
  if (state.draftSaving) {
    if (silent) return false;
    for (let i = 0; i < 30 && state.draftSaving; i++) await sleep(80);
    if (state.currentDraft && state.currentDraft.id === d.id && !state.draftDirty) return true;
  }
  if (state.saveTimer) { clearTimeout(state.saveTimer); state.saveTimer = null; }
  const id = d.id;
  const version = state.draftVersion;
  const payload = currentDraftPayload();
  state.draftSaving = true;
  setSaveState('保存中…', 'saving');
  try {
    const res = await api('/api/drafts/' + id, { method: 'PUT', body: JSON.stringify(payload) });
    const updated = res.data;
    const idx = state.drafts.findIndex(x => x.id === id);
    if (idx >= 0) state.drafts[idx] = updated;
    if (state.currentDraft && state.currentDraft.id === id) {
      state.currentDraft.updated_at = updated.updated_at;
      state.currentDraft.word_count = updated.word_count;
      state.currentDraft.tags = updated.tags;
      if (state.draftVersion === version) {
        state.draftDirty = false;
        setSaveState('已保存 ' + (updated.updated_at || '').slice(11, 16), 'saved');
      } else {
        setSaveState('未保存', 'dirty');
        scheduleDraftSave();
      }
    }
    renderDraftList();
    if (!silent) toast('草稿已保存');
    return true;
  } catch (e) {
    setSaveState('保存失败', 'dirty');
    toast((silent ? '自动保存失败：' : '保存失败：') + e.message, 'error');
    return false;
  } finally {
    state.draftSaving = false;
  }
}
async function flushDraft() {
  // 等待在途保存，并把尚未落盘的修改全部写完（最多重试 20 轮，避免死循环）
  for (let i = 0; i < 20; i++) {
    if (state.draftSaving) { await sleep(80); continue; }
    if (state.draftDirty && state.currentDraft) { await saveDraft(true); continue; }
    break;
  }
}
async function selectDraft(id) {
  if (state.currentDraftId === id) return;
  await flushDraft();
  const d = state.drafts.find(x => x.id === id);
  if (!d) return;
  state.currentDraftId = id;
  state.currentDraft = clone(d);
  state.draftDirty = false;
  state.draftVersion = 0;
  renderStudio();
}
async function createNewDraft() {
  await flushDraft();
  const planned = new Date(Date.now() + 3 * 86400000);
  const pad = n => String(n).padStart(2, '0');
  const dateStr = planned.getFullYear() + '-' + pad(planned.getMonth() + 1) + '-' + pad(planned.getDate());
  try {
    const res = await api('/api/drafts', { method: 'POST', body: JSON.stringify({ title: '未命名草稿', status: 'draft', planned_date: dateStr, body_md: '## 开头\n\n在这里写下你的开场。\n\n## 正文\n\n- 要点一\n- 要点二\n\n> 一句值得记住的话。\n' }) });
    state.drafts.unshift(res.data);
    state.currentDraftId = res.data.id;
    state.currentDraft = clone(res.data);
    state.draftDirty = false;
    state.draftVersion = 0;
    renderStudio();
    setTimeout(() => { const t = $('#draft-title'); if (t) { t.focus(); t.select(); } }, 60);
    toast('新草稿已创建');
  } catch (e) { toast(e.message, 'error'); }
}
async function deleteDraft() {
  const d = state.currentDraft;
  if (!d) return;
  if (d.id === state.currentDraftId) await flushDraft();
  const ok = await confirmDialog({ title: '删除这篇草稿？', message: '「' + (d.title || '未命名草稿') + '」删除后无法恢复，已发布到公众号的内容不受影响。', confirmText: '删除草稿', danger: true });
  if (!ok) return;
  try {
    await api('/api/drafts/' + d.id, { method: 'DELETE' });
    state.drafts = state.drafts.filter(x => x.id !== d.id);
    state.draftDirty = false;
    state.saveTimer && clearTimeout(state.saveTimer);
    if (state.drafts.length) {
      state.currentDraftId = state.drafts[0].id;
      state.currentDraft = clone(state.drafts[0]);
    } else {
      state.currentDraftId = null; state.currentDraft = null;
    }
    renderStudio();
    toast('草稿已删除', 'info');
  } catch (e) { toast(e.message, 'error'); }
}

/* ---------------------------- Markdown 解析 ---------------------------- */
function sanitizeUrl(url) {
  const u = String(url || '').trim().replace(/^<|>$/g, '');
  if (/^https?:\/\//i.test(u) || /^\/\//.test(u)) return u;
  return '';
}
function inlineMd(text) {
  let s = esc(text);
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (m, c) => { codes.push(c); return '\u0001IC' + (codes.length - 1) + '\u0001'; });
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g, (m, alt, url) => {
    const u = sanitizeUrl(url.replace(/&amp;/g, '&'));
    return u ? '<img src="' + esc(u) + '" alt="' + alt + '">' : alt;
  });
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (m, label, url) => {
    const u = sanitizeUrl(url.replace(/&amp;/g, '&'));
    return u ? '<a href="' + esc(u) + '" target="_blank" rel="noopener">' + label + '</a>' : label;
  });
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');
  s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');
  s = s.replace(/\u0001IC(\d+)\u0001/g, (m, i) => '<code>' + codes[Number(i)] + '</code>');
  return s;
}
function markdownToHtml(md) {
  const src = String(md || '').replace(/\r\n?/g, '\n');
  const blocks = [];
  const prepared = src.replace(/```([^\n`]*)\n([\s\S]*?)```/g, (m, lang, code) => {
    blocks.push('<pre><code>' + esc(code.replace(/\n$/, '')) + '</code></pre>');
    return '\n\u0000CODE' + (blocks.length - 1) + '\u0000\n';
  });
  const lines = prepared.split('\n');
  const out = [];
  let i = 0;
  const isBlockStart = ln => /^\s*(#{1,4}\s|>\s?|[-*+]\s+|\d+[.)]\s+|```|---+\s*$|\*\*\*+\s*$)/.test(ln) || /^\s*!\[[^\]]*\]\([^)]+\)\s*$/.test(ln) || /^\s*\u0000CODE\d+\u0000\s*$/.test(ln);
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const codeMatch = line.match(/^\s*\u0000CODE(\d+)\u0000\s*$/);
    if (codeMatch) { out.push(blocks[Number(codeMatch[1])]); i++; continue; }
    if (/^\s*(---+|\*\*\*+|___+)\s*$/.test(line)) { out.push('<hr>'); i++; continue; }
    const h = line.match(/^\s*(#{1,4})\s+(.+?)\s*#*\s*$/);
    if (h) {
      const lvl = h[1].length; const tag = lvl <= 2 ? 'h2' : (lvl === 3 ? 'h3' : 'h4');
      out.push('<' + tag + '>' + inlineMd(h[2]) + '</' + tag + '>'); i++; continue;
    }
    if (/^\s*>\s?/.test(line)) {
      const q = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) { q.push(lines[i].replace(/^\s*>\s?/, '').trim()); i++; }
      out.push('<blockquote>' + q.filter(Boolean).map(x => '<p>' + inlineMd(x) + '</p>').join('') + '</blockquote>'); continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*+]\s+/, '')); i++; }
      out.push('<ul>' + items.map(x => '<li>' + inlineMd(x) + '</li>').join('') + '</ul>'); continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+[.)]\s+/, '')); i++; }
      out.push('<ol>' + items.map(x => '<li>' + inlineMd(x) + '</li>').join('') + '</ol>'); continue;
    }
    const imgLine = line.match(/^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)\s*$/);
    if (imgLine) {
      const u = sanitizeUrl(imgLine[2].replace(/&amp;/g, '&'));
      if (u) out.push('<figure><img src="' + esc(u) + '" alt="' + esc(imgLine[1]) + '">' + (imgLine[3] ? '<figcaption>' + esc(imgLine[3]) + '</figcaption>' : '') + '</figure>');
      i++; continue;
    }
    const para = [line.trim()]; i++;
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) { para.push(lines[i].trim()); i++; }
    out.push('<p>' + para.map(inlineMd).join('<br>') + '</p>');
  }
  return out.join('\n');
}

const EDITOR_THEMES = {
  ink: { serif: "'Noto Serif SC','Songti SC','STSong',serif", primary: '#1f4d3f', accent: '#dd5837', text: '#2f3a34', quoteBg: '#f4f1e8', codeBg: '#1b2a23', codeText: '#f2eee4', inlineBg: '#f3efe6', font: "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif" },
  tech: { serif: "'Noto Serif SC','Songti SC','STSong',serif", primary: '#1f5a8a', accent: '#2f88d8', text: '#2c3a45', quoteBg: '#edf4f9', codeBg: '#172636', codeText: '#eef4fb', inlineBg: '#edf3f8', font: "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif" },
  warm: { serif: "'Noto Serif SC','Songti SC','STSong',serif", primary: '#874126', accent: '#d9773f', text: '#3c302a', quoteBg: '#fbf0e6', codeBg: '#33221a', codeText: '#fbf1e8', inlineBg: '#f9efe6', font: "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif" },
};
function inlineStyledBody(md, themeKey) {
  const th = EDITOR_THEMES[themeKey] || EDITOR_THEMES.ink;
  const wrap = document.createElement('div');
  wrap.innerHTML = markdownToHtml(md);
  wrap.querySelectorAll('h2').forEach(el => { el.setAttribute('style', 'font-family:' + th.serif + ';font-size:20px;font-weight:700;line-height:1.45;color:' + th.primary + ';margin:26px 0 13px;padding-left:10px;border-left:4px solid ' + th.accent + ';'); });
  wrap.querySelectorAll('h3').forEach(el => { el.setAttribute('style', 'font-size:16.5px;font-weight:700;line-height:1.5;color:' + th.primary + ';margin:20px 0 9px;'); });
  wrap.querySelectorAll('h4').forEach(el => { el.setAttribute('style', 'font-size:15px;font-weight:700;line-height:1.5;color:' + th.primary + ';margin:16px 0 8px;'); });
  wrap.querySelectorAll('p').forEach(el => { el.setAttribute('style', 'margin:0 0 16px;line-height:1.88;font-size:15.5px;color:' + th.text + ';text-align:justify;letter-spacing:.02em;'); });
  wrap.querySelectorAll('blockquote').forEach(el => { el.setAttribute('style', 'margin:18px 0;padding:11px 14px;background-color:' + th.quoteBg + ';border-left:3px solid ' + th.accent + ';border-radius:6px;color:#5d6a62;font-size:14px;line-height:1.8;'); });
  wrap.querySelectorAll('blockquote p').forEach(el => { el.setAttribute('style', 'margin:0 0 6px;line-height:1.8;font-size:14px;color:#5d6a62;'); });
  wrap.querySelectorAll('ul,ol').forEach(el => { el.setAttribute('style', 'margin:0 0 16px;padding-left:22px;color:' + th.text + ';'); });
  wrap.querySelectorAll('li').forEach(el => { el.setAttribute('style', 'margin:0 0 7px;line-height:1.85;font-size:15.5px;color:' + th.text + ';'); });
  wrap.querySelectorAll('li p').forEach(el => { el.setAttribute('style', 'margin:0;line-height:1.85;font-size:15.5px;color:' + th.text + ';'); });
  wrap.querySelectorAll('strong').forEach(el => { el.setAttribute('style', 'color:' + th.primary + ';font-weight:700;'); });
  wrap.querySelectorAll('em').forEach(el => { el.setAttribute('style', 'color:' + th.accent + ';font-style:italic;'); });
  wrap.querySelectorAll('del').forEach(el => { el.setAttribute('style', 'opacity:.6;'); });
  wrap.querySelectorAll('a').forEach(el => { el.setAttribute('style', 'color:' + th.accent + ';text-decoration:none;border-bottom:1px solid ' + th.accent + ';'); });
  wrap.querySelectorAll('pre').forEach(el => { el.setAttribute('style', 'margin:0 0 16px;padding:13px 15px;background-color:' + th.codeBg + ';color:' + th.codeText + ';border-radius:8px;overflow-x:auto;font-size:12.5px;line-height:1.7;'); });
  wrap.querySelectorAll('pre code').forEach(el => { el.setAttribute('style', 'display:block;background:transparent;color:' + th.codeText + ';padding:0;font-family:Consolas,Monaco,monospace;font-size:12.5px;line-height:1.7;white-space:pre;'); });
  wrap.querySelectorAll('p code,li code,blockquote code,h2 code,h3 code').forEach(el => { el.setAttribute('style', 'font-family:Consolas,Monaco,monospace;font-size:13px;background-color:' + th.inlineBg + ';color:' + th.accent + ';padding:2px 5px;border-radius:4px;'); });
  wrap.querySelectorAll('figure').forEach(el => { el.setAttribute('style', 'margin:16px 0;text-align:center;'); });
  wrap.querySelectorAll('img').forEach(el => { el.setAttribute('style', 'display:block;max-width:100%;height:auto;margin:0 auto;border-radius:6px;'); });
  wrap.querySelectorAll('figcaption').forEach(el => { el.setAttribute('style', 'font-size:11px;color:#999;margin-top:5px;'); });
  wrap.querySelectorAll('hr').forEach(el => { el.setAttribute('style', 'border:none;border-top:1px solid #e6e0d5;margin:24px 0;'); });
  return '<section style="font-family:' + th.font + ';font-size:15.5px;line-height:1.88;color:' + th.text + ';letter-spacing:.02em;word-break:break-word;">' + wrap.innerHTML + '</section>';
}
async function copyRich() {
  const d = state.currentDraft;
  if (!d) return;
  const bodyInline = inlineStyledBody(d.body_md || '', d.theme || 'ink');
  const html = '<section style="padding:4px 2px;">' + bodyInline + '</section>';
  let ok = false;
  try {
    if (navigator.clipboard && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({
        'text/html': new Blob([html], { type: 'text/html' }),
        'text/plain': new Blob([d.body_md || ''], { type: 'text/plain' }),
      })]);
      ok = true;
    }
  } catch (e) { ok = false; }
  if (!ok) {
    const holder = document.createElement('div');
    holder.style.cssText = 'position:fixed;left:-9999px;top:0;width:640px;white-space:normal;background:#fff;';
    holder.innerHTML = html;
    document.body.appendChild(holder);
    const range = document.createRange();
    range.selectNodeContents(holder);
    const sel = window.getSelection();
    sel.removeAllRanges(); sel.addRange(range);
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    sel.removeAllRanges();
    holder.remove();
  }
  if (ok) toast('排版内容已复制，直接到公众号后台编辑器粘贴即可');
  else toast('浏览器未允许写入剪贴板，请改用「导出 HTML」或在预览区手动全选复制', 'error', 5000);
}
function exportDraftHtml() {
  const d = state.currentDraft;
  if (!d) return;
  const th = EDITOR_THEMES[d.theme] || EDITOR_THEMES.ink;
  const title = (d.title || '未命名草稿').trim();
  const digest = (d.digest || '').trim();
  const body = inlineStyledBody(d.body_md || '', d.theme || 'ink');
  const html = '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>' + esc(title) + '</title></head>' +
    '<body style="margin:0;padding:28px 16px;background-color:#f4f1e8;">' +
    '<article style="max-width:680px;margin:0 auto;background-color:#fffdf8;padding:36px 34px 40px;border-radius:10px;box-shadow:0 8px 28px rgba(23,35,29,.06);">' +
    '<h1 style="font-family:' + th.serif + ';font-size:26px;line-height:1.45;font-weight:700;color:#17231d;margin:0 0 10px;">' + esc(title) + '</h1>' +
    (digest ? '<p style="margin:0 0 22px;padding-left:10px;border-left:2px solid ' + th.accent + ';font-size:13px;line-height:1.7;color:#8a8d85;font-family:' + th.font + ';">' + esc(digest) + '</p>' : '') +
    body + '</article></body></html>';
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = (title.replace(/[\\/:*?"<>|]/g, '_').slice(0, 50) || 'draft') + '.html';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
  toast('已导出排版 HTML 文件');
}

/* --------------------------------------------------------------------------
   导出与看板
   -------------------------------------------------------------------------- */
function renderExportsInfoOnly() {
  // 在其它页面刷新数据后，仅同步导出时间与预览地址，不整页重绘
  if (state.exports && state.exports.files) {
    const html = state.exports.files.find(f => f.kind === 'html');
    if (html) { const frame = $('#report-frame'); if (frame && state.view !== 'exports') return; }
  }
}
function renderExports() {
  const m = state.exports || { files: [] };
  const files = m.files || [];
  const html = files.find(f => f.kind === 'html');
  const zip = files.find(f => f.kind === 'zip');
  const frame = $('#report-frame');
  const previewLink = $('#report-preview-link');
  const openBtn = $('#btn-open-report');
  const zipBtn = $('#btn-download-zip');
  if (!html) {
    frame.src = 'about:blank';
    $('#export-generated-at').textContent = '尚未生成';
    $('#export-html-size').textContent = '—';
    previewLink.removeAttribute('href');
    openBtn.removeAttribute('href');
    zipBtn.classList.add('hidden');
    $('#export-files').innerHTML = '<div class="history-empty">还没有可导出的数据，请先完成一次同步。</div>';
    return;
  }
  const src = html.preview_url || (html.download_url + '?v=' + Date.now());
  if (frame.getAttribute('data-src') !== src) { frame.src = src; frame.setAttribute('data-src', src); }
  previewLink.href = html.download_url;
  openBtn.href = html.download_url;
  if (zip) { zipBtn.href = zip.download_url + '?dl=1'; zipBtn.classList.remove('hidden'); }
  $('#export-generated-at').textContent = m.generated_at || '—';
  $('#export-html-size').textContent = formatSize(html.size) + ' · 单文件';
  const csvs = files.filter(f => f.kind === 'csv');
  $('#export-files').innerHTML = csvs.map(f =>
    '<div class="file-row"><div class="file-ico">CSV</div><div class="file-info"><b>' + esc(f.label) + ' <span style="font-weight:400;color:#9aa198">· ' + esc(f.name) + '</span></b><span>' + esc(f.desc) + ' · ' + fmt(f.rows) + ' 行</span></div>' +
    '<span class="file-size">' + formatSize(f.size) + '</span><a class="file-dl" href="' + esc(f.download_url) + '?dl=1" title="下载 ' + esc(f.name) + '" download><svg class="ic"><use href="#i-download"></use></svg></a></div>'
  ).join('') || '<div class="history-empty">暂无 CSV 文件</div>';
  // 设置表单（不覆盖正在输入的控件）
  const mta = state.meta || {};
  if (document.activeElement !== $('#set-account')) $('#set-account').value = mta.account_name || '';
  if (document.activeElement !== $('#set-tagline')) $('#set-tagline').value = mta.account_tagline || '';
  if (document.activeElement !== $('#set-title')) $('#set-title').value = mta.report_title || '';
}
async function rebuildExports(btn) {
  if (btn) setButtonBusy(btn, true, '生成中…');
  try {
    const res = await api('/api/exports/build', { method: 'POST', body: '{}' });
    state.exports = res.data;
    renderExports();
    toast('CSV、HTML 看板与 ZIP 已重新生成');
    loadOverview().catch(() => {});
  } catch (e) { toast(e.message, 'error'); }
  finally { if (btn) setButtonBusy(btn, false); }
}
async function saveSettingsForm(e) {
  e.preventDefault();
  const btn = $('#btn-save-settings');
  const payload = { account_name: $('#set-account').value.trim(), account_tagline: $('#set-tagline').value.trim(), report_title: $('#set-title').value.trim() };
  if (!payload.account_name) { toast('公众号名称不能为空', 'error'); return; }
  if (!payload.report_title) { toast('看板标题不能为空', 'error'); return; }
  setButtonBusy(btn, true, '保存并更新看板…');
  try {
    const res = await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) });
    Object.assign(state.meta, res.data);
    updateChrome();
    await loadExports();
    await loadOverview();
    if (state.view === 'exports') renderExports();
    toast('设置已保存，看板与导出已同步更新');
  } catch (err) { toast(err.message, 'error'); }
  finally { setButtonBusy(btn, false); }
}

/* --------------------------------------------------------------------------
   初始加载与事件绑定
   -------------------------------------------------------------------------- */
async function loadDrafts(selectFirst) {
  try {
    const res = await api('/api/drafts');
    state.drafts = res.data || [];
    if (state.currentDraftId && state.drafts.some(d => d.id === state.currentDraftId)) {
      if (!state.draftDirty) {
        const fresh = state.drafts.find(d => d.id === state.currentDraftId);
        state.currentDraft = clone(fresh);
      }
    } else if (state.drafts.length) {
      state.currentDraftId = state.drafts[0].id;
      state.currentDraft = clone(state.drafts[0]);
      state.draftDirty = false;
      state.draftVersion = 0;
    } else {
      state.currentDraftId = null; state.currentDraft = null; state.draftDirty = false;
    }
    if (selectFirst === true) renderStudio();
  } catch (e) { toast('读取草稿失败：' + e.message, 'error'); }
}

function bindEvents() {
  // 导航与顶栏
  $$('.nav-item').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
  $('#global-range').addEventListener('click', e => {
    const b = e.target.closest('button[data-days]'); if (!b) return;
    const days = Number(b.dataset.days);
    const dateActive = artDateActive();
    if (days === state.days && !dateActive) return;
    const daysChanged = days !== state.days;
    state.days = days;
    state.art.page = 1;
    if (dateActive) { state.art.year = ''; state.art.month = ''; state.art.day = ''; }
    state.articlesKey = '';
    updateRangeButtons();
    if (daysChanged) loadOverview().catch(err => toast(err.message, 'error'));
    if (state.view === 'articles') loadArticles();
  });
  $('#btn-export-quick').addEventListener('click', () => setView('exports'));
  $('#btn-sync-quick').addEventListener('click', handleQuickSync);
  $('#account-card').addEventListener('click', openSettingsModal);
  $('#ov-top').addEventListener('click', e => { const card = e.target.closest('[data-article]'); if (card) openArticleDrawer(card.dataset.article); });
  $('#view-overview').addEventListener('click', e => { const g = e.target.closest('[data-goto]'); if (g) setView(g.dataset.goto); });

  // 内容库
  const search = $('#art-search');
  search.addEventListener('input', debounce(() => { state.art.q = search.value.trim(); state.art.page = 1; loadArticles(); }, 280));
  $('#art-tag').addEventListener('change', e => { state.art.tag = e.target.value; state.art.page = 1; loadArticles(); });
  $('#art-sort').addEventListener('change', e => { state.art.sort = e.target.value; state.art.page = 1; loadArticles(); });
  $('#art-year').addEventListener('change', e => { state.art.year = e.target.value; clampArtDay(); state.art.page = 1; loadArticles(); });
  $('#art-month').addEventListener('change', e => {
    state.art.month = e.target.value;
    if (!state.art.month) state.art.day = '';
    clampArtDay(); state.art.page = 1; loadArticles();
  });
  $('#art-day').addEventListener('change', e => { state.art.day = e.target.value; state.art.page = 1; loadArticles(); });
  $('#art-date-clear').addEventListener('click', () => {
    if (!artDateActive()) return;
    state.art.year = ''; state.art.month = ''; state.art.day = ''; state.art.page = 1;
    loadArticles();
  });
  $('#art-original').addEventListener('click', e => {
    const b = e.target.closest('button[data-v]'); if (!b) return;
    state.art.original = b.dataset.v; state.art.page = 1;
    $$('#art-original button').forEach(x => x.classList.toggle('active', x === b));
    loadArticles();
  });
  $('#art-tbody').addEventListener('click', e => { const tr = e.target.closest('tr[data-msgid]'); if (tr) openArticleDrawer(tr.dataset.msgid); });
  $('#art-pagination').addEventListener('click', e => {
    const b = e.target.closest('button[data-page]'); if (!b || b.disabled) return;
    const p = Number(b.dataset.page); if (!p || p === state.art.page) return;
    state.art.page = p; loadArticles().then(() => { const wrap = $('.table-panel'); if (wrap) wrap.scrollIntoView({ behavior: 'smooth', block: 'start' }); });
  });

  // 抽屉
  const dr = $('#drawer-root');
  dr.addEventListener('click', e => {
    if (e.target.closest('[data-close-drawer]')) { closeDrawer(); return; }
    const rm = e.target.closest('[data-remove-tag]');
    if (rm && state.drawer) { state.drawer.tags = state.drawer.tags.filter(t => t !== rm.dataset.removeTag); renderDrawerTags(); return; }
    if (e.target.closest('#drawer-save')) { saveDrawer(); return; }
    if (e.target.closest('#drawer-copy-title') && state.drawer) {
      const title = state.drawer.item.title || '';
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(title).then(() => toast('标题已复制')).catch(() => toast('复制失败，请手动选择标题', 'error'));
      else toast('当前浏览器不支持自动复制，请手动选择标题', 'info');
    }
  });
  dr.addEventListener('keydown', e => {
    if (e.target.id === 'drawer-tag-input') {
      if (e.key === 'Enter' || e.key === ',' || e.key === '，') { e.preventDefault(); addDrawerTag(); }
      if (e.key === 'Backspace' && !e.target.value && state.drawer && state.drawer.tags.length) {
        state.drawer.tags.pop(); renderDrawerTags();
      }
    }
    if (e.key === 'Escape') closeDrawer();
  });

  // 数据采集
  $('#conn-tabs').addEventListener('click', e => { const b = e.target.closest('button[data-conn]'); if (b) setConnTab(b.dataset.conn); });
  $('#cdp-browser').addEventListener('change', e => { state.cdpBrowser = e.target.value; });
  $('#btn-connect-cdp').addEventListener('click', connectCdp);
  $('#btn-connect-manual').addEventListener('click', connectManual);
  $('#view-collect').addEventListener('click', e => { if (e.target.closest('[data-disconnect-session]')) disconnectSession(); });
  $('#sync-days').addEventListener('click', e => {
    const b = e.target.closest('button[data-days]'); if (!b) return;
    const raw = b.dataset.days;
    state.syncOpts.days = raw === 'custom' ? 'custom' : Number(raw);
    $$('#sync-days button').forEach(x => x.classList.toggle('active', x === b));
    const rangeWrap = $('#sync-date-range');
    const custom = state.syncOpts.days === 'custom';
    if (rangeWrap) rangeWrap.classList.toggle('hidden', !custom);
    if (custom) {
      clampSyncDate('start'); clampSyncDate('end');
      renderSyncDateRange();
    }
    updateSyncHint();
  });
  $('#sync-date-range').addEventListener('change', e => {
    const t = e.target;
    if (!t || t.tagName !== 'SELECT') return;
    const m = /^sync-(start|end)-(year|month|day)$/.exec(t.id);
    if (!m) return;
    state.syncOpts[m[1]][m[2][0]] = t.value;
    clampSyncDate(m[1]);
    renderSyncDateRange();
    updateSyncHint();
  });
  $('#opt-growth').addEventListener('change', e => { state.syncOpts.growth = e.target.checked; updateSyncHint(); });
  $('#opt-trend').addEventListener('change', e => { state.syncOpts.trend = e.target.checked; updateSyncHint(); });
  $('#btn-start-sync').addEventListener('click', () => { startSync(state.connTab === 'demo' ? 'demo' : 'live'); });
  $('#btn-load-demo').addEventListener('click', () => startSync('demo'));
  $('#btn-rebuild-from-collect').addEventListener('click', e => rebuildExports(e.currentTarget));

  // 内容工坊
  $('#draft-list').addEventListener('click', e => { const b = e.target.closest('[data-draft-id]'); if (b) selectDraft(Number(b.dataset.draftId)); });
  $('#btn-new-draft').addEventListener('click', createNewDraft);
  $('#btn-new-draft-empty').addEventListener('click', createNewDraft);
  $('#draft-title').addEventListener('input', e => updateCurrentDraft('title', e.target.value));
  $('#draft-digest').addEventListener('input', e => updateCurrentDraft('digest', e.target.value));
  $('#draft-author').addEventListener('input', e => updateCurrentDraft('author', e.target.value));
  $('#draft-tags').addEventListener('input', e => updateCurrentDraft('tags', e.target.value));
  $('#draft-status').addEventListener('change', e => updateCurrentDraft('status', e.target.value));
  $('#draft-date').addEventListener('change', e => updateCurrentDraft('planned_date', e.target.value));
  $('#draft-theme').addEventListener('change', e => updateCurrentDraft('theme', e.target.value));
  $('#draft-body').addEventListener('input', e => updateCurrentDraft('body_md', e.target.value));
  $('#editor-mode').addEventListener('click', e => { const b = e.target.closest('button[data-mode]'); if (b) setDraftMode(b.dataset.mode); });
  $('#btn-save-draft').addEventListener('click', () => saveDraft(false));
  $('#btn-copy-rich').addEventListener('click', copyRich);
  $('#btn-export-draft').addEventListener('click', exportDraftHtml);
  $('#btn-delete-draft').addEventListener('click', deleteDraft);

  // 导出
  $('#btn-rebuild-exports').addEventListener('click', e => rebuildExports(e.currentTarget));
  $('#settings-form').addEventListener('submit', saveSettingsForm);

  // 弹窗
  $('#modal-root').addEventListener('click', e => {
    if (e.target.closest('[data-modal-cancel]')) closeModal(false);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if ($('#modal-root').innerHTML) { closeModal(false); return; }
      if (state.drawer) closeDrawer();
    }
  });
  window.addEventListener('resize', debounce(resizeCharts, 140));
}

async function init() {
  bindEvents();
  updateRangeButtons();
  // 关键数据并行加载；单项失败不阻塞其余界面
  const results = await Promise.allSettled([loadOverview(), loadSession(), loadExports()]);
  results.forEach(r => { if (r.status === 'rejected') toast(r.reason.message || '加载数据失败', 'error', 4500); });
  await loadDrafts(false);
  // 同步全局范围按钮为当前 days
  $$('#sync-days button').forEach(b => b.classList.toggle('active', b.dataset.days === String(state.syncOpts.days)));
  const initialRangeWrap = $('#sync-date-range');
  if (initialRangeWrap) {
    initialRangeWrap.classList.toggle('hidden', state.syncOpts.days !== 'custom');
    if (state.syncOpts.days === 'custom') renderSyncDateRange();
  }
  const mask = $('#boot-mask');
  if (mask) { mask.classList.add('done'); setTimeout(() => mask.remove(), 420); }
  setView('overview', true);
}
document.addEventListener('DOMContentLoaded', init);
