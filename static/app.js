let authToken = localStorage.getItem('pp_token') || '';
let selectedPdfs = new Set();
let currentBrowseDir = '';
let lastNotifId = '';
let enabledModules = { clipboard: true, otp: true, airdrop: true, remote: true, files: true, ai: true };

function authHeaders(extra = {}) {
  const h = { ...extra };
  if (authToken) h['Authorization'] = 'Bearer ' + authToken;
  return h;
}

async function api(url, opts = {}) {
  opts.headers = authHeaders(opts.headers || {});
  const res = await fetch(url, opts);
  if (res.status === 401) {
    showLock();
    throw new Error('Login required');
  }
  return res.json();
}

function showToast(msg, ms = 2600) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add('hidden'), ms);
}

function openLightbox(src) {
  if (!src) return;
  document.getElementById('lightboxImg').src = src;
  document.getElementById('lightbox').classList.remove('hidden');
}

function showLock() {
  document.getElementById('lockScreen').classList.remove('hidden');
  document.getElementById('appShell').classList.add('hidden');
}

function showApp() {
  document.getElementById('lockScreen').classList.add('hidden');
  document.getElementById('appShell').classList.remove('hidden');
}

async function initAuth() {
  const params = new URLSearchParams(window.location.search);
  const pair = params.get('pair');
  if (pair) {
    try {
      const r = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pair_token: pair }),
      });
      const d = await r.json();
      if (d.ok && d.token) {
        authToken = d.token;
        localStorage.setItem('pp_token', authToken);
        history.replaceState({}, '', '/');
        showApp();
        await bootApp();
        return;
      }
    } catch {}
  }

  try {
    const r = await fetch('/api/auth/check', { headers: authHeaders() });
    const d = await r.json();
    if (d.authenticated) {
      showApp();
      await bootApp();
      return;
    }
  } catch {}
  showLock();
}

document.getElementById('pinLoginBtn').addEventListener('click', async () => {
  const pin = document.getElementById('pinInput').value.trim();
  const err = document.getElementById('pinError');
  err.textContent = '';
  try {
    const r = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) {
      err.textContent = d.detail || 'Invalid PIN';
      return;
    }
    authToken = d.token;
    localStorage.setItem('pp_token', authToken);
    showApp();
    await bootApp();
  } catch (e) {
    err.textContent = 'Connection error';
  }
});

document.getElementById('pinInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') document.getElementById('pinLoginBtn').click();
});

// Tab switching
document.querySelectorAll('.nav-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b === btn));
    document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === 'tab-' + tab));
    if (tab === 'remote' && enabledModules.remote) refreshLiveScreen();
    if (tab === 'system') { refreshVitals(); loadSettings(); }
    if (tab === 'files' && enabledModules.files && !currentBrowseDir) browseFolder('');
  });
});

function openSettingsSheet() {
  document.getElementById('settingsSheet').classList.remove('hidden');
  refreshVitals();
  loadSettings();
}

function closeSettingsSheet() {
  document.getElementById('settingsSheet').classList.add('hidden');
}

function checkInstallBanner() {
  const banner = document.getElementById('installBanner');
  if (!banner) return;
  const isStandalone = window.navigator.standalone === true || window.matchMedia('(display-mode: standalone)').matches;
  if (isStandalone || localStorage.getItem('pp_hide_install') === '1') return;
  const ua = navigator.userAgent || '';
  const txt = document.getElementById('installText');
  if (/iPhone|iPad|iPod/i.test(ua)) {
    txt.innerHTML = '📱 点底部 分享 <strong>↑</strong> → <strong>Add to Home Screen</strong>，秒变桌面独立 App';
  } else if (/Android/i.test(ua)) {
    txt.innerHTML = '📱 点浏览器菜单 <strong>⋮</strong> → <strong>添加到主屏幕</strong>，秒变桌面独立 App';
  } else {
    return;
  }
  banner.classList.remove('hidden');
}

function dismissInstallBanner() {
  localStorage.setItem('pp_hide_install', '1');
  const b = document.getElementById('installBanner');
  if (b) b.classList.add('hidden');
}

function applyEnabledModules(en, modList = null) {
  enabledModules = { ...enabledModules, ...(en || {}) };
  const showRemote = !!enabledModules.remote;
  const showFilesTab = !!(enabledModules.files || enabledModules.clipboard || enabledModules.airdrop);
  const showAi = !!enabledModules.ai;

  const btnRemote = document.querySelector('.nav-btn[data-tab="remote"]');
  const btnFiles = document.querySelector('.nav-btn[data-tab="files"]');
  const btnChat = document.querySelector('.nav-btn[data-tab="chat"]');
  if (btnRemote) btnRemote.classList.toggle('hidden', !showRemote);
  if (btnFiles) btnFiles.classList.toggle('hidden', !showFilesTab);
  if (btnChat) btnChat.classList.toggle('hidden', !showAi);

  document.getElementById('openLiveBtn')?.classList.toggle('hidden', !showAi);
  document.getElementById('providerPill')?.classList.toggle('hidden', !showAi);
  document.getElementById('cardClipboard')?.classList.toggle('hidden', !enabledModules.clipboard);
  document.getElementById('cardUploadDrop')?.classList.toggle('hidden', !(enabledModules.files || enabledModules.airdrop));
  document.getElementById('btnPhotosPdf')?.classList.toggle('hidden', !enabledModules.files);
  document.getElementById('rowRecentPdf')?.classList.toggle('hidden', !enabledModules.files);
  document.getElementById('cardFileFinder')?.classList.toggle('hidden', !enabledModules.files);
  document.getElementById('secTgSettings')?.classList.toggle('hidden', !showAi);

  // If current active tab was just disabled, automatically switch to first visible tab
  const curBtn = document.querySelector('.nav-btn.active');
  if (!curBtn || curBtn.classList.contains('hidden')) {
    const firstVis = document.querySelector('.nav-btn:not(.hidden)');
    if (firstVis) firstVis.click();
  }

  // Render mobile module toggles inside ⚙️ Settings drawer
  const mBox = document.getElementById('mobileModulesList');
  if (mBox && Array.isArray(modList)) {
    mBox.innerHTML = modList.map((m) => `
      <div class="list-item">
        <div class="list-item-main">
          <div class="list-item-name">${m.icon} ${escapeHtml(m.zh_name)} ${m.installed ? '' : '<span style="color:var(--amber);font-size:11px;">(未装依赖)</span>'}</div>
          <div class="list-item-sub">${escapeHtml(m.zh_desc)}</div>
        </div>
        ${m.installed
          ? `<button class="btn btn-sm ${m.enabled ? 'btn-emerald' : ''}" onclick="toggleMobileModule('${m.id}', ${!m.enabled})">${m.enabled ? '已开' : '已关'}</button>`
          : '<span style="font-size:11px;color:var(--muted);">请在电脑端安装</span>'}
      </div>
    `).join('');
  }
}

async function toggleMobileModule(modId, enabled) {
  const d = await api('/api/modules/toggle', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ module_id: modId, enabled }),
  });
  if (d.ok) {
    showToast(enabled ? `✅ 已开启 ${modId}` : `⏸ 已关闭 ${modId}`);
    await loadSettings();
  }
}

async function bootApp() {
  checkInstallBanner();
  await loadSettings();
  const tasks = [refreshVitals()];
  if (enabledModules.ai) tasks.push(loadChatHistory());
  if (enabledModules.files) tasks.push(loadQuickFolders());
  await Promise.all(tasks);
  initTrackpad();
  setInterval(pollApprovalsAndNotifications, 6000);
}

// ---------- AI CHAT ----------

function downloadUrl(path) {
  const q = new URLSearchParams({ path });
  if (authToken) q.set('token', authToken);
  return '/api/files/download?' + q.toString();
}

function shotUrl(id) {
  return '/api/shots/' + encodeURIComponent(id) + (authToken ? '?token=' + encodeURIComponent(authToken) : '');
}

function renderMessage(m) {
  const div = document.createElement('div');
  div.className = 'msg ' + (m.role === 'user' ? 'msg-user' : 'msg-assistant');
  div.textContent = m.content || '';

  const meta = m.meta || m.attachments || {};
  (meta.screenshots || []).forEach((s) => {
    const img = document.createElement('img');
    img.className = 'msg-att-img';
    img.src = shotUrl(s.id);
    img.onclick = () => openLightbox(img.src);
    div.appendChild(img);
  });

  (meta.files || []).forEach((f) => {
    const box = document.createElement('div');
    box.className = 'msg-att-file';
    box.innerHTML = `<div style="min-width:0;flex:1;"><div class="list-item-name">📎 ${escapeHtml(f.name)}</div><div class="list-item-sub">${f.size_mb ?? ''} MB</div></div>`;
    const a = document.createElement('a');
    a.className = 'btn btn-primary btn-sm';
    a.href = downloadUrl(f.path);
    a.textContent = 'Download';
    box.appendChild(a);
    div.appendChild(box);
  });

  if (meta.tools_used && meta.tools_used.length) {
    const tm = document.createElement('div');
    tm.className = 'msg-meta';
    tm.textContent = '⚡ Used: ' + meta.tools_used.map((t) => t.name).join(', ');
    div.appendChild(tm);
  }
  return div;
}

async function loadChatHistory() {
  const d = await api('/api/chat/history');
  const box = document.getElementById('chatMessages');
  box.innerHTML = '';
  if (!d.messages || !d.messages.length) {
    box.appendChild(renderMessage({
      role: 'assistant',
      content: '你好！我是运行在你电脑本地的 PocketPilot AI 助手。直接点上面的快捷气泡，或打字/语音让我找文件、总结 PDF、看电脑屏幕、调音量和场景！',
    }));
  } else {
    d.messages.forEach((m) => box.appendChild(renderMessage(m)));
  }
  box.scrollTop = box.scrollHeight;
}

async function sendChat(customText = null) {
  const inp = document.getElementById('chatInput');
  const txt = (customText ?? inp.value).trim();
  if (!txt) return;
  if (customText === null) inp.value = '';

  const box = document.getElementById('chatMessages');
  box.appendChild(renderMessage({ role: 'user', content: txt }));
  const thinking = renderMessage({ role: 'assistant', content: '⏳ Thinking & checking your laptop...' });
  box.appendChild(thinking);
  box.scrollTop = box.scrollHeight;

  try {
    const d = await api('/api/chat/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: txt }),
    });
    thinking.replaceWith(renderMessage({ role: 'assistant', content: d.reply, meta: d.attachments }));
    if (d.attachments?.approvals?.length) renderApprovalBar(d.attachments.approvals);
  } catch (e) {
    thinking.textContent = '⚠️ Error: ' + e.message;
  }
  box.scrollTop = box.scrollHeight;
}

document.getElementById('chatSendBtn').addEventListener('click', () => sendChat());
document.getElementById('chatInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') sendChat();
});
document.querySelectorAll('.chip').forEach((c) => {
  c.addEventListener('click', () => sendChat(c.dataset.prompt));
});

// Phone Voice Input (Web Speech API)
document.getElementById('voiceBtn').addEventListener('click', () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    showToast('Use your phone keyboard mic icon for voice input!');
    document.getElementById('chatInput').focus();
    return;
  }
  const rec = new SR();
  rec.lang = 'en-US';
  rec.interimResults = false;
  showToast('🎤 Listening...');
  rec.onresult = (ev) => {
    const said = ev.results[0][0].transcript;
    document.getElementById('chatInput').value = said;
    sendChat(said);
  };
  rec.onerror = () => showToast('Voice input cancelled (you can also use your phone keyboard mic!)');
  rec.start();
});

async function clearChat() {
  await api('/api/chat/clear', { method: 'POST' });
  await loadChatHistory();
  showToast('Chat history cleared');
}

// ---------- APPROVAL GATE & NOTIFICATIONS ----------

function renderApprovalBar(items) {
  const bar = document.getElementById('approvalBar');
  if (!items || !items.length) {
    bar.classList.add('hidden');
    bar.innerHTML = '';
    return;
  }
  bar.classList.remove('hidden');
  bar.innerHTML = items.map((a) => `
    <div class="approval-item">
      <div class="approval-text">
        <strong>🛡️ ${escapeHtml(a.title)}</strong>
        <span>${escapeHtml(a.description)}</span>
      </div>
      <div class="approval-btns">
        <button class="btn btn-emerald btn-sm" onclick="decideApproval('${a.id}', true)">Approve</button>
        <button class="btn btn-danger btn-sm" onclick="decideApproval('${a.id}', false)">Cancel</button>
      </div>
    </div>
  `).join('');
}

async function decideApproval(id, approve) {
  const d = await api(`/api/approvals/${id}/${approve ? 'approve' : 'deny'}`, { method: 'POST' });
  showToast(approve ? (d.ok ? '✅ Approved & executed!' : '⚠️ ' + d.error) : '❌ Cancelled');
  pollApprovalsAndNotifications();
  refreshVitals();
}

async function pollApprovalsAndNotifications() {
  try {
    const [ap, ws] = await Promise.all([api('/api/approvals'), api('/api/watcher/state')]);
    renderApprovalBar(ap.pending || []);
    const notifs = ws.notifications || [];
    if (notifs.length && notifs[0].id !== lastNotifId) {
      if (lastNotifId !== '') showToast(`${notifs[0].title}: ${notifs[0].message}`, 5000);
      lastNotifId = notifs[0].id;
    }
    renderWatcherList(ws);
  } catch {}
}

// ---------- REMOTE, SCENES, SCREEN & TRACKPAD ----------

async function triggerScene(scene) {
  const d = await api('/api/control/scene', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scene }),
  });
  if (d.ok) showToast(`✨ ${d.scene}: ${(d.steps || []).join(' · ')}`, 3600);
  else showToast('⚠️ ' + d.error);
}

function refreshLiveScreen() {
  const img = document.getElementById('liveScreenImg');
  img.src = '/api/screen/live?w=1080&q=68&t=' + Date.now() + (authToken ? '&token=' + encodeURIComponent(authToken) : '');
}

let volDebounce, brightDebounce;
document.getElementById('volSlider').addEventListener('input', (e) => {
  const val = parseInt(e.target.value, 10);
  document.getElementById('volVal').textContent = val + '%';
  clearTimeout(volDebounce);
  volDebounce = setTimeout(() => {
    api('/api/control/volume', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ level: val }),
    });
  }, 120);
});

document.getElementById('brightSlider').addEventListener('input', (e) => {
  const val = parseInt(e.target.value, 10);
  document.getElementById('brightVal').textContent = val + '%';
  clearTimeout(brightDebounce);
  brightDebounce = setTimeout(() => {
    api('/api/control/brightness', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ level: val }),
    });
  }, 150);
});

async function sendMedia(action) {
  await api('/api/control/media', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  });
}

async function sendClick(button, dbl) {
  await api('/api/control/mouse/click', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ button, double: dbl }),
  });
}

async function sendScroll(delta) {
  await api('/api/control/mouse/scroll', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ delta }),
  });
}

async function sendType(pressEnter) {
  const inp = document.getElementById('kbInput');
  const txt = inp.value;
  if (!txt && !pressEnter) return;
  await api('/api/control/keyboard/type', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: txt, press_enter: pressEnter }),
  });
  inp.value = '';
}

async function sendKey(key) {
  await api('/api/control/keyboard/key', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key }),
  });
}

function initTrackpad() {
  const pad = document.getElementById('trackpad');
  if (!pad || pad.dataset.bound) return;
  pad.dataset.bound = '1';
  let active = false, lastX = 0, lastY = 0, moved = 0, pendingDx = 0, pendingDy = 0, raf = false;

  function flushMove() {
    raf = false;
    if (Math.abs(pendingDx) < 0.5 && Math.abs(pendingDy) < 0.5) return;
    const dx = pendingDx * 1.85;
    const dy = pendingDy * 1.85;
    pendingDx = 0; pendingDy = 0;
    api('/api/control/mouse/move', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dx, dy }),
    }).catch(() => {});
  }

  pad.addEventListener('pointerdown', (e) => {
    active = true; moved = 0; lastX = e.clientX; lastY = e.clientY;
    pad.setPointerCapture(e.pointerId);
  });
  pad.addEventListener('pointermove', (e) => {
    if (!active) return;
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX; lastY = e.clientY;
    moved += Math.hypot(dx, dy);
    pendingDx += dx; pendingDy += dy;
    if (!raf) { raf = true; setTimeout(flushMove, 35); }
  });
  pad.addEventListener('pointerup', () => {
    if (active && moved < 8) sendClick('left', false);
    active = false;
  });
  pad.addEventListener('pointercancel', () => { active = false; });
}

async function openTarget(target) {
  const d = await api('/api/control/open', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ target }),
  });
  showToast(d.ok ? '🚀 Opened on laptop!' : '⚠️ ' + d.error);
}

async function openCustomUrl() {
  const inp = document.getElementById('openUrlInput');
  let u = inp.value.trim();
  if (!u) return;
  if (!u.startsWith('http://') && !u.startsWith('https://')) u = 'https://' + u;
  await openTarget(u);
  inp.value = '';
}

async function sendPower(action, delay) {
  const d = await api('/api/control/power', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, delay_minutes: delay }),
  });
  if (d.requires_approval) {
    renderApprovalBar([d.approval]);
    showToast('🛡️ Tap Approve at the top to confirm');
  } else {
    showToast(d.message || (d.ok ? 'Done!' : '⚠️ ' + d.error));
  }
}

// ---------- FILES, CLIPBOARD & PDF MAGIC ----------

async function pushClipboard() {
  const inp = document.getElementById('clipInput');
  const text = inp.value;
  if (!text) return;
  await api('/api/clipboard', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  showToast('📋 Copied to your laptop clipboard!');
  inp.value = '';
}

async function pullClipboard() {
  const d = await api('/api/clipboard');
  if (!d.ok) return showToast('⚠️ ' + d.error);
  const txt = d.text || '(Clipboard is empty)';
  document.getElementById('clipInput').value = txt;
  try { await navigator.clipboard.writeText(txt); showToast('📥 Laptop clipboard copied to your phone!'); }
  catch { showToast('📥 Grabbed laptop clipboard into box above!'); }
}

async function uploadFiles(makePdf) {
  const inp = document.getElementById('uploadInput');
  if (!inp.files.length) return showToast('Pick 1+ photos or files first!');
  const fd = new FormData();
  for (const f of inp.files) fd.append('files', f);
  fd.append('make_pdf', makePdf ? 'true' : 'false');
  showToast(makePdf ? '📚 Uploading & creating PDF...' : '⬆️ Sending to laptop...');
  const res = await fetch('/api/files/upload', { method: 'POST', headers: authHeaders(), body: fd });
  const d = await res.json();
  inp.value = '';
  if (d.ok) {
    if (d.pdf && d.pdf.ok) showToast(`✅ Saved & created ${d.pdf.output_name} (${d.pdf.pages}p)!`, 4000);
    else showToast(`✅ Sent ${d.saved.length} file(s) to Downloads\\PocketPilot Drop!`);
    browseFolder(d.dest);
  } else {
    showToast('⚠️ Upload failed');
  }
}

async function convertRecentDropPhotos() {
  const d = await api('/api/pdf/from-photos', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  if (d.ok) {
    showToast(`📚 Created ${d.output_name} (${d.pages} pages)!`, 4000);
    browseFolder(d.output_path.substring(0, d.output_path.lastIndexOf('\\')));
  } else showToast('⚠️ ' + d.error);
}

async function loadQuickFolders() {
  const d = await api('/api/files/quick');
  const box = document.getElementById('quickFolders');
  box.innerHTML = (d.folders || []).map((f) =>
    `<button class="btn btn-sm" onclick="browseFolder('${escapeJs(f.path)}')">${escapeHtml(f.label)}</button>`
  ).join('');
}

async function browseFolder(path) {
  const q = path ? '?path=' + encodeURIComponent(path) : '';
  const d = await api('/api/files/list' + q);
  if (!d.ok) return showToast('⚠️ ' + d.error);
  currentBrowseDir = d.path;
  document.getElementById('currentPathBar').textContent = d.path;
  renderFileItems(d.items || [], d.parent);
}

async function searchPcFiles() {
  const q = document.getElementById('fileSearchInput').value.trim();
  if (!q) return browseFolder('');
  const d = await api('/api/files/search?q=' + encodeURIComponent(q));
  document.getElementById('currentPathBar').textContent = `Search results for "${q}" (${(d.results || []).length})`;
  renderFileItems((d.results || []).map((r) => ({ ...r, is_dir: false })), null);
}

document.getElementById('fileSearchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') searchPcFiles();
});

function renderFileItems(items, parentPath) {
  const list = document.getElementById('fileList');
  list.innerHTML = '';
  if (parentPath) {
    const up = document.createElement('div');
    up.className = 'list-item';
    up.innerHTML = `<div class="list-item-main" style="cursor:pointer;" onclick="browseFolder('${escapeJs(parentPath)}')"><div class="list-item-name">⬅️ .. (Up one folder)</div></div>`;
    list.appendChild(up);
  }
  if (!items.length) {
    list.innerHTML += '<p style="font-size:13px;color:var(--muted);text-align:center;">No files here.</p>';
    return;
  }
  items.forEach((it) => {
    const row = document.createElement('div');
    row.className = 'list-item';
    if (it.is_dir) {
      row.innerHTML = `
        <div class="list-item-main" style="cursor:pointer;" onclick="browseFolder('${escapeJs(it.path)}')">
          <div class="list-item-name">📁 ${escapeHtml(it.name)}</div>
          <div class="list-item-sub">${it.modified || ''}</div>
        </div>`;
    } else {
      const isPdf = (it.ext || '').toLowerCase() === '.pdf';
      const isDoc = ['.pdf', '.docx', '.pptx', '.txt', '.md', '.py'].includes((it.ext || '').toLowerCase());
      const checked = selectedPdfs.has(it.path) ? 'checked' : '';
      row.innerHTML = `
        ${isPdf ? `<input type="checkbox" ${checked} onchange="togglePdfSelect('${escapeJs(it.path)}', this.checked)" />` : ''}
        <div class="list-item-main">
          <div class="list-item-name">📄 ${escapeHtml(it.name)}</div>
          <div class="list-item-sub">${it.size_mb ?? 0} MB · ${it.folder ? it.folder + ' · ' : ''}${it.modified || ''}</div>
        </div>
        <div class="row">
          ${isDoc ? `<button class="btn btn-sm" title="AI Summarize" onclick="askAiSummarize('${escapeJs(it.path)}','${escapeJs(it.name)}')">🤖</button>` : ''}
          ${isPdf ? `<button class="btn btn-sm" title="Compress PDF" onclick="compressOnePdf('${escapeJs(it.path)}')">🗜️</button>` : ''}
          <a class="btn btn-primary btn-sm" href="${downloadUrl(it.path)}">⬇️</a>
        </div>`;
    }
    list.appendChild(row);
  });
}

function togglePdfSelect(path, checked) {
  if (checked) selectedPdfs.add(path);
  else selectedPdfs.delete(path);
  const btn = document.getElementById('mergePdfBtn');
  if (selectedPdfs.size >= 2) {
    btn.classList.remove('hidden');
    btn.textContent = `Merge ${selectedPdfs.size} PDFs`;
  } else {
    btn.classList.add('hidden');
  }
}

async function mergeSelectedPdfs() {
  const paths = Array.from(selectedPdfs);
  const d = await api('/api/pdf/merge', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paths }),
  });
  if (d.ok) {
    selectedPdfs.clear();
    document.getElementById('mergePdfBtn').classList.add('hidden');
    showToast(`✅ Merged into ${d.output_name} (${d.pages} pages)!`, 4000);
  } else showToast('⚠️ ' + d.error);
}

async function compressOnePdf(path) {
  showToast('🗜️ Compressing PDF locally...');
  const d = await api('/api/pdf/compress', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  });
  if (d.ok) showToast(`✅ Saved ${d.output_name} (${d.orig_mb} → ${d.new_mb} MB, -${d.saved_pct}%)`, 4500);
  else showToast('⚠️ ' + d.error);
}

function askAiSummarize(path, name) {
  document.querySelector('.nav-btn[data-tab="chat"]').click();
  sendChat(`Read "${path}" and give me clear bullet-point summary notes of ${name}`);
}

// ---------- SYSTEM, WATCHER & SETTINGS ----------

async function refreshVitals() {
  try {
    const d = await api('/api/system/vitals');
    const v = d.vitals;
    document.getElementById('stCpu').textContent = v.cpu_pct + '%';
    document.getElementById('stRam').textContent = `${v.ram_used_gb}/${v.ram_total_gb}G`;
    document.getElementById('stGpu').textContent = v.gpu?.available ? `${v.gpu.temp_c}°C` : 'N/A';
    document.getElementById('stBat').textContent = v.battery_pct !== null ? `${v.battery_pct}%${v.battery_plugged ? '⚡' : ''}` : 'AC';
    document.getElementById('stDisk').textContent = v.disk_free_gb + ' GB';
    const mb = document.getElementById('miniBat');
    const mr = document.getElementById('miniRam');
    const md = document.getElementById('miniDisk');
    if (mb) mb.textContent = v.battery_pct !== null ? `🔋 ${v.battery_pct}%${v.battery_plugged ? '⚡' : ''}` : '🔌 接电中';
    if (mr) mr.textContent = `🧠 ${v.ram_pct}%`;
    if (md) md.textContent = `💾 ${v.disk_free_gb}G 空`;

    if (v.volume) {
      document.getElementById('volSlider').value = v.volume.level;
      document.getElementById('volVal').textContent = v.volume.level + '%';
    }
    if (v.brightness !== null && v.brightness !== undefined) {
      document.getElementById('brightSlider').value = v.brightness;
      document.getElementById('brightVal').textContent = v.brightness + '%';
    }

    const plist = document.getElementById('procList');
    plist.innerHTML = (d.top_processes || []).slice(0, 10).map((p) => `
      <div class="list-item">
        <div class="list-item-main">
          <div class="list-item-name">${escapeHtml(p.name)}</div>
          <div class="list-item-sub">${p.ram_mb} MB · ${p.count} proc(s)</div>
        </div>
        ${p.protected ? '<span style="font-size:11px;color:var(--muted);">System</span>' : `<button class="btn btn-danger btn-sm" onclick="requestKill('${escapeJs(p.name)}')">End</button>`}
      </div>
    `).join('');

    renderApprovalBar(d.pending_approvals || []);
    renderWatcherList(d.watcher_state || {});
  } catch {}
}

async function requestKill(name) {
  const d = await api('/api/control/kill', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ app_name: name }),
  });
  if (d.requires_approval) {
    renderApprovalBar([d.approval]);
    showToast(`🛡️ Tap Approve at top to close ${name}`);
  }
}

async function requestTempClean() {
  const d = await api('/api/cleaner/request', { method: 'POST' });
  if (d.requires_approval) {
    renderApprovalBar([d.approval]);
    showToast('🛡️ Tap Approve at top to clean temp files');
  }
}

function renderWatcherList(ws) {
  const box = document.getElementById('watcherList');
  if (!box) return;
  const parts = [];
  (ws.watchers || []).forEach((w) => {
    parts.push(`<div class="list-item"><div class="list-item-main"><div class="list-item-name">⏱️ Watching: ${escapeHtml(w.label)}</div><div class="list-item-sub">Notifies when idle${w.auto_sleep ? ' + Auto-Sleep' : ''}</div></div><button class="btn btn-danger btn-sm" onclick="cancelWatcher('${w.id}')">Stop</button></div>`);
  });
  (ws.reminders || []).forEach((r) => {
    const mins = Math.ceil((r.remaining_sec || 0) / 60);
    parts.push(`<div class="list-item"><div class="list-item-main"><div class="list-item-name">⏰ ${escapeHtml(r.message)}</div><div class="list-item-sub">In ~${mins} min (${r.due_str})</div></div><button class="btn btn-danger btn-sm" onclick="cancelReminder('${r.id}')">Cancel</button></div>`);
  });
  box.innerHTML = parts.join('');
}

async function startWatcher(autoSleep) {
  const label = document.getElementById('watchLabel').value.trim() || 'Laptop Task';
  await api('/api/watcher/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ label, auto_sleep: autoSleep }),
  });
  document.getElementById('watchLabel').value = '';
  showToast('⏱️ Watching your laptop — will alert you when done!');
  pollApprovalsAndNotifications();
}

async function cancelWatcher(id) {
  await api('/api/watcher/' + id, { method: 'DELETE' });
  pollApprovalsAndNotifications();
}

async function addReminder() {
  const message = document.getElementById('remText').value.trim();
  const minutes = parseFloat(document.getElementById('remMin').value || '15');
  if (!message) return;
  await api('/api/reminders', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, minutes }),
  });
  document.getElementById('remText').value = '';
  showToast(`⏰ Reminder set for ${minutes} min!`);
  pollApprovalsAndNotifications();
}

async function cancelReminder(id) {
  await api('/api/reminders/' + id, { method: 'DELETE' });
  pollApprovalsAndNotifications();
}

async function loadSettings() {
  const d = await api('/api/settings');
  const c = d.config;
  if (d.enabled_modules) applyEnabledModules(d.enabled_modules, d.modules);
  document.getElementById('cfgProvider').value = c.ai_provider || 'ollama';
  document.getElementById('cfgOllamaModel').value = c.ollama_model || 'qwen2.5:3b';
  document.getElementById('providerPill').textContent = c.ai_provider === 'ollama' ? `Ollama · ${c.ollama_model}` : c.ai_provider.toUpperCase();

  const tg = d.telegram || {};
  document.getElementById('tgStatusLine').textContent = tg.running
    ? `✅ Connected to @${tg.bot_username} (Locked to ID: ${tg.allowed_user_id})`
    : (tg.enabled ? `⚠️ ${tg.last_error || 'Connecting...'}` : 'Not connected yet — paste @BotFather token below');

  const grid = document.getElementById('launcherGrid');
  grid.innerHTML = (c.launchers || []).map((l) =>
    `<button class="btn btn-sm" style="flex-direction:column;padding:10px 4px;" onclick="openTarget('${escapeJs(l.id)}')">
      <span style="font-size:18px;">${l.icon}</span>
      <span style="font-size:11px;">${escapeHtml(l.name)}</span>
    </button>`
  ).join('');
}

async function saveSettings() {
  const body = {
    ai_provider: document.getElementById('cfgProvider').value,
    ollama_model: document.getElementById('cfgOllamaModel').value.trim() || 'qwen2.5:3b',
  };
  const gk = document.getElementById('cfgGeminiKey').value.trim();
  const qk = document.getElementById('cfgGroqKey').value.trim();
  const np = document.getElementById('cfgPin').value.trim();
  if (gk) body.gemini_api_key = gk;
  if (qk) body.groq_api_key = qk;
  if (np) body.pin = np;

  const d = await api('/api/settings', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (d.ok) {
    document.getElementById('cfgGeminiKey').value = '';
    document.getElementById('cfgGroqKey').value = '';
    document.getElementById('cfgPin').value = '';
    showToast('✅ Settings saved!');
    loadSettings();
  }
}

async function detectTelegramFromPhone() {
  const tok = document.getElementById('cfgTgToken').value.trim();
  if (!tok) return showToast('Paste your @BotFather token first!');
  showToast('⏳ Open your bot in Telegram & tap START now (35s)...', 6000);
  const d = await api('/api/telegram/detect', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ bot_token: tok }),
  });
  if (d.ok) {
    showToast(`✅ Paired with @${d.bot_username}!`, 4000);
    loadSettings();
  } else {
    showToast('⚠️ ' + d.error, 5000);
  }
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function escapeJs(s) {
  return String(s ?? '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
}

// ---------- LIVE CONTINUOUS VOICE SESSION ----------
let liveActive = false;
let liveRec = null;
let liveBusy = false;
let liveTtsEnabled = true;

function openLiveOverlay() {
  document.getElementById('liveOverlay').classList.remove('hidden');
}

function closeLiveOverlay() {
  stopLiveSession();
  document.getElementById('liveOverlay').classList.add('hidden');
}

function toggleLiveTts() {
  liveTtsEnabled = !liveTtsEnabled;
  document.getElementById('liveTtsBtn').textContent = liveTtsEnabled ? '🔊 播报开' : '🔇 静音';
}

function speakLiveReply(text) {
  if (!liveTtsEnabled || !('speechSynthesis' in window)) return;
  try {
    window.speechSynthesis.cancel();
    const clean = String(text || '').replace(/[*`#_~>]/g, '').replace(/https?:\/\/\S+/g, '').slice(0, 180);
    if (!clean) return;
    const u = new SpeechSynthesisUtterance(clean);
    u.lang = /[\u4e00-\u9fff]/.test(clean) ? 'zh-CN' : 'en-US';
    u.rate = 1.1;
    window.speechSynthesis.speak(u);
  } catch {}
}

function appendLiveItem(role, text, attachments = null) {
  const feed = document.getElementById('liveFeed');
  feed.appendChild(renderMessage({ role, content: text, meta: attachments || {} }));
  feed.scrollTop = feed.scrollHeight;
}

function setLiveVisual(state, label) {
  const orb = document.getElementById('liveOrb');
  const st = document.getElementById('liveStatusText');
  const btn = document.getElementById('liveToggleBtn');
  orb.classList.remove('listening', 'busy');
  if (state === 'listening') orb.classList.add('listening');
  if (state === 'busy') orb.classList.add('busy');
  st.textContent = label;
  btn.textContent = liveActive ? '⏹ 停止 Live 监听' : '▶ 开始 Live 实时监听';
}

function toggleLiveSession() {
  if (liveActive) stopLiveSession();
  else startLiveSession();
}

function stopLiveSession() {
  liveActive = false;
  if (liveRec) { try { liveRec.stop(); } catch {} liveRec = null; }
  if ('speechSynthesis' in window) { try { window.speechSynthesis.cancel(); } catch {} }
  setLiveVisual('idle', '已暂停 Live 对话 — 点击圆球随时继续');
}

function startLiveSession() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    showToast('当前手机浏览器不支持免提监听，请点右下角「🎤 录音发令」或直接在 Telegram 发语音！', 5000);
    return;
  }
  liveActive = true;
  listenOneLiveTurn();
}

function listenOneLiveTurn() {
  if (!liveActive || liveBusy) return;
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const rec = new SR();
  liveRec = rec;
  rec.lang = document.getElementById('liveLang').value || 'zh-CN';
  rec.interimResults = false;
  rec.continuous = false;

  setLiveVisual('listening', '🟢 正在倾听... 直接说出你的指令！');

  rec.onresult = async (ev) => {
    const said = (ev.results[0]?.[0]?.transcript || '').trim();
    if (!said) return;
    if (/^(停止|退出|结束对话|stop live|exit)$/i.test(said)) {
      appendLiveItem('user', said);
      appendLiveItem('assistant', '好的，已退出 Live 实时语音模式。');
      speakLiveReply('好的，已退出实时语音模式');
      stopLiveSession();
      return;
    }
    liveBusy = true;
    setLiveVisual('busy', `⚡ 正在执行：“${said}”`);
    appendLiveItem('user', said);
    try {
      const d = await api('/api/chat/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: said }),
      });
      appendLiveItem('assistant', d.reply, d.attachments);
      if (d.attachments?.approvals?.length) renderApprovalBar(d.attachments.approvals);
      speakLiveReply(d.reply);
    } catch (e) {
      appendLiveItem('assistant', '⚠️ 执行出错: ' + e.message);
    } finally {
      liveBusy = false;
      if (liveActive) setTimeout(listenOneLiveTurn, 650);
    }
  };

  rec.onerror = (ev) => {
    if (ev.error === 'not-allowed' || ev.error === 'service-not-allowed') {
      showToast('浏览器拦截了 HTTP 麦克风权限 — 点右下角「🎤 录音发令」或在 Telegram 发语音一样好用！', 5500);
      stopLiveSession();
      return;
    }
    if (liveActive && !liveBusy) setTimeout(listenOneLiveTurn, 500);
  };

  rec.onend = () => {
    if (liveActive && !liveBusy) setTimeout(listenOneLiveTurn, 400);
  };

  try { rec.start(); } catch { stopLiveSession(); }
}

async function sendOfflineVoiceFile(inputEl) {
  const f = inputEl.files?.[0];
  if (!f) return;
  inputEl.value = '';
  const fd = new FormData();
  fd.append('audio', f);
  setLiveVisual('busy', '🎙️ 本地 Whisper 正在识别并执行...');
  try {
    const r = await fetch('/api/voice/command', { method: 'POST', headers: authHeaders(), body: fd });
    const d = await r.json();
    if (!d.ok) {
      appendLiveItem('assistant', '⚠️ ' + (d.error || '语音识别失败'));
    } else {
      appendLiveItem('user', '🎙️ ' + d.heard);
      appendLiveItem('assistant', d.reply, d.attachments);
      if (d.attachments?.approvals?.length) renderApprovalBar(d.attachments.approvals);
      speakLiveReply(d.reply);
    }
  } catch (e) {
    appendLiveItem('assistant', '⚠️ 上传失败: ' + e.message);
  } finally {
    setLiveVisual('idle', '执行完毕 — 可继续说话或点「🎤 录音发令」');
  }
}

initAuth();
