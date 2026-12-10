'use strict';

const $ = (id) => document.getElementById(id);
let servers = [];
let settings = { default_interval: 60 };
let currentView = 'home';
let detailId = null;

// 让接口请求始终与页面同源：
// - 直连 http://ip:8686/ 时基准为 '/'，请求 /api/...；
// - 飞牛 CGI 入口 /cgi/ThirdParty/fnos-monitor/index.cgi/ 时基准为该前缀，
//   请求 /cgi/.../index.cgi/api/...，由 index.cgi 反代到本机 Flask。
// 这样在 IP、局域网域名、HTTPS 域名下都不会触发混合内容或跨域。
const API_BASE = (() => {
  const path = window.location.pathname;
  const marker = '/index.cgi';
  const pos = path.indexOf(marker);
  if (pos !== -1) {
    const prefix = path.slice(0, pos + marker.length);
    return prefix.endsWith('/') ? prefix : prefix + '/';
  }
  return '/';
})();

const fmtBytes = (b) => {
  if (!b && b !== 0) return '-';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return b.toFixed(i ? 1 : 0) + ' ' + u[i];
};
const fmtTime = (ts) => ts ? new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) : '-';
const pctColor = (p) => p >= 85 ? 'var(--danger)' : p >= 65 ? 'var(--warn)' : 'var(--accent)';

async function api(url, opts = {}) {
  const full = API_BASE + String(url).replace(/^\//, '');
  const res = await fetch(full, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add('hidden'), 2600);
}

function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function statusOf(s) {
  const st = s.status || {};
  if (st.state === 'ok') return { cls: 'ok', label: '● 在线' };
  if (st.state === 'error') return { cls: 'error', label: '● 采集失败' };
  return { cls: '', label: '○ 未采集' };
}

// ---------- 首页：服务器卡片 ----------

function renderCards() {
  const wrap = $('serverCards');
  wrap.innerHTML = '';
  $('empty').classList.toggle('hidden', servers.length > 0);
  $('homeSubtitle').textContent = servers.length
    ? `共 ${servers.length} 台服务器 · 点击卡片查看详情`
    : '已配置服务器的状态总览';

  servers.forEach((s) => {
    const st = statusOf(s);
    const m = s.latest || {};
    const cpu = m.cpu || {};
    const mem = m.memory || {};
    const loadPct = cpu.load_percent ?? 0;
    const memPct = mem.percent ?? 0;
    const card = document.createElement('div');
    card.className = 'server-card';
    card.innerHTML = `
      <div class="sc-head">
        <div class="sc-name"><span class="dot ${st.cls}"></span>${esc(s.name)}</div>
        <span class="tag ${st.cls}">${st.label}</span>
      </div>
      <div class="sc-meta">${esc(s.username)}@${esc(s.host)}:${s.port} · ${s.interval}s</div>
      <div class="sc-metrics">
        <div class="sc-metric">
          <span>CPU</span>
          <b style="color:${pctColor(loadPct)}">${loadPct}%</b>
          <div class="bar"><i style="width:${Math.min(loadPct, 100)}%;background:${pctColor(loadPct)}"></i></div>
        </div>
        <div class="sc-metric">
          <span>内存</span>
          <b style="color:${pctColor(memPct)}">${memPct}%</b>
          <div class="bar"><i style="width:${memPct}%;background:${pctColor(memPct)}"></i></div>
        </div>
      </div>
      <div class="sc-foot">
        <span>${m.timestamp ? '采集于 ' + fmtTime(m.timestamp) : '尚无监控数据'}</span>
        <button class="btn mini sc-refresh" title="立即刷新">↻</button>
      </div>`;
    card.onclick = () => openDetail(s.id);
    const refreshBtn = card.querySelector('.sc-refresh');
    refreshBtn.onclick = (e) => { e.stopPropagation(); refreshOne(s.id); };
    wrap.appendChild(card);
  });
}

// ---------- 设置页 ----------

function renderSettings() {
  const tbody = $('settingsServerTable').querySelector('tbody');
  tbody.innerHTML = '';
  if (!servers.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="color:var(--muted);text-align:center;padding:20px">暂无服务器</td></tr>';
  }
  servers.forEach((s) => {
    const st = statusOf(s);
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${esc(s.name)}</td>
      <td>${esc(s.host)}:${s.port}</td>
      <td>${esc(s.username)}</td>
      <td>${s.auth_type === 'key' ? '私钥' : '密码'}</td>
      <td class="num">${s.interval}s</td>
      <td><span class="tag ${st.cls}">${st.label}</span></td>
      <td class="row-actions">
        <button class="btn mini btn-edit">编辑</button>
        <button class="btn mini btn-del">删除</button>
      </td>`;
    tr.querySelector('.btn-edit').onclick = () => openModal(s);
    tr.querySelector('.btn-del').onclick = () => {
      if (!confirm(`确定删除服务器「${s.name}」及其历史数据？`)) return;
      api(`/api/servers/${s.id}`, { method: 'DELETE' })
        .then(() => { toast('已删除'); return loadServers(); })
        .catch((e) => toast('删除失败: ' + e.message));
    };
    tbody.appendChild(tr);
  });
  $('g_default_interval').value = settings.default_interval ?? 60;
}

function switchView(view) {
  currentView = view;
  $('homeView').classList.toggle('hidden', view !== 'home');
  $('settingsView').classList.toggle('hidden', view !== 'settings');
  if (view === 'home') renderCards();
  else renderSettings();
}

// ---------- 详情弹窗 ----------

function openDetail(id) {
  const s = servers.find((x) => x.id === id);
  if (!s) return;
  detailId = id;
  $('detailTitle').textContent = s.name + ' · 详情';
  const st = statusOf(s);
  const m = s.latest;
  let html = `<div class="detail-meta">${esc(s.username)}@${esc(s.host)}:${s.port} · 抓取间隔 ${s.interval}s · 状态 <span class="tag ${st.cls}">${st.label}</span></div>`;
  if (st.cls === 'error') html += `<div class="err-box">采集失败：${esc(s.status.error)}</div>`;
  if (!m) {
    html += '<div class="panel" style="color:var(--muted)">尚无监控数据，点击「立即刷新」或等待自动抓取。</div>';
  } else {
    const cpu = m.cpu || {}, mem = m.memory || {};
    const disk = (m.disks || [])[0] || {};
    const net = (m.network || [])[0] || {};
    const loadPct = cpu.load_percent || 0, memPct = mem.percent || 0;
    html += `
      <div class="cards">
        <div class="card"><h3>CPU 负载</h3>
          <div class="big" style="color:${pctColor(loadPct)}">${loadPct}<span class="unit">%</span></div>
          <div class="bar"><i style="width:${Math.min(loadPct, 100)}%;background:${pctColor(loadPct)}"></i></div>
          <div class="detail">${cpu.cores || 0} 核 · 1/5/15min：${cpu.load1 ?? 0} / ${cpu.load5 ?? 0} / ${cpu.load15 ?? 0}</div></div>
        <div class="card"><h3>内存使用</h3>
          <div class="big" style="color:${pctColor(memPct)}">${memPct}<span class="unit">%</span></div>
          <div class="bar"><i style="width:${memPct}%;background:${pctColor(memPct)}"></i></div>
          <div class="detail">${fmtBytes(mem.used)} / ${fmtBytes(mem.total)} · 可用 ${fmtBytes(mem.available)}</div></div>
        <div class="card"><h3>系统盘 ${esc(disk.mount || '')}</h3>
          <div class="big" style="color:${pctColor(disk.percent || 0)}">${disk.percent ?? 0}<span class="unit">%</span></div>
          <div class="bar"><i style="width:${disk.percent || 0}%;background:${pctColor(disk.percent || 0)}"></i></div>
          <div class="detail">${fmtBytes(disk.used)} / ${fmtBytes(disk.total)} · 剩余 ${fmtBytes(disk.available)}</div></div>
        <div class="card"><h3>网络 ${esc(net.interface || '')}</h3>
          <div class="big" style="font-size:22px">↓ ${fmtBytes(net.rx_bytes)}</div>
          <div class="detail">↑ ${fmtBytes(net.tx_bytes)} · 累计包 ${net.rx_packets ?? 0} / ${net.tx_packets ?? 0}</div></div>
      </div>
      <div class="panel"><h2>操作系统</h2><table><tbody>
        <tr><th style="width:160px">主机名</th><td>${esc(m.hostname)}</td></tr>
        <tr><th>系统</th><td>${esc(m.os?.name || '-')}</td></tr>
        <tr><th>内核 / 架构</th><td>${esc(m.os?.kernel || '-')} / ${esc(m.os?.architecture || '-')}</td></tr>
        <tr><th>运行时间</th><td>${esc(m.os?.uptime || '-')}</td></tr>
        <tr><th>采集时间</th><td>${fmtTime(m.timestamp)}</td></tr>
      </tbody></table></div>
      <div class="panel"><h2>磁盘分区</h2>
        <table><thead><tr><th>文件系统</th><th>挂载点</th><th class="num">总量</th><th class="num">已用</th><th class="num">可用</th><th class="num">使用率</th></tr></thead><tbody>
        ${(m.disks || []).map((d) => `<tr><td>${esc(d.filesystem)}</td><td>${esc(d.mount)}</td>
          <td class="num">${fmtBytes(d.total)}</td><td class="num">${fmtBytes(d.used)}</td>
          <td class="num">${fmtBytes(d.available)}</td><td class="num" style="color:${pctColor(d.percent)}">${d.percent}%</td></tr>`).join('')}
        </tbody></table></div>
      <div class="panel"><h2>网络接口</h2>
        <table><thead><tr><th>接口</th><th class="num">接收字节</th><th class="num">发送字节</th><th class="num">接收包</th><th class="num">发送包</th></tr></thead><tbody>
        ${(m.network || []).map((n) => `<tr><td>${esc(n.interface)}</td>
          <td class="num">${fmtBytes(n.rx_bytes)}</td><td class="num">${fmtBytes(n.tx_bytes)}</td>
          <td class="num">${n.rx_packets}</td><td class="num">${n.tx_packets}</td></tr>`).join('')}
        </tbody></table></div>`;
  }
  $('detailBody').innerHTML = html;
  $('detailModal').classList.remove('hidden');
}

async function refreshOne(id) {
  try {
    toast('正在采集...');
    await api(`/api/servers/${id}/refresh`, { method: 'POST' });
    await loadServers();
    if (!$('detailModal').classList.contains('hidden') && detailId === id) openDetail(id);
    toast('刷新成功');
  } catch (e) {
    toast('刷新失败: ' + e.message);
    await loadServers();
  }
}

async function refreshAll() {
  toast('正在刷新全部服务器...');
  for (const s of servers) {
    try { await api(`/api/servers/${s.id}/refresh`, { method: 'POST' }); } catch (_) {}
  }
  await loadServers();
  toast('全部刷新完成');
}

// ---------- 数据加载 ----------

async function loadServers() {
  const data = await api('/api/servers');
  servers = data.servers;
  if (currentView === 'home') renderCards();
  else renderSettings();
}

async function loadSettings() {
  const data = await api('/api/settings');
  settings = data.settings;
  $('g_default_interval').value = settings.default_interval ?? 60;
}

// ---------- 添加/编辑服务器弹窗 ----------

function openModal(server) {
  const editing = !!server;
  $('modalTitle').textContent = editing ? '编辑服务器' : '添加服务器';
  $('editId').value = editing ? server.id : '';
  $('f_name').value = editing ? server.name : '';
  $('f_host').value = editing ? server.host : '';
  $('f_port').value = editing ? server.port : 22;
  $('f_username').value = editing ? server.username : '';
  $('f_password').value = '';
  $('f_private_key').value = '';
  $('f_passphrase').value = '';
  $('f_interval').value = editing ? server.interval : (settings.default_interval ?? 60);
  $('f_enabled').checked = editing ? server.enabled : true;
  const auth = editing ? server.auth_type : 'password';
  document.querySelector(`input[name=auth][value=${auth}]`).checked = true;
  toggleAuth();
  $('formHint').textContent = editing
    ? '密码/私钥留空表示保持原值不变。'
    : `凭据会加密保存在本机；抓取间隔默认 ${settings.default_interval ?? 60} 秒。`;
  $('deleteBtn').classList.toggle('hidden', !editing);
  $('modal').classList.remove('hidden');
}

function toggleAuth() {
  const isKey = document.querySelector('input[name=auth]:checked').value === 'key';
  $('pwdFields').classList.toggle('hidden', isKey);
  $('keyFields').classList.toggle('hidden', !isKey);
}

async function saveServer() {
  const editing = !!$('editId').value;
  const auth = document.querySelector('input[name=auth]:checked').value;
  const payload = {
    name: $('f_name').value.trim(),
    host: $('f_host').value.trim(),
    port: parseInt($('f_port').value) || 22,
    username: $('f_username').value.trim(),
    auth_type: auth,
    interval: parseInt($('f_interval').value) || (settings.default_interval ?? 60),
    enabled: $('f_enabled').checked,
    password: $('f_password').value,
    private_key: $('f_private_key').value,
    passphrase: $('f_passphrase').value,
  };
  try {
    if (editing) await api(`/api/servers/${$('editId').value}`, { method: 'PUT', body: JSON.stringify(payload) });
    else await api('/api/servers', { method: 'POST', body: JSON.stringify(payload) });
    $('modal').classList.add('hidden');
    toast(editing ? '已更新' : '已添加');
    await loadServers();
  } catch (e) {
    toast('保存失败: ' + e.message);
  }
}

async function deleteServer() {
  const id = $('editId').value;
  if (!id || !confirm('确定删除这台服务器及其历史数据？')) return;
  try {
    await api(`/api/servers/${id}`, { method: 'DELETE' });
    $('modal').classList.add('hidden');
    toast('已删除');
    await loadServers();
  } catch (e) {
    toast('删除失败: ' + e.message);
  }
}

async function saveSettings() {
  const v = parseInt($('g_default_interval').value);
  if (!v || v < 5) { toast('抓取间隔必须不小于 5 秒'); return; }
  try {
    const data = await api('/api/settings', { method: 'PUT', body: JSON.stringify({ default_interval: v }) });
    settings = data.settings;
    $('g_default_interval').value = settings.default_interval;
    toast('全局设置已保存');
  } catch (e) {
    toast('保存失败: ' + e.message);
  }
}

// ---------- 事件绑定 ----------

$('addBtn').onclick = () => openModal(null);
$('addBtn2').onclick = () => openModal(null);
$('settingsBtn').onclick = () => switchView('settings');
$('backHomeBtn').onclick = () => switchView('home');
$('refreshAllBtn').onclick = refreshAll;
$('closeModal').onclick = () => $('modal').classList.add('hidden');
$('cancelBtn').onclick = () => $('modal').classList.add('hidden');
$('saveBtn').onclick = saveServer;
$('deleteBtn').onclick = deleteServer;
$('saveSettingsBtn').onclick = saveSettings;
$('closeDetail').onclick = () => $('detailModal').classList.add('hidden');
$('detailRefresh').onclick = () => refreshOne(detailId);
$('detailEdit').onclick = () => {
  const s = servers.find((x) => x.id === detailId);
  if (s) { $('detailModal').classList.add('hidden'); openModal(s); }
};
document.querySelectorAll('input[name=auth]').forEach((el) => el.onchange = toggleAuth);
setInterval(() => { $('clock').textContent = new Date().toLocaleString('zh-CN', { hour12: false }); }, 1000);
$('clock').textContent = new Date().toLocaleString('zh-CN', { hour12: false });

loadSettings().catch(() => {});
loadServers().catch((e) => toast('加载失败: ' + e.message));
setInterval(() => {
  if (!document.querySelector('.modal:not(.hidden)')) loadServers().catch(() => {});
}, 15000);
