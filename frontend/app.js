const API = '/api/v1';

// ---------------------------------------------------------------------------
// Utility helpers
// ---------------------------------------------------------------------------

function fmt_bytes(bytes) {
  if (bytes === null || bytes === undefined) return '—';
  if (bytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return (bytes / Math.pow(1024, i)).toFixed(1) + ' ' + units[i];
}

function fmt_service(service) {
  const labels = {
    google_drive: 'Google Drive',
    google_photos: 'Google Photos',
    flickr: 'Flickr',
    cloudflare_r2: 'Cloudflare R2',
  };
  if (labels[service]) return labels[service];
  // r2_{bucket} → "R2: {bucket}"
  if (service.startsWith('r2_')) return 'R2: ' + service.slice(3);
  return service;
}

function connect_endpoint(service) {
  // 所有 r2_* bucket 都用同一個 connect 流程
  if (service.startsWith('r2_') || service === 'cloudflare_r2') return 'cloudflare_r2';
  if (service.startsWith('google')) return 'google';
  return service;
}

function fmt_date(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-TW', { hour12: false });
}

function show_toast(msg, type = 'success') {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = `toast ${type}`;
  setTimeout(() => { el.className = 'toast hidden'; }, 3000);
}

// ---------------------------------------------------------------------------
// Page navigation
// ---------------------------------------------------------------------------

function showPage(name) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.getElementById(`page-${name}`).classList.add('active');
  event.target.classList.add('active');

  if (name === 'photos') loadPhotos(1);
  if (name === 'duplicates') loadDuplicates();
  if (name === 'dashboard') load_sync_status();
  if (name === 'upload') loadServiceOptions();
}

// ---------------------------------------------------------------------------
// Dashboard — connection status & storage stats
// ---------------------------------------------------------------------------

function render_status_cards(statuses) {
  const container = document.getElementById('status-cards');
  if (!statuses || Object.keys(statuses).length === 0) {
    container.innerHTML = '<p style="color:var(--text-muted);font-size:13px">No services enabled in config.yaml</p>';
    return;
  }

  container.innerHTML = Object.entries(statuses).map(([svc, status]) => {
    const connected = status === 'connected';
    const badge_cls = connected ? 'badge-connected' : 'badge-disconnected';
    const badge_txt = connected ? 'Connected' : 'Disconnected';
    const connect_btn = !connected
      ? `<button class="connect-btn" onclick="connectService('${svc}')">Connect</button>`
      : '';
    return `
      <div class="card">
        <div class="card-header">
          <span class="card-title">${fmt_service(svc)}</span>
          <span class="badge ${badge_cls}">${badge_txt}</span>
        </div>
        ${connect_btn}
      </div>`;
  }).join('');
}

function render_stats_cards(stats) {
  const container = document.getElementById('stats-cards');
  if (!stats || Object.keys(stats).length === 0) {
    container.innerHTML = '<p style="color:var(--text-muted);font-size:13px">No data yet — run a sync first.</p>';
    return;
  }

  container.innerHTML = Object.entries(stats).map(([svc, s]) => {
    const has_data = s.photo_count !== null;
    const used = s.used_bytes;
    const total = s.total_bytes;
    const pct = (total && used !== null) ? Math.min(100, (used / total) * 100) : null;
    const fill_cls = pct >= 90 ? 'danger' : pct >= 70 ? 'warning' : '';
    const updated = s.updated_at ? fmt_date(s.updated_at) : '—';

    const bar = pct !== null ? `
      <div class="usage-bar-wrap">
        <div class="usage-bar-label">
          <span>${fmt_bytes(used)} / ${fmt_bytes(total)}</span>
          <span>${pct.toFixed(1)}%</span>
        </div>
        <div class="usage-bar">
          <div class="usage-bar-fill ${fill_cls}" style="width:${pct}%"></div>
        </div>
      </div>` : (used !== null ? `
      <div class="usage-bar-wrap">
        <div class="usage-bar-label"><span>${fmt_bytes(used)} used</span><span>unlimited</span></div>
      </div>` : '');

    return `
      <div class="card">
        <div class="card-header">
          <span class="card-title">${fmt_service(svc)}</span>
        </div>
        <div class="stat-row">
          <span class="stat-label">Photos</span>
          <span class="stat-value">${has_data ? (s.photo_count ?? '—').toLocaleString() : '—'}</span>
        </div>
        <div class="stat-row">
          <span class="stat-label">Last synced</span>
          <span class="stat-value">${updated}</span>
        </div>
        ${bar}
      </div>`;
  }).join('');
}

async function load_status() {
  try {
    const res = await fetch(`${API}/auth/status`);
    if (!res.ok) throw new Error(await res.text());
    render_status_cards(await res.json());
  } catch (e) {
    document.getElementById('status-cards').innerHTML =
      `<p style="color:var(--danger);font-size:13px">Failed to load: ${e.message}</p>`;
  }
}

async function load_stats() {
  try {
    const res = await fetch(`${API}/stats`);
    if (!res.ok) throw new Error(await res.text());
    render_stats_cards(await res.json());
  } catch (e) {
    document.getElementById('stats-cards').innerHTML =
      `<p style="color:var(--danger);font-size:13px">Failed to load: ${e.message}</p>`;
  }
}

// ---------------------------------------------------------------------------
// Sync status polling
// ---------------------------------------------------------------------------

let _sync_poll_timer = null;

async function load_sync_status() {
  const container = document.getElementById('sync-status-cards');
  if (!container) return;

  try {
    const res = await fetch(`${API}/sync/status`);
    if (!res.ok) throw new Error(await res.text());
    const statuses = await res.json();

    if (!statuses || Object.keys(statuses).length === 0) {
      container.innerHTML = '<p style="color:var(--text-muted);font-size:13px">No sync data yet.</p>';
      return;
    }

    let any_running = false;
    container.innerHTML = Object.entries(statuses).map(([svc, s]) => {
      const running = s.status === 'running';
      if (running) any_running = true;
      const progress = s.progress ?? 0;
      const last = s.last_synced ? fmt_date(s.last_synced) : '—';
      const status_cls = running ? 'badge-running' : 'badge-idle';
      const status_txt = running ? 'Syncing…' : 'Idle';

      return `
        <div class="card">
          <div class="card-header">
            <span class="card-title">${fmt_service(svc)}</span>
            <span class="badge ${status_cls}">${status_txt}</span>
          </div>
          <div class="stat-row">
            <span class="stat-label">Last synced</span>
            <span class="stat-value">${last}</span>
          </div>
          ${running ? `
          <div class="usage-bar-wrap" style="margin-top:10px">
            <div class="usage-bar-label">
              <span>Progress</span><span>${progress}%</span>
            </div>
            <div class="usage-bar">
              <div class="usage-bar-fill" style="width:${progress}%;transition:width 0.5s"></div>
            </div>
          </div>` : ''}
        </div>`;
    }).join('');

    // Poll every 2s while any service is syncing
    if (any_running) {
      _sync_poll_timer = setTimeout(load_sync_status, 2000);
    } else if (_sync_poll_timer) {
      clearTimeout(_sync_poll_timer);
      _sync_poll_timer = null;
    }
  } catch (e) {
    if (container) container.innerHTML =
      `<p style="color:var(--danger);font-size:13px">Failed to load: ${e.message}</p>`;
  }
}

async function connectService(service) {
  const auth_endpoint = connect_endpoint(service);
  try {
    const res = await fetch(`${API}/auth/${auth_endpoint}/start`);
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed');
    const data = await res.json();
    window.location.href = data.auth_url;
  } catch (e) {
    show_toast(`Connect failed: ${e.message}`, 'error');
  }
}

async function syncAll() {
  const btn = document.getElementById('btn-sync-all');
  btn.disabled = true;
  btn.textContent = 'Syncing…';

  // Start polling sync status
  load_sync_status();
  _sync_poll_timer = setInterval(load_sync_status, 2000);

  try {
    const res = await fetch(`${API}/sync`, { method: 'POST' });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const ok = data.results.filter(r => !r.error).length;
    const fail = data.results.filter(r => r.error).length;
    const msg = fail > 0
      ? `Sync done: ${ok} ok, ${fail} failed`
      : `Sync complete: ${ok} service(s) updated`;
    show_toast(msg, fail > 0 ? 'error' : 'success');
    await load_stats();
    await load_sync_status();
  } catch (e) {
    show_toast(`Sync failed: ${e.message}`, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Sync All';
    clearInterval(_sync_poll_timer);
    _sync_poll_timer = null;
  }
}

// ---------------------------------------------------------------------------
// Photos page
// ---------------------------------------------------------------------------

let _current_page = 1;
const PHOTOS_PER_PAGE = 48;

async function loadPhotos(page = 1) {
  _current_page = page;
  const service = document.getElementById('filter-service').value;
  const sortBy = document.getElementById('sort-by').value;
  const grid = document.getElementById('photos-grid');
  const pagination = document.getElementById('photos-pagination');

  grid.innerHTML = '<p style="color:var(--text-muted)">Loading…</p>';
  pagination.innerHTML = '';

  try {
    const params = new URLSearchParams({
      page,
      limit: PHOTOS_PER_PAGE,
      sort_by: sortBy,
    });
    if (service) params.set('service', service);

    const res = await fetch(`${API}/photos?${params}`);
    if (!res.ok) throw new Error(await res.text());
    const photos = await res.json();

    if (photos.length === 0) {
      grid.innerHTML = '<p style="color:var(--text-muted)">No photos found. Run a sync first.</p>';
      return;
    }

    grid.innerHTML = photos.map(p => `
      <div class="photo-card" onclick="openLightbox('${p.id}', '${escape(p.thumbnail_url || '')}', '${escape(p.filename || '')}', '${p.service}', '${p.taken_at || ''}')">
        <div class="photo-thumb-wrap">
          ${p.thumbnail_url
            ? `<img class="photo-thumb" src="${p.thumbnail_url}" alt="${p.filename || ''}" loading="lazy" onerror="this.parentElement.innerHTML='<div class=no-thumb>No preview</div>'" />`
            : '<div class="no-thumb">No preview</div>'
          }
        </div>
        <div class="photo-info">
          <span class="photo-name" title="${p.filename || ''}">${p.filename || '(no name)'}</span>
          <span class="photo-service">${fmt_service(p.service)}</span>
        </div>
      </div>
    `).join('');

    // Simple pagination: prev / next
    const hasPrev = page > 1;
    const hasNext = photos.length === PHOTOS_PER_PAGE;

    pagination.innerHTML = `
      ${hasPrev ? `<button onclick="loadPhotos(${page - 1})">&#8592; Prev</button>` : ''}
      <span>Page ${page}</span>
      ${hasNext ? `<button onclick="loadPhotos(${page + 1})">Next &#8594;</button>` : ''}
    `;

  } catch (e) {
    grid.innerHTML = `<p style="color:var(--danger)">Failed: ${e.message}</p>`;
  }
}

function openLightbox(photo_id, thumbnail_url, filename, service, taken_at) {
  const lb = document.getElementById('lightbox');
  const img = document.getElementById('lightbox-img');
  const info = document.getElementById('lightbox-info');

  img.src = unescape(thumbnail_url);
  img.alt = unescape(filename);
  info.innerHTML = `
    <p><strong>${unescape(filename)}</strong></p>
    <p>${fmt_service(service)}</p>
    ${taken_at ? `<p>Taken: ${fmt_date(taken_at)}</p>` : ''}
  `;
  lb.classList.remove('hidden');
}

function closeLightbox() {
  document.getElementById('lightbox').classList.add('hidden');
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeLightbox();
});

// ---------------------------------------------------------------------------
// Duplicates page
// ---------------------------------------------------------------------------

async function loadDuplicates() {
  const container = document.getElementById('duplicates-list');
  container.innerHTML = '<p style="color:var(--text-muted)">Loading…</p>';

  try {
    const res = await fetch(`${API}/duplicates`);
    if (!res.ok) throw new Error(await res.text());
    const groups = await res.json();

    if (groups.length === 0) {
      container.innerHTML = '<p style="color:var(--text-muted)">No duplicates found. Run a scan first.</p>';
      return;
    }

    container.innerHTML = groups.map(group => `
      <div class="dup-group" id="group-${group.group_id}">
        <div class="dup-group-header">
          <span>${group.members.length} duplicate photos</span>
          <span class="dup-date">Detected: ${fmt_date(group.detected_at)}</span>
        </div>
        <div class="dup-members">
          ${group.members.map(m => `
            <div class="dup-member" id="member-${group.group_id}-${m.id}">
              ${m.thumbnail_url
                ? `<img class="dup-thumb" src="${m.thumbnail_url}" alt="${m.filename || ''}" onerror="this.style.display='none'" />`
                : '<div class="no-thumb">No preview</div>'
              }
              <div class="dup-member-info">
                <p class="dup-filename">${m.filename || '(no name)'}</p>
                <p class="dup-service">${fmt_service(m.service)}</p>
                <button class="btn-dismiss" onclick="dismissDuplicate('${group.group_id}', '${m.id}')">Dismiss</button>
              </div>
            </div>
          `).join('')}
        </div>
      </div>
    `).join('');

  } catch (e) {
    container.innerHTML = `<p style="color:var(--danger)">Failed: ${e.message}</p>`;
  }
}

async function dismissDuplicate(group_id, photo_id) {
  try {
    const res = await fetch(`${API}/duplicates/${group_id}/${photo_id}`, { method: 'DELETE' });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed');

    const el = document.getElementById(`member-${group_id}-${photo_id}`);
    if (el) el.remove();

    const groupEl = document.getElementById(`group-${group_id}`);
    const remaining = groupEl ? groupEl.querySelectorAll('.dup-member').length : 0;
    if (remaining === 0 && groupEl) groupEl.remove();

    show_toast('Marked as handled', 'success');
  } catch (e) {
    show_toast(`Error: ${e.message}`, 'error');
  }
}

async function runDedupScan() {
  const btn = document.getElementById('btn-dedup-scan');
  btn.disabled = true;
  btn.textContent = 'Scanning…';
  try {
    const res = await fetch(`${API}/duplicates/scan`, { method: 'POST' });
    if (!res.ok) throw new Error(await res.text());
    show_toast('Duplicate scan completed', 'success');
    // Reload duplicates if on that page
    const dupPage = document.getElementById('page-duplicates');
    if (dupPage && dupPage.classList.contains('active')) {
      await loadDuplicates();
    }
  } catch (e) {
    show_toast(`Scan failed: ${e.message}`, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Scan Duplicates';
  }
}

// ---------------------------------------------------------------------------
// Upload page
// ---------------------------------------------------------------------------

let _upload_files = [];

function handleDragOver(e) {
  e.preventDefault();
  e.stopPropagation();
  document.getElementById('drop-zone').classList.add('dragover');
}

function handleDragLeave(e) {
  e.preventDefault();
  document.getElementById('drop-zone').classList.remove('dragover');
}

function handleDrop(e) {
  e.preventDefault();
  e.stopPropagation();
  document.getElementById('drop-zone').classList.remove('dragover');
  const files = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith('image/'));
  if (files.length === 0) {
    show_toast('No image files found in drop', 'error');
    return;
  }
  add_files_to_queue(files);
}

function handleFileSelect(e) {
  const files = Array.from(e.target.files);
  add_files_to_queue(files);
  e.target.value = '';
}

function add_files_to_queue(files) {
  _upload_files = [..._upload_files, ...files];
  render_upload_queue();
  document.getElementById('btn-upload').disabled = _upload_files.length === 0;
}

function remove_file_from_queue(idx) {
  _upload_files.splice(idx, 1);
  render_upload_queue();
  document.getElementById('btn-upload').disabled = _upload_files.length === 0;
}

function render_upload_queue() {
  const container = document.getElementById('upload-queue');
  if (_upload_files.length === 0) {
    container.innerHTML = '';
    return;
  }

  container.innerHTML = `
    <div class="upload-queue-header">
      <span>${_upload_files.length} file(s) ready</span>
      <button class="btn-clear-queue" onclick="clear_upload_queue()">Clear all</button>
    </div>
    <ul class="upload-list">
      ${_upload_files.map((f, i) => `
        <li class="upload-item" id="upload-item-${i}">
          <span class="upload-filename">${f.name}</span>
          <span class="upload-size">${fmt_bytes(f.size)}</span>
          <span class="upload-item-status" id="upload-status-${i}"></span>
          <button class="btn-remove-file" onclick="remove_file_from_queue(${i})">&#x2715;</button>
        </li>
      `).join('')}
    </ul>
  `;
}

function clear_upload_queue() {
  _upload_files = [];
  render_upload_queue();
  document.getElementById('btn-upload').disabled = true;
}

async function startUpload() {
  if (_upload_files.length === 0) return;

  const service = document.getElementById('target-service-select').value;
  const btn = document.getElementById('btn-upload');
  btn.disabled = true;
  btn.textContent = 'Uploading…';

  let success = 0;
  let fail = 0;

  for (let i = 0; i < _upload_files.length; i++) {
    const file = _upload_files[i];
    const statusEl = document.getElementById(`upload-status-${i}`);
    const itemEl = document.getElementById(`upload-item-${i}`);

    if (statusEl) statusEl.textContent = '⏳';

    try {
      const form = new FormData();
      form.append('file', file);
      form.append('target_service', service);

      const res = await fetch(`${API}/upload`, { method: 'POST', body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || res.statusText);
      }

      if (statusEl) statusEl.textContent = '✓';
      if (itemEl) itemEl.classList.add('upload-item-done');
      success++;
    } catch (e) {
      if (statusEl) statusEl.textContent = '✗';
      if (itemEl) {
        itemEl.classList.add('upload-item-error');
        itemEl.title = e.message;
      }
      fail++;
    }
  }

  btn.disabled = false;
  btn.textContent = 'Upload';

  const msg = fail > 0
    ? `Upload done: ${success} ok, ${fail} failed`
    : `Uploaded ${success} file(s) to ${fmt_service(service)}`;
  show_toast(msg, fail > 0 ? 'error' : 'success');

  // Clear successful uploads
  if (success > 0) {
    _upload_files = [];
    setTimeout(() => {
      render_upload_queue();
      btn.disabled = true;
    }, 1500);
  }
}

// ---------------------------------------------------------------------------
// Service options (dynamic population from /auth/status)
// ---------------------------------------------------------------------------

async function loadServiceOptions() {
  try {
    const resp = await fetch(`${API}/auth/status`);
    if (!resp.ok) return;
    const statuses = await resp.json();
    const services = Object.keys(statuses);

    // Populate Photos filter
    const filterSelect = document.getElementById('filter-service');
    filterSelect.innerHTML = '<option value="">All Services</option>';
    services.forEach(svc => {
      const opt = document.createElement('option');
      opt.value = svc;
      opt.textContent = fmt_service(svc);
      filterSelect.appendChild(opt);
    });

    // Populate Upload target
    const uploadSelect = document.getElementById('target-service-select');
    const connectedServices = services.filter(svc => statuses[svc] === 'connected');
    if (connectedServices.length === 0) {
      uploadSelect.innerHTML = '<option value="">No services connected</option>';
    } else {
      uploadSelect.innerHTML = '<option value="">— Select service —</option>';
      connectedServices.forEach(svc => {
        const opt = document.createElement('option');
        opt.value = svc;
        opt.textContent = fmt_service(svc);
        uploadSelect.appendChild(opt);
      });
    }
  } catch (e) {
    console.warn('Failed to load service options:', e);
  }
}

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------

async function init() {
  const params = new URLSearchParams(window.location.search);
  if (params.get('connected')) {
    show_toast(`${fmt_service(params.get('connected'))} connected`, 'success');
    history.replaceState({}, '', '/');
  }
  await Promise.all([load_status(), load_stats(), load_sync_status(), loadServiceOptions()]);
}

document.addEventListener('DOMContentLoaded', init);
