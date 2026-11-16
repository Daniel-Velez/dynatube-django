// ==========================================
// DYNATUBE PRO — MAIN APP v3.0
// ==========================================

class DynatubeApp {
  constructor() {
    this.currentPage = 'search';
    this.downloadQueue = new Map();   // taskId → { id, titulo, tipo, status, progress, paused }
    this.pollingIntervals = new Map();  // taskId → intervalId
    this.isSearching = false;
    this.currentSearchQuery = '';
    this.currentSearchIndex = 0;
    this.allResultsLoaded = false;      // para scroll infinito

    this.init();
    this.updateUserProfile();
    this.setupAuthEventListeners();
    this.restoreQueue();
  }

  // ==========================================
  // INIT
  // ==========================================
  init() {
    this.setupEventListeners();
    this.loadTheme();
    this.setupInfiniteScroll();
    this.setupDropZone();
    this.registerServiceWorker();
  }

  setupEventListeners() {
    // Auth
    document.getElementById('btnShowAuth')?.addEventListener('click', () => {
      document.getElementById('authScreen').showModal();
    });
    document.getElementById('closeAuth')?.addEventListener('click', () => {
      document.getElementById('authScreen').close();
    });
    document.getElementById('btnLogout')?.addEventListener('click', async () => {
      if (!confirm('¿Cerrar sesión?')) return;
      try {
        await authManager.logout();
        window.location.reload();
      } catch (error) { this.showToast(error.message, 'error'); }
    });

    // Navigation
    document.querySelectorAll('.menu-btn').forEach(btn => {
      btn.addEventListener('click', () => this.switchPage(btn.dataset.page));
    });

    // Theme
    document.getElementById('themeToggle')?.addEventListener('click', () => this.toggleTheme());

    // Search
    document.getElementById('btnSearch')?.addEventListener('click', () => this.startSearch());
    document.getElementById('searchInput')?.addEventListener('keypress', e => {
      if (e.key === 'Enter') this.startSearch();
    });

    // Converter
    document.getElementById('btnSelectFiles')?.addEventListener('click', () => {
      document.getElementById('fileInput').click();
    });
    document.getElementById('fileInput')?.addEventListener('change', e => {
      if (e.target.files.length > 0) this.convertFile(e.target.files[0]);
    });

    // History
    document.getElementById('btnRefreshHistory')?.addEventListener('click', () => this.loadHistory());

    document.getElementById('historyFilters').addEventListener('submit', event => {
      event.preventDefault();
      this.loadHistory();
    });
    document.getElementById('btnMoreHistory').addEventListener('click', () => this.loadHistory(true));
    document.getElementById('passwordForm').addEventListener('submit', event => this.changePassword(event));
    document.getElementById('btnChangePassword').addEventListener('click', () =>
      document.getElementById('passwordDialog').showModal());
    document.getElementById('btnClosePassword').addEventListener('click', () =>
      document.getElementById('passwordDialog').close());

    // Queue
    document.getElementById('btnClearQueue')?.addEventListener('click', () => this.clearQueue());
    document.getElementById('btnDismissCompleted')?.addEventListener('click', () => this.dismissCompletedTasks());

    // Modal
    document.getElementById('closeModal')?.addEventListener('click', () => this.closePreviewModal());
    document.getElementById('previewModal')?.addEventListener('click', e => {
      if (e.target === document.getElementById('previewModal')) this.closePreviewModal();
    });
    document.getElementById('previewModal').addEventListener('close', () =>
      document.getElementById('modalVideoContainer').replaceChildren());

    // Admin
    document.getElementById('btnAdminCleanup')?.addEventListener('click', () => this.adminForceCleanup());
    document.getElementById('btnRefreshAdminStats')?.addEventListener('click', () => this.loadAdminStats());
    document.getElementById('adminSettingsForm').addEventListener('submit', event => this.saveAdminSettings(event));
    document.getElementById('adminJobFilter').addEventListener('change', () => this.loadAdminJobs().catch(error => this.showToast(error.message, 'error')));
    document.getElementById('adminJobOwner').addEventListener('change', () => this.loadAdminJobs().catch(error => this.showToast(error.message, 'error')));
    document.getElementById('btnAdminDiagnostics').addEventListener('click', () => this.runAdminDiagnostics());
    document.getElementById('btnAdminFailures').addEventListener('click', () => {
      const filter = document.getElementById('adminJobFilter');
      filter.value = 'error';
      filter.dispatchEvent(new Event('change'));
    });
    document.getElementById('btnAdminCache').addEventListener('click', async () => {
      try {
        await this.adminRequest('cache', { method: 'DELETE' });
        this.showToast('Caché de búsqueda y calidades vaciada', 'success');
        await this.loadAdminAudit();
      } catch (error) { this.showToast(error.message, 'error'); }
    });
  }

  setupAuthEventListeners() {
    document.getElementById('showRegister')?.addEventListener('click', e => {
      e.preventDefault();
      document.getElementById('loginForm').classList.remove('active');
      document.getElementById('registerForm').classList.add('active');
    });
    document.getElementById('showLogin')?.addEventListener('click', e => {
      e.preventDefault();
      document.getElementById('registerForm').classList.remove('active');
      document.getElementById('loginForm').classList.add('active');
    });
    document.getElementById('btnLogin')?.addEventListener('click', () => this.handleLogin());
    document.getElementById('loginPassword')?.addEventListener('keypress', e => {
      if (e.key === 'Enter') this.handleLogin();
    });
    document.getElementById('btnRegister')?.addEventListener('click', () => this.handleRegister());
  }

  registerServiceWorker() {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).catch(() => { });
    }
  }

  // ==========================================
  // AUTH
  // ==========================================
  async handleLogin() {
    const username = document.getElementById('loginUsername').value.trim();
    const password = document.getElementById('loginPassword').value;
    const btn = document.getElementById('btnLogin');
    if (!username || !password) return this.showAuthError('Completa todos los campos');

    btn.classList.add('loading'); btn.disabled = true;
    try {
      await authManager.login(username, password);
      document.getElementById('authScreen').close();
      this.updateUserProfile();
      this.restoreQueue();
      if (this.currentPage === 'history') this.loadHistory();
      this.showToast('¡Bienvenido de vuelta!', 'success');
    } catch (err) {
      this.showAuthError(err.message);
    } finally {
      btn.classList.remove('loading'); btn.disabled = false;
    }
  }

  async handleRegister() {
    const username = document.getElementById('registerUsername').value.trim();
    const email = document.getElementById('registerEmail').value.trim();
    const fullName = document.getElementById('registerFullName').value.trim();
    const password = document.getElementById('registerPassword').value;
    const confirm = document.getElementById('registerPasswordConfirm').value;
    const btn = document.getElementById('btnRegister');

    if (!username || !email || !password || !fullName) return this.showAuthError('Completa todos los campos', 'register');
    if (password !== confirm) return this.showAuthError('Las contraseñas no coinciden', 'register');
    if (password.length < 8) return this.showAuthError('Mínimo 8 caracteres', 'register');

    btn.classList.add('loading'); btn.disabled = true;
    try {
      await authManager.register(username, email, password, fullName);
      this.showAuthSuccess('¡Cuenta creada! Inicia sesión', 'register');
      setTimeout(() => {
        document.getElementById('registerForm').classList.remove('active');
        document.getElementById('loginForm').classList.add('active');
        document.getElementById('loginUsername').value = username;
      }, 2000);
    } catch (err) {
      this.showAuthError(err.message, 'register');
    } finally {
      btn.classList.remove('loading'); btn.disabled = false;
    }
  }

  showAuthError(msg, form = 'login') {
    const el = document.getElementById(form === 'login' ? 'loginForm' : 'registerForm');
    el.querySelector('.form-error')?.remove();
    const d = document.createElement('div');
    d.className = 'form-error';
    d.textContent = msg;
    el.insertBefore(d, el.querySelector('.btn-auth-submit'));
    setTimeout(() => d.remove(), 5000);
  }

  showAuthSuccess(msg, form = 'login') {
    const el = document.getElementById(form === 'login' ? 'loginForm' : 'registerForm');
    el.querySelector('.form-success')?.remove();
    const d = document.createElement('div');
    d.className = 'form-success';
    d.textContent = msg;
    el.insertBefore(d, el.querySelector('.btn-auth-submit'));
    setTimeout(() => d.remove(), 4000);
  }

  updateUserProfile() {
    document.getElementById('btnChangePassword').hidden = !authManager.isAuthenticated();
    const user = authManager.getCurrentUser();
    const isAuth = authManager.isAuthenticated();

    document.getElementById('btnAdminPanel')?.remove();

    const avatarEl = document.getElementById('userAvatar');
    const nameEl = document.getElementById('userName');
    const logoutBtn = document.getElementById('btnLogout');
    const loginBtn = document.getElementById('btnShowAuth');
    const anonWarn = document.getElementById('anonymousWarning');
    const nav = document.querySelector('.nav-menu');

    if (isAuth && user) {
      if (avatarEl) avatarEl.textContent = user.username.charAt(0).toUpperCase();
      if (nameEl) nameEl.textContent = user.full_name || user.username;
      if (logoutBtn) logoutBtn.style.display = 'block';
      if (loginBtn) loginBtn.style.display = 'none';
      if (anonWarn) anonWarn.style.display = 'none';

      if (user.is_admin && nav) {
        const btn = document.createElement('button');
        btn.id = 'btnAdminPanel';
        btn.className = 'menu-btn admin-special';
        btn.dataset.page = 'admin';
        btn.textContent = '⚙️ Admin';
        btn.addEventListener('click', () => this.switchPage('admin'));
        nav.appendChild(btn);
      }
    } else {
      if (avatarEl) avatarEl.textContent = '?';
      if (nameEl) nameEl.textContent = 'Invitado';
      if (logoutBtn) logoutBtn.style.display = 'none';
      if (loginBtn) loginBtn.style.display = 'block';
      if (anonWarn) anonWarn.style.display = 'flex';
    }
  }

  // ==========================================
  // NAVIGATION & THEME
  // ==========================================
  switchPage(page) {
    document.querySelectorAll('.menu-btn').forEach(b => {
      b.classList.toggle('active', b.dataset.page === page);
    });
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    const target = document.getElementById(`${page}-page`);
    if (target) target.classList.add('active');
    this.currentPage = page;
    if (page === 'history') this.loadHistory();
    clearInterval(this.adminRefresh);
    if (page === 'admin') {
      this.loadAdminStats();
      this.adminRefresh = setInterval(() => this.loadAdminJobs().catch(() => { }), 5000);
    }
  }

  toggleTheme() {
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    const next = isLight ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', next);
    document.getElementById('themeToggle').textContent = next === 'light' ? '🌙 Modo Oscuro' : '☀️ Modo Claro';
    localStorage.setItem('theme', next);
  }

  loadTheme() {
    const t = localStorage.getItem('theme') || 'dark';
    document.documentElement.setAttribute('data-theme', t);
    document.getElementById('themeToggle').textContent = t === 'light' ? '🌙 Modo Oscuro' : '☀️ Modo Claro';
  }

  // ==========================================
  // SEARCH (con paginación y scroll infinito)
  // ==========================================
  async startSearch() {
    const query = document.getElementById('searchInput').value.trim();
    if (!query || (this.isSearching && query === this.currentSearchQuery)) return;
    this.searchRequest?.abort();
    this.isSearching = false;
    this.currentSearchQuery = query;
    this.currentSearchIndex = 0;
    this.allResultsLoaded = false;
    document.getElementById('videoGrid').innerHTML = '';
    await this.executeSearch();
  }

  async executeSearch() {
    if (this.isSearching || this.allResultsLoaded) return;

    this.isSearching = true;
    const request = this.searchRequest = new AbortController();
    this.showLoading(true);
    this.setStatus('Buscando…');

    try {
      const result = await api.searchVideos(this.currentSearchQuery, this.currentSearchIndex, request.signal);
      if (this.searchRequest !== request) return;

      if (!result.videos || result.videos.length === 0) {
        this.allResultsLoaded = true;
        if (this.currentSearchIndex === 0) {
          this.setStatus('Sin resultados');
        } else {
          this.setStatus('Fin de los resultados');
        }
        return;
      }

      // Agregar los videos al grid
      result.videos.forEach(v => this.addVideoCard(v));
      this.setStatus('Listo');

      // Actualizar el índice correctamente (el backend devuelve la cantidad exacta en esta página)
      this.currentSearchIndex += result.videos.length;

      if (!result.has_more) {
        this.allResultsLoaded = true;
        this.setStatus('Fin de los resultados');
      }
    } catch (err) {
      if (this.searchRequest !== request || err.name === 'AbortError') return;
      this.setStatus(`Error: ${err.message}`, true);
      this.showToast(`Error de conexión: ${err.message}`, 'error');
    } finally {
      if (this.searchRequest === request) {
        this.isSearching = false;
        this.showLoading(false);
      }
    }
  }

  addVideoCard(video) {
    const grid = document.getElementById('videoGrid');
    const card = document.createElement('div');
    card.className = 'video-card';
    card.innerHTML = `
      <div class="video-thumb-container">
        <img src="${video.thumb}" alt="${this.escapeHtml(video.titulo)}" class="video-thumb" loading="lazy">
        <div class="video-thumb-overlay">
          <button class="btn-play-overlay" aria-label="Previsualizar">▶</button>
        </div>
        <div class="video-duration">${video.duracion}</div>
      </div>
      <div class="video-info">
        <div class="video-avatar">${video.uploader.charAt(0).toUpperCase()}</div>
        <div class="video-text">
          <div class="video-title">${this.escapeHtml(video.titulo)}</div>
          <div class="video-channel">${this.escapeHtml(video.uploader)}</div>
        </div>
      </div>
      <div class="video-actions">
        <select class="quality-select" aria-label="Calidad de video">
          <option value="">Calidad automática</option>
        </select>
        <button class="btn-action btn-action-preview" title="Vista previa" aria-label="Vista previa">👁</button>
        <div class="video-download-actions">
          <button class="btn-action btn-action-mp4" data-type="video">Video MP4</button>
          <button class="btn-action btn-action-mp3" data-type="audio">Audio MP3</button>
        </div>
      </div>
    `;

    const qs = card.querySelector('.quality-select');
    const mp4Btn = card.querySelector('[data-type="video"]');
    const mp3Btn = card.querySelector('[data-type="audio"]');
    const prevBtn = card.querySelector('.btn-action-preview');
    const overlayBtn = card.querySelector('.btn-play-overlay');

    if (video.qualities) this.populateQualities(qs, video.qualities);
    qs.addEventListener('focus', async () => {
      if (!qs.dataset.loading && !qs.dataset.loaded) await this.loadQualities(video.url, qs);
    });

    prevBtn.addEventListener('click', () => this.openPreview(video.url));
    overlayBtn.addEventListener('click', () => this.openPreview(video.url));

    mp4Btn.addEventListener('click', () => {
      this.startDownload(video.url, 'video', qs.value || null, video.titulo);
    });

    mp3Btn.addEventListener('click', () => {
      this.startDownload(video.url, 'audio', null, video.titulo);
    });

    grid.appendChild(card);
  }

  async loadQualities(url, selectEl) {
    selectEl.dataset.loading = 'true';
    selectEl.replaceChildren(new Option('Cargando calidades…', ''));
    try {
      const result = await api.getQualities(url);
      this.populateQualities(selectEl, result.qualities);
    } catch {
      selectEl.replaceChildren(new Option('Calidad automática', ''));
    } finally { delete selectEl.dataset.loading; }
  }

  populateQualities(select, qualities) {
    select.replaceChildren(new Option('Calidad automática', ''),
      ...qualities.map(quality => new Option(quality.resolution, quality.format_id)));
    select.dataset.loaded = 'true';
  }

  openPreview(url) {
    const vid = this.extractVideoId(url);
    if (!vid) { this.showToast('No se puede previsualizar este enlace', 'error'); return; }
    const modal = document.getElementById('previewModal');
    const frame = document.createElement('iframe');
    frame.src = `https://www.youtube-nocookie.com/embed/${vid}`;
    frame.title = 'Reproductor de YouTube';
    frame.allowFullscreen = true;
    frame.referrerPolicy = 'strict-origin-when-cross-origin';
    document.getElementById('modalVideoContainer').replaceChildren(frame);
    document.getElementById('previewSource').href = `https://www.youtube.com/watch?v=${vid}`;
    if (!modal.open) modal.showModal();
  }

  closePreviewModal() {
    document.getElementById('previewModal').close();
  }

  extractVideoId(url) {
    try {
      const link = new URL(url);
      const host = link.hostname;
      const youtube = ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'];
      let id;
      if (host === 'youtu.be') id = link.pathname.slice(1);
      else if (youtube.includes(host)) id = link.pathname === '/watch' ? link.searchParams.get('v') :
        link.pathname.match(/^\/(?:shorts|live|embed)\/([^/]+)\/?$/)?.[1];
      return id && /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
    } catch { return null; }
  }

  // ==========================================
  // DOWNLOAD QUEUE
  // ==========================================
  async restoreQueue() {
    const requestId = Symbol();
    this.queueRestoreRequest = requestId;
    try {
      const tasks = await api.getTasks();
      if (requestId !== this.queueRestoreRequest) return;
      this.pollingIntervals.forEach(clearInterval);
      this.pollingIntervals.clear();
      this.downloadQueue.clear();
      document.getElementById('queueList').replaceChildren();
      tasks.forEach(task => this.trackTask(task));
      this.updateQueueCount();
    } catch (error) {
      if (requestId === this.queueRestoreRequest) {
        this.updateUserProfile();
        this.showToast(error.message, 'error');
      }
    }
  }

  trackTask(task, saveAutomatically = false) {
    const saveKey = `dynatube:auto-save:${task.id}`;
    if (saveAutomatically) sessionStorage.setItem(saveKey, 'pending');
    if (task.status === 'completed' && !authManager.isAuthenticated()) this.rememberGuestDownload(task);
    if (task.status === 'completed' && task.file_url && sessionStorage.getItem(saveKey)) {
      this.saveTaskFile(task);
    } else if (['cancelled', 'error', 'expired'].includes(task.status)) {
      sessionStorage.removeItem(saveKey);
    }
    if (!this.downloadQueue.has(task.id)) this.addQueueItem(task.id, task.titulo, task.tipo);
    this.downloadQueue.set(task.id, task);
    this.renderTask(task);
    this.updateQueueCount();
    if (!['completed', 'error', 'cancelled', 'expired', 'paused'].includes(task.status)) this.startPolling(task.id);
  }

  saveTaskFile(task) {
    api.downloadFile(task.file_url);
    sessionStorage.removeItem(`dynatube:auto-save:${task.id}`);
    this.stopPolling(task.id);
  }

  guestHistory() {
    try { return JSON.parse(sessionStorage.getItem('dynatube:guest-history') || '[]'); }
    catch { return []; }
  }

  rememberGuestDownload(task) {
    const history = this.guestHistory();
    if (history.some(entry => entry.id === task.id)) return;
    const entry = { id: task.id, title: task.titulo, type: task.tipo, date: task.updated_at || new Date().toISOString() };
    sessionStorage.setItem('dynatube:guest-history', JSON.stringify([entry, ...history].slice(0, 100)));
    if (this.currentPage === 'history') this.loadHistory();
  }

  async startDownload(url, tipo, formatId, titulo) {
    try {
      const result = await api.startDownload(url, tipo, formatId, titulo);
      this.trackTask({ id: result.task_id, titulo, tipo, status: result.status, progress: 0 }, true);
      this.showToast('Descarga añadida a la cola', 'success');
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  addQueueItem(taskId, titulo, tipo) {
    const list = document.getElementById('queueList');
    const item = document.createElement('div');
    item.className = 'queue-item';
    item.dataset.taskId = taskId;

    const typeEmoji = tipo === 'audio' ? '🎵' : '🎬';
    const typeCls = tipo === 'audio' ? 'audio' : 'video';

    item.innerHTML = `
      <div class="queue-item-header">
        <div class="queue-type-badge ${typeCls}">${typeEmoji}</div>
        <div class="queue-item-title">${this.escapeHtml(titulo)}</div>
        <div class="queue-controls">
          <button class="btn-ctrl queue-priority" type="button" hidden>↑</button>
          <button class="btn-refresh queue-action" type="button"></button>
          <button class="btn-ctrl btn-ctrl-cancel" type="button" aria-label="Cancelar">✕</button>
        </div>
      </div>
      <div class="queue-item-footer">
        <div class="queue-item-status">En espera...</div>
        <div class="queue-item-pct">0%</div>
      </div>
      <div class="queue-progress">
        <div class="queue-progress-fill" style="width:0%"></div>
      </div>
    `;

    item.querySelector('.queue-action').addEventListener('click', event =>
      this.handleTaskAction(taskId, event.currentTarget.dataset.action));
    item.querySelector('.queue-priority').addEventListener('click', event =>
      this.handleTaskAction(taskId, event.currentTarget.dataset.action));
    item.querySelector('.btn-ctrl-cancel').addEventListener('click', () =>
      this.handleTaskAction(taskId, 'cancel'));
    list.appendChild(item);
  }

  stopPolling(taskId) {
    clearInterval(this.pollingIntervals.get(taskId));
    this.pollingIntervals.delete(taskId);
  }

  async handleTaskAction(taskId, action) {
    const task = this.downloadQueue.get(taskId);
    if (!task || !action) return;
    try {
      if (action === 'file') {
        const latest = await api.getTaskStatus(taskId);
        if (!latest.file_url) throw new Error('El archivo ya no está disponible');
        this.saveTaskFile(latest);
        return;
      }
      const result = await api.controlTask(taskId, action);
      if (result.task_id !== taskId) {
        this.removeTask(taskId);
        this.trackTask({ ...task, id: result.task_id, status: 'pending', progress: 0, error: null }, true);
        return;
      }
      this.trackTask({ ...task, ...result, id: taskId }, action === 'resume');
      if (result.status === 'cancelled') this.removeTask(taskId);
    } catch (error) { this.showToast(error.message, 'error'); }
  }

  removeTask(taskId) {
    this.stopPolling(taskId);
    this.downloadQueue.delete(taskId);
    document.querySelector(`[data-task-id="${taskId}"]`)?.remove();
    this.updateQueueCount();
  }

  startPolling(taskId) {
    if (this.pollingIntervals.has(taskId)) return;
    let pending = false;
    const interval = setInterval(async () => {
      if (pending) return;
      pending = true;
      try {
        const task = await api.getTaskStatus(taskId);
        if (this.pollingIntervals.get(taskId) !== interval) return;
        if (task.status === 'cancelled') {
          sessionStorage.removeItem(`dynatube:auto-save:${taskId}`);
          this.removeTask(taskId);
          return;
        }
        this.trackTask(task);
        if (['completed', 'error', 'paused', 'expired'].includes(task.status)) this.stopPolling(taskId);
      } catch (error) {
        if (this.pollingIntervals.get(taskId) === interval) {
          const retry = !error.status || error.status >= 500 || error.status === 429;
          const label = document.querySelector(`[data-task-id="${taskId}"] .queue-item-status`);
          if (label) label.textContent = retry ? 'Reconectando…' : error.message;
          if (!retry) {
            this.stopPolling(taskId);
            this.showToast(error.message, 'error');
          }
        }
      } finally {
        pending = false;
      }
    }, 2000);
    this.pollingIntervals.set(taskId, interval);
  }

  renderTask(task) {
    const item = document.querySelector(`[data-task-id="${task.id}"]`);
    if (!item) return;
    const statuses = {
      pending: task.priority_at ? 'En espera · Prioritaria' : 'En espera',
      downloading: 'Descargando', pausing: 'Pausando',
      paused: 'Pausada', cancelling: 'Cancelando', cancelled: 'Cancelada',
      completed: 'Lista para guardar',
      error: 'Error en la descarga', expired: 'Archivo vencido'
    };
    let status = task.error || statuses[task.status] || task.status;
    if (task.status === 'downloading' && task.progress >= 99) status = 'Procesando archivo';
    else if (task.status === 'downloading' && task.downloaded_mb != null) {
      status += ` · ${task.downloaded_mb.toFixed(1)} MB`;
      if (task.total_mb) status += ` / ${task.total_mb.toFixed(1)} MB`;
    }
    const progress = task.progress || 0;
    item.querySelector('.queue-item-status').textContent = status;
    item.querySelector('.queue-item-pct').textContent = `${progress}%`;
    const bar = item.querySelector('.queue-progress-fill');
    bar.style.width = `${progress}%`;
    bar.classList.toggle('done', task.status === 'completed');
    bar.classList.toggle('error', task.status === 'error');

    const actions = {
      pending: ['pause', 'Pausar'], downloading: ['pause', 'Pausar'],
      paused: ['resume', 'Reanudar'], completed: ['file', 'Guardar'],
      error: ['retry', 'Reintentar'], expired: ['retry', 'Volver a descargar']
    };
    const button = item.querySelector('.queue-action');
    const action = actions[task.status];
    button.hidden = !action;
    if (action) [button.dataset.action, button.textContent] = action;
    const priority = item.querySelector('.queue-priority');
    priority.hidden = task.status !== 'pending';
    priority.dataset.action = task.priority_at ? 'normal_priority' : 'prioritize';
    priority.title = task.priority_at ? 'Quitar prioridad' : 'Dar prioridad';
    priority.setAttribute('aria-label', priority.title);
    priority.setAttribute('aria-pressed', Boolean(task.priority_at));
    item.querySelector('.btn-ctrl-cancel').hidden =
      !['pending', 'downloading', 'paused', 'pausing'].includes(task.status);
  }

  async clearQueue() {
    const active = [...this.downloadQueue.values()].filter(task =>
      ['pending', 'downloading', 'paused', 'pausing'].includes(task.status));
    if (active.length && !confirm('¿Cancelar todas las tareas pendientes, en curso y pausadas?')) return;
    await Promise.all(active.map(task => this.handleTaskAction(task.id, 'cancel')));
  }

  async dismissCompletedTasks() {
    const button = document.getElementById('btnDismissCompleted');
    button.disabled = true;
    try {
      const { dismissed } = await api.dismissCompletedTasks();
      dismissed.forEach(id => this.removeTask(id));
    } catch (error) {
      this.showToast(error.message, 'error');
    } finally {
      button.disabled = false;
    }
  }

  updateQueueCount() {
    const el = document.getElementById('queueCount');
    if (el) el.textContent = this.downloadQueue.size;
    const tasks = [...this.downloadQueue.values()];
    const button = document.getElementById('btnDismissCompleted');
    if (button) button.hidden = !tasks.some(task => task.status === 'completed');
    document.getElementById('btnClearQueue').hidden = !tasks.some(task =>
      ['pending', 'downloading', 'paused', 'pausing'].includes(task.status));
  }

  // ==========================================
  // CONVERTER
  // ==========================================
  setupDropZone() {
    const zone = document.getElementById('converterDropZone');
    if (!zone) return;
    zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag-over'); });
    zone.addEventListener('dragleave', () => zone.classList.remove('drag-over'));
    zone.addEventListener('drop', e => {
      e.preventDefault();
      zone.classList.remove('drag-over');
      const file = e.dataTransfer.files[0];
      if (file && file.type.startsWith('video/')) this.convertFile(file);
      else this.showToast('Solo archivos de video', 'error');
    });
  }

  async convertFile(file) {
    const statusEl = document.getElementById('converterStatus');
    const progressEl = document.getElementById('converterProgress');
    statusEl.textContent = `Procesando: ${file.name}`;
    progressEl.style.width = '0%';
    try {
      await api.convertToMP3(file, pct => { progressEl.style.width = `${pct}%`; });
      statusEl.textContent = '✅ Conversión completada';
      progressEl.style.width = '100%';
      this.showToast('Archivo convertido con éxito', 'success');
      setTimeout(() => { statusEl.textContent = 'Listo.'; progressEl.style.width = '0%'; }, 4000);
    } catch (err) {
      statusEl.textContent = '❌ Error en conversión';
      progressEl.style.width = '0%';
      this.showToast(`Error: ${err.message}`, 'error');
    }
  }

  // ==========================================
  // HISTORY
  // ==========================================
  async loadHistory(append = false) {
    const list = document.getElementById('historyList');
    const more = document.getElementById('btnMoreHistory');
    const requestId = Symbol();
    this.historyRequest = requestId;
    more.hidden = true;
    if (!append) {
      list.textContent = '';
      this.historyBefore = null;
      this.historyFilters = Object.fromEntries(new FormData(document.getElementById('historyFilters')));
    }
    if (!authManager.isAuthenticated()) {
      const { q, type } = this.historyFilters;
      const history = this.guestHistory().filter(entry =>
        (!type || entry.type === type) && entry.title.toLowerCase().includes(q.trim().toLowerCase()));
      if (!history.length) list.textContent = 'No hay descargas en esta pestaña con estos filtros.';
      for (const entry of history) this.addHistoryItem(list, entry);
      return;
    }
    try {
      const filters = { ...this.historyFilters, limit: 25 };
      if (append) filters.before = this.historyBefore;
      const history = await api.getHistory(filters);
      if (this.historyRequest !== requestId) return;
      if (!history.length && !append) list.textContent = 'No hay descargas con estos filtros.';
      for (const entry of history) this.addHistoryItem(list, entry);
      this.historyBefore = history.at(-1)?.id;
      more.hidden = history.length < 25;
    } catch (error) {
      if (this.historyRequest === requestId) this.showToast(error.message, 'error');
    }
  }

  addHistoryItem(list, entry) {
    const card = document.createElement('div');
    card.className = 'history-card';
    const info = document.createElement('div');
    info.className = 'history-text';
    const title = document.createElement('div');
    title.className = 'history-title-text';
    title.textContent = entry.title;
    const date = document.createElement('div');
    date.className = 'history-date';
    date.textContent = `${entry.type === 'audio' ? 'Audio' : 'Video'} · ${new Date(entry.date).toLocaleString()}`;
    info.append(title, date);
    card.append(info);
    const actions = document.createElement('div');
    actions.className = 'history-actions';
    const action = (label, handler) => {
      const button = document.createElement('button');
      button.className = 'btn-history-link';
      button.textContent = label;
      button.addEventListener('click', async () => {
        button.disabled = true;
        try { await handler(); } catch (error) { this.showToast(error.message, 'error'); }
        finally { button.disabled = false; }
      });
      actions.append(button);
    };
    if (this.extractVideoId(entry.url || '')) action('Vista previa', () => this.openPreview(entry.url));
    if (entry.task_status === 'completed') action('Guardar', async () => {
      const task = await api.getTaskStatus(entry.task_id);
      if (!task.file_url) throw new Error('El archivo ya no está disponible');
      api.downloadFile(task.file_url);
    });
    if (/^https?:\/\//i.test(entry.url || '') && ['audio', 'video'].includes(entry.type)) {
      action('Volver a descargar', async () => {
        const result = await api.repeatHistory(entry.id);
        this.trackTask({ id: result.task_id, status: result.status, titulo: entry.title, tipo: entry.type }, true);
        this.switchPage('search');
        this.showToast('Descarga añadida a la cola', 'success');
      });
    }
    if (actions.childElementCount) card.append(actions);
    list.append(card);
  }

  async changePassword(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    try {
      await authManager.changePassword(values.get('current'), values.get('next'));
      form.reset();
      document.getElementById('passwordDialog').close();
      this.showToast('Contraseña actualizada', 'success');
    } catch (error) { this.showToast(error.message, 'error'); }
  }

  async loadAdminStats() {
    const user = authManager.getCurrentUser();
    if (!user?.is_admin) { this.showToast('Acceso denegado', 'error'); this.switchPage('search'); return; }

    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/stats`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      this.renderAdminStats(data);
      await Promise.all([
        this.loadAdminUsers(), this.loadAdminDownloads(), this.loadAdminSessions(),
        this.loadAdminSettings(), this.loadAdminJobs(), this.loadAdminAudit()
      ]);
    } catch (err) {
      this.showToast(`Error: ${err.message}`, 'error');
    }
  }

  async adminRequest(path, options) {
    return api.handleResponse(await api.fetchWithAuth(`/api/admin/${path}`, options));
  }

  async runAdminDiagnostics() {
    const button = document.getElementById('btnAdminDiagnostics');
    const status = document.getElementById('adminDiagnosticsStatus');
    button.disabled = true;
    status.textContent = 'Comprobando servicios…';
    document.getElementById('adminDiagnosticsTable').replaceChildren();
    try {
      const { checks } = await this.adminRequest('diagnostics', { method: 'POST' });
      this.renderAdminTable('adminDiagnosticsTable', ['Servicio', 'Resultado', 'Tiempo', 'Detalle'],
        checks.map(check => [check.name, check.ok ? 'Disponible' : 'Falló', `${check.duration_ms} ms`, check.detail]));
      status.textContent = `${checks.filter(check => check.ok).length} de ${checks.length} comprobaciones correctas.`;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  async loadAdminSettings() {
    const settings = await this.adminRequest('settings');
    const fields = document.getElementById('adminSettingsForm').elements;
    for (const [name, value] of Object.entries(settings)) {
      if (typeof value === 'boolean') fields.namedItem(name).checked = value;
      else fields.namedItem(name).value = value;
    }
  }

  async saveAdminSettings(event) {
    event.preventDefault();
    const fields = event.currentTarget.elements;
    const body = {
      parallel_jobs: fields.parallel_jobs.valueAsNumber,
      retention_hours: fields.retention_hours.valueAsNumber,
      cache_seconds: fields.cache_seconds.valueAsNumber,
      queue_paused: fields.queue_paused.checked,
      guest_downloads: fields.guest_downloads.checked,
      max_job_size_mb: fields.max_job_size_mb ? (isNaN(fields.max_job_size_mb.valueAsNumber) ? 0 : fields.max_job_size_mb.valueAsNumber) : 10240,
      max_user_quota_mb: fields.max_user_quota_mb ? (isNaN(fields.max_user_quota_mb.valueAsNumber) ? 0 : fields.max_user_quota_mb.valueAsNumber) : 51200,
      admin_unlimited_storage: fields.admin_unlimited_storage ? fields.admin_unlimited_storage.checked : true
    };
    try {
      await this.adminRequest('settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      });
      this.showToast('Configuración guardada', 'success');
      await this.loadAdminAudit();
    } catch (error) { this.showToast(error.message, 'error'); }
  }

  renderAdminTable(id, columns, rows) {
    const container = document.getElementById(id);
    container.replaceChildren();
    if (!rows.length) { container.textContent = 'No hay registros.'; return; }
    const table = document.createElement('table');
    table.className = 'admin-table';
    const head = table.createTHead().insertRow();
    for (const label of columns) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = label;
      head.append(cell);
    }
    const body = table.createTBody();
    for (const values of rows) {
      const row = body.insertRow();
      for (const value of values) {
        const cell = row.insertCell();
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value ?? '—';
      }
    }
    container.append(table);
  }

  async loadAdminJobs() {
    const filter = document.getElementById('adminJobFilter');
    const origin = document.getElementById('adminJobOwner');
    const status = filter.value;
    const owner = origin.value;
    const result = await this.adminRequest(`jobs?${new URLSearchParams({ status, owner })}`);
    if (filter.value !== status || origin.value !== owner) return;
    const labels = Object.fromEntries([...filter.options].map(option => [option.value, option.textContent]));
    document.getElementById('adminJobCounts').textContent = Object.entries(result.counts)
      .map(([key, value]) => `${labels[key] || key} · ${value}`).join('  |  ');
    const allowed = {
      pending: ['pause', 'cancel'], downloading: ['pause', 'cancel'], pausing: ['cancel'],
      paused: ['resume', 'cancel'], error: ['retry'], cancelled: ['retry'], expired: ['retry']
    };
    const captions = {
      pause: 'Pausar', cancel: 'Cancelar', resume: 'Reanudar', retry: 'Reintentar',
      prioritize: 'Dar prioridad', normal_priority: 'Quitar prioridad'
    };
    const rows = result.jobs.map(job => {
      const controls = document.createElement('div');
      controls.className = 'table-controls';
      const actions = [...(allowed[job.status] || [])];
      if (job.status === 'pending') actions.unshift(job.priority_at ? 'normal_priority' : 'prioritize');
      for (const action of actions) {
        const button = document.createElement('button');
        button.className = 'btn-refresh';
        button.textContent = captions[action];
        button.addEventListener('click', async () => {
          if (action === 'cancel' && !confirm('¿Cancelar esta tarea?')) return;
          button.disabled = true;
          try {
            await this.adminRequest(`jobs/${job.id}/${action}`, { method: 'POST' });
            await Promise.all([this.loadAdminJobs(), this.loadAdminAudit()]);
          } catch (error) { this.showToast(error.message, 'error'); }
          finally { button.disabled = false; }
        });
        controls.append(button);
      }
      const statusLabel = labels[job.status] + (job.status === 'pending' && job.priority_at ? ' · Prioritaria' : '');
      return [job.titulo, job.username || 'Invitado', statusLabel, `${job.progress}%`,
      job.attempts, job.error, controls];
    });
    this.renderAdminTable('adminJobsTable', ['Tarea', 'Usuario', 'Estado', 'Progreso', 'Intentos', 'Error', 'Acciones'], rows);
  }

  async loadAdminAudit() {
    const events = await this.adminRequest('audit');
    const labels = {
      settings_update: 'Configuración guardada', cache_clear: 'Caché vaciada',
      cleanup: 'Archivos eliminados', session_revoke: 'Sesión revocada',
      user_update: 'Usuario actualizado', user_delete: 'Usuario eliminado',
      task_pause: 'Tarea pausada', task_cancel: 'Tarea cancelada',
      task_resume: 'Tarea reanudada', task_retry: 'Tarea reintentada'
    };
    this.renderAdminTable('adminAuditTable', ['Fecha', 'Administrador', 'Acción', 'Detalle'],
      events.map(event => [new Date(event.created_at).toLocaleString(), event.username,
      labels[event.action] || event.action, event.target]));
  }

  renderAdminStats(data) {
    const el = document.getElementById('adminStatsContent');
    if (!el) return;
    el.innerHTML = `
      <div class="admin-stat-card">
        <div class="stat-value">${data.users.total}</div>
        <div class="stat-label">Usuarios</div>
        <div class="stat-sublabel">${data.users.active} activos</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.downloads.total}</div>
        <div class="stat-label">Descargas</div>
        <div class="stat-sublabel">${data.downloads.today} hoy</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.system.disk_usage_mb.toFixed(1)} MB</div>
        <div class="stat-label">Archivos de DynaTube</div>
        <div class="stat-sublabel">${data.system.downloads_mb.toFixed(1)} MB en descargas · ${data.system.temporary_mb.toFixed(1)} MB en conversión</div>
        <div class="stat-sublabel">${(data.system.free_mb / 1024).toFixed(1)} GB libres en el disco de descargas</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.system.active_tasks}</div>
        <div class="stat-label">Tareas Activas</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.activity.failures}</div>
        <div class="stat-label">Descargas con error en 24 h</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.activity.guests + data.activity.accounts}</div>
        <div class="stat-label">Tareas creadas en 24 h</div>
        <div class="stat-sublabel">${data.activity.guests} de invitados · ${data.activity.accounts} de cuentas</div>
      </div>
    `;
  }

  async loadAdminUsers() {
    const el = document.getElementById('adminUsersTable');
    if (!el) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/users`);
      const users = await res.json();
      el.innerHTML = `
        <div class="admin-section-title">👥 Usuarios del Sistema</div>
        <div class="admin-table-wrap">
          <table>
            <thead>
              <tr><th>ID</th><th>Usuario</th><th>Email</th><th>Descargas</th><th>Estado</th><th>Rol</th><th>Acciones</th></tr>
            </thead>
            <tbody>
              ${users.map(u => `
                <tr>
                  <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">#${u.id}</code></td>
                  <td><strong>${this.escapeHtml(u.username)}</strong></td>
                  <td style="color:var(--text-secondary)">${this.escapeHtml(u.email)}</td>
                  <td style="text-align:center">${u.download_count}</td>
                  <td><span class="badge ${u.is_active ? 'badge-active' : 'badge-inactive'}">${u.is_active ? 'Activo' : 'Inactivo'}</span></td>
                  <td>${u.is_admin ? '<span class="badge badge-admin">Admin</span>' : '<span style="color:var(--text-muted)">—</span>'}</td>
                  <td>
                    <button class="btn-table ${u.is_active ? 'btn-table-deactivate' : 'btn-table-activate'}" onclick="app.toggleUserActive(${u.id},${!u.is_active})">${u.is_active ? 'Desactivar' : 'Activar'}</button>
                    <button class="btn-table btn-table-admin" onclick="app.toggleUserAdmin(${u.id},${!u.is_admin})">${u.is_admin ? 'Quitar Admin' : 'Hacer Admin'}</button>
                    ${u.id !== authManager.getCurrentUser()?.id ? `<button class="btn-table btn-table-delete" onclick="app.deleteUser(${u.id})">🗑</button>` : ''}
                  </td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    } catch { }
  }

  async loadAdminDownloads() {
    const el = document.getElementById('adminDownloadsTable');
    if (!el) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/downloads?limit=50`);
      const dls = await res.json();
      el.innerHTML = `
        <div class="admin-section-title">⬇️ Últimas Descargas</div>
        <div class="admin-table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Usuario</th><th>Título</th><th>Tipo</th><th>Fecha</th></tr></thead>
            <tbody>
              ${dls.slice(0, 25).map(d => `
                <tr>
                  <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">#${d.id}</code></td>
                  <td><strong>${this.escapeHtml(d.username || 'Anónimo')}</strong></td>
                  <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${this.escapeHtml(d.title)}</td>
                  <td>${d.type === 'audio' ? '🎵 MP3' : '🎬 MP4'}</td>
                  <td style="color:var(--text-secondary);font-family:var(--font-mono);font-size:11px">${new Date(d.date).toLocaleString()}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    } catch { }
  }

  async loadAdminSessions() {
    const el = document.getElementById('adminSessionsTable');
    if (!el) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/sessions`);
      const sessions = await res.json();
      el.innerHTML = `
        <div class="admin-section-title">🔐 Sesiones Activas</div>
        <div class="admin-table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Usuario</th><th>IP</th><th>Creada</th><th>Acción</th></tr></thead>
            <tbody>
              ${sessions.map(s => `
                <tr>
                  <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">#${s.id}</code></td>
                  <td><strong>${this.escapeHtml(s.username)}</strong></td>
                  <td style="font-family:var(--font-mono);font-size:11px">${s.ip_address}</td>
                  <td style="font-family:var(--font-mono);font-size:11px;color:var(--text-secondary)">${new Date(s.created_at).toLocaleString()}</td>
                  <td><button class="btn-table btn-table-revoke" onclick="app.revokeSession(${s.id})">Revocar</button></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    } catch { }
  }

  async toggleUserActive(userId, isActive) {
    if (!confirm(`¿${isActive ? 'Activar' : 'Desactivar'} este usuario?`)) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/users/${userId}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ is_active: isActive })
      });
      if (!res.ok) throw new Error();
      this.showToast('Usuario actualizado', 'success');
      this.loadAdminUsers();
    } catch { this.showToast('Error actualizando usuario', 'error'); }
  }

  async toggleUserAdmin(userId, isAdmin) {
    if (!confirm(`¿${isAdmin ? 'Otorgar' : 'Quitar'} permisos de admin?`)) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/users/${userId}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ is_admin: isAdmin })
      });
      if (!res.ok) throw new Error();
      this.showToast('Permisos actualizados', 'success');
      this.loadAdminUsers();
    } catch { this.showToast('Error actualizando permisos', 'error'); }
  }

  async deleteUser(userId) {
    if (!confirm('⚠️ ¿Eliminar usuario? Esta acción es IRREVERSIBLE.')) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/users/${userId}`, { method: 'DELETE' });
      if (!res.ok) throw new Error();
      this.showToast('Usuario eliminado', 'success');
      this.loadAdminUsers();
    } catch { this.showToast('Error eliminando usuario', 'error'); }
  }

  async revokeSession(sessionId) {
    if (!confirm('¿Revocar esta sesión?')) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/sessions/${sessionId}`, { method: 'DELETE' });
      if (!res.ok) throw new Error();
      this.showToast('Sesión revocada', 'success');
      this.loadAdminSessions();
    } catch { this.showToast('Error revocando sesión', 'error'); }
  }

  async adminForceCleanup() {
    if (!confirm('¿Eliminar los archivos de las tareas finalizadas?')) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/cleanup`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      this.showToast(data.message, 'success');
      this.loadAdminStats();
    } catch (err) { this.showToast(`Error: ${err.message}`, 'error'); }
  }

  // ==========================================
  // UI HELPERS
  // ==========================================
  showLoading(show) {
    const el = document.getElementById('loadingSpinner');
    if (el) el.style.display = show ? 'flex' : 'none';
  }

  setStatus(text, isError = false) {
    const el = document.getElementById('statusText');
    const dot = document.getElementById('statusDot');
    if (el) el.textContent = text;
    if (dot) dot.classList.toggle('error', isError);
  }

  showToast(message, type = 'info') {
    const icons = { success: '✅', error: '❌', info: 'ℹ️' };
    const container = document.getElementById('toastContainer');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `<span class="toast-icon">${icons[type] || '•'}</span><span>${this.escapeHtml(message)}</span>`;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.animation = 'toastIn 0.25s reverse ease-in';
      setTimeout(() => toast.remove(), 250);
    }, 3200);
  }

  escapeHtml(text) {
    const d = document.createElement('div');
    d.textContent = String(text ?? '');
    return d.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;');
  }

  // ==========================================
  // INFINITE SCROLL (corregido)
  // ==========================================
  setupInfiniteScroll() {
    const results = document.querySelector('.results-container');
    const main = document.querySelector('.main-content');
    const mobile = window.matchMedia('(max-width: 900px)');
    const loadMore = event => {
      const container = event.currentTarget;
      if (this.currentPage !== 'search' || container !== (mobile.matches ? main : results)) return;
      if (this.isSearching || !this.currentSearchQuery || this.allResultsLoaded) return;
      // Cargar más cuando falten 200px para llegar al fondo
      const scrollBottom = container.scrollHeight - container.scrollTop - container.clientHeight;
      if (scrollBottom < 200) {
        this.executeSearch();
      }
    };
    results.addEventListener('scroll', loadMore, { passive: true });
    main.addEventListener('scroll', loadMore, { passive: true });
  }
}

// ==========================================
// BOOT
// ==========================================
document.addEventListener('DOMContentLoaded', () => {
  window.app = new DynatubeApp();
});
