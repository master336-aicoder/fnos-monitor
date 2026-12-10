'use strict';

const $ = (id) => document.getElementById(id);
let servers = [];
let currentId = null;
let currentMetrics = null;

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

function renderSidebar() {
  const list = $('serverList');
  list.innerHTML = '';
  if (!servers.length) {
    list.innerHTML = '<div style="color:var(--muted);padding:12px;font-size:12px">暂无服务器</div>';
    return;
  }
  servers.forEach((s) => {
    const st = s.status || {};
    const dot = st.state === 'ok' ? 'ok' : st.state === 'error' ? 'error' : '';
    const div = document.createElement('div');
    div.className = 'server-item' + (s.id === currentId ? ' active' : '');
    div.innerHTML = `
      <div class="name"><span class="dot ${dot}"></span>${esc(s.name)}</div>
      <div class="meta">${esc(s.host)}:${s.port} · ${s.interval}s</div>`;
    div.onclick = () => selectServer(s.id);
    list.appendChild(div);
  });
}

function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function selectServer(id) {
  currentId = id;
  renderSidebar();
  loadDashboard();
}

function loadDashboard() {
  const s = servers.find((x) => x.id === currentId);
  if (!s) return;
  $('empty').classList.add('hidden');
  const dash = $('dashboard');
  dash.classList.remove('hidden');
  const m = s.latest;
  const st = s.status || {};
  let html = `
    <div class="dash-head">
      <div>
        <h1>${esc(s.name)} <span class="tag ${st.state === 'ok' ? 'ok' : st.state === 'error' ? 'error' : ''}">${st.state === 'ok' ? '● 在线' : st.state === 'error' ? '● 采集失败' : '○ 未采集'}</span></h1>
        <div class="sub">${esc(s.username)}@${esc(s.host)}:${s.port} · 抓取间隔 ${s.interval}s · ${s.enabled ? '自动抓取已启用' : '自动抓取已停用'}</div>
      </div>
      <div class="head-actions">
        <button class="btn" onclick="editCurrent()">编辑</button>
        <button class="btn primary" onclick="refreshCurrent()">↻ 立即刷新</button>
      </div>
    </div>`;
  if (st.state === 'error') {
    html += `<div class="err-box">采集失败：${esc(st.error)}</div>`;
  }
  if (!m) {
    html += '<div class="panel" style="color:var(--muted)">尚无监控数据，点击「立即刷新」或等待自动抓取。</div>';
    dash.innerHTML = html;
    return;
  }
  currentMetrics = m;
  const cpu = m.cpu || {}, mem = m.memory || {};
  const loadPct = cpu.load_percent || 0;
  const memPct = mem.percent || 0;
  const disk = (m.disks || [])[0] || {};
  const net = (m.network || [])[0] || {};
  html += `
    <div class="cards">
      <div class="card">
        <h3>CPU 负载</h3>
        <div class="big" style="color:${pctColor(loadPct)}">${loadPct}<span class="unit">%</span></div>
        <div class="bar"><i style="width:${Math.min(loadPct, 100)}%;background:${pctColor(loadPct)}"></i></div>
        <div class="detail">${cpu.cores || 0} 核 · 1/5/15min 负载：${cpu.load1 ?? 0} / ${cpu.load5 ?? 0} / ${cpu.load15 ?? 0}</div>
      </div>
      <div class="card">
        <h3>内存使用</h3>
        <div class="big" style="color:${pctColor(memPct)}">${memPct}<span class="unit">%</span></div>
        <div class="bar"><i style="width:${memPct}%;background:${pctColor(memPct)}"></i></div>
        <div class="detail">${fmtBytes(mem.used)} / ${fmtBytes(mem.total)} · 可用 ${fmtBytes(mem.available)}</div>
      </div>
      <div class="card">
        <h3>系统盘 ${esc(disk.mount || '')}</h3>
        <div class="big" style="color:${pctColor(disk.percent || 0)}">${disk.percent ?? 0}<span class="unit">%</span></div>
        <div class="bar"><i style="width:${disk.percent || 0}%;background:${pctColor(disk.percent || 0)}"></i></div>
        <div class="detail">${fmtBytes(disk.used)} / ${fmtBytes(disk.total)} · 剩余 ${fmtBytes(disk.available)}</div>
      </div>
      <div class="card">
        <h3>网络 ${esc(net.interface || '')}</h3>
        <div class="big" style="font-size:22px">↓ ${fmtBytes(net.rx_bytes)}</div>
        <div class="detail">↑ ${fmtBytes(net.tx_bytes)} · 累计收发包 ${net.rx_packets ?? 0} / ${net.tx_packets ?? 0}</div>
      </div>
    </div>
    <div class="panel">
      <h2>操作系统</h2>
      <table><tbody>
        <tr><th style="width:160px">主机名</th><td>${esc(m.hostname)}</td></tr>
        <tr><th>系统</th><td>${esc(m.os?.name || '-')}</td></tr>
        <tr><th>内核 / 架构</th><td>${esc(m.os?.kernel || '-')} / ${esc(m.os?.architecture || '-')}</td></tr>
        <tr><th>运行时间</th><td>${esc(m.os?.uptime || '-')}</td></tr>
        <tr><th>采集时间</th><td>${fmtTime(m.timestamp)}</td></tr>
      </tbody></table>
    </div>
    <div class="panel">
      <h2>磁盘分区</h2>
      <table><thead><tr><th>文件系统</th><th>挂载点</th><th class="num">总量</th><th class="num">已用</th><th class="num">可用</th><th class="num">使用率</th></tr></thead><tbody>
      ${(m.disks || []).map((d) => `<tr>
        <td>${esc(d.filesystem)}</td><td>${esc(d.mount)}</td>
        <td class="num">${fmtBytes(d.total)}</td><td class="num">${fmtBytes(d.used)}</td>
        <td class="num">${fmtBytes(d.available)}</td><td class="num" style="color:${pctColor(d.percent)}">${d.percent}%</td>
      </tr>`).join('')}
      </tbody></table>
    </div>
    <div class="panel">
      <h2>网络接口</h2>
      <table><thead><tr><th>接口</th><th class="num">接收字节</th><th class="num">发送字节</th><th class="num">接收包</th><th class="num">发送包</th></tr></thead><tbody>
      ${(m.network || []).map((n) => `<tr>
        <td>${esc(n.interface)}</td>
        <td class="num">${fmtBytes(n.rx_bytes)}</td><td class="num">${fmtBytes(n.tx_bytes)}</td>
        <td class="num">${n.rx_packets}</td><td class="num">${n.tx_packets}</td>
      </tr>`).join('')}
      </tbody></table>
    </div>`;
  dash.innerHTML = html;
}

async function refreshCurrent() {
  try {
    toast('正在采集...');
    await api(`/api/servers/${currentId}/refresh`, { method: 'POST' });
    await loadServers();
    selectServer(currentId);
    toast('刷新成功');
  } catch (e) {
    toast('刷新失败: ' + e.message);
    await loadServers();
    selectServer(currentId);
  }
}

function editCurrent() {
  openModal(servers.find((x) => x.id === currentId));
}

async function loadServers() {
  const data = await api('/api/servers');
  servers = data.servers;
  if (!servers.some((s) => s.id === currentId)) currentId = servers[0]?.id || null;
  renderSidebar();
  if (currentId) loadDashboard();
  else {
    $('dashboard').classList.add('hidden');
    $('empty').classList.remove('hidden');
  }
}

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
  $('f_interval').value = editing ? server.interval : 60;
  $('f_enabled').checked = editing ? server.enabled : true;
  const auth = editing ? server.auth_type : 'password';
  document.querySelector(`input[name=auth][value=${auth}]`).checked = true;
  toggleAuth();
  $('formHint').textContent = editing
    ? '密码/私钥留空表示保持原值不变。'
    : '凭据会加密保存在本机，不会在接口中明文返回。';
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
    interval: parseInt($('f_interval').value) || 60,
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
    if (currentId === id) currentId = null;
    toast('已删除');
    await loadServers();
  } catch (e) {
    toast('删除失败: ' + e.message);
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

$('addBtn').onclick = () => openModal(null);
$('closeModal').onclick = () => $('modal').classList.add('hidden');
$('cancelBtn').onclick = () => $('modal').classList.add('hidden');
$('saveBtn').onclick = saveServer;
$('deleteBtn').onclick = deleteServer;
$('refreshAllBtn').onclick = refreshAll;
document.querySelectorAll('input[name=auth]').forEach((el) => el.onchange = toggleAuth);
setInterval(() => { $('clock').textContent = new Date().toLocaleString('zh-CN', { hour12: false }); }, 1000);
$('clock').textContent = new Date().toLocaleString('zh-CN', { hour12: false });

loadServers().catch((e) => toast('加载失败: ' + e.message));
setInterval(() => { if (!document.querySelector('.modal:not(.hidden)')) loadServers().catch(() => {}); }, 15000);
