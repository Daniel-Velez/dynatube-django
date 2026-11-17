// ==========================================
// DYNATUBE PRO — MAIN APP v3.0
// ==========================================

class DynatubeApp {
  constructor() {
    this.currentPage = 'search';
    this.downloadQueue = new Map();   // taskId → { id, titulo, tipo, status, progress, paused }
    this.pollingIntervals = new Map();  // Tasks followed by the shared polling timer.
    this.isSearching = false;
    this.currentSearchQuery = '';
    this.currentSearchIndex = 0;
    this.allResultsLoaded = false;      // para scroll infinito

    this.init();
    this.updateUserProfile();
    this.setupAuthEventListeners();
    this.initStartup();
  }

  async initStartup() {
    await this.syncSessionAndPublicConfig();
    this.restoreQueue();
  }

  async syncSessionAndPublicConfig() {
    try {
      await authManager.syncSessionWithDjango();
      this.updateUserProfile();
    } catch {}
    try {
      const res = await fetch('/api/config', { credentials: 'same-origin' });
      if (res.ok) {
        const cfg = await res.json();
        this.applyPublicConfig(cfg);
      }
    } catch {}
  }

  applyPublicConfig(cfg) {
    const banner = document.getElementById('systemNoticeBanner');
    if (banner) {
      if (cfg.system_notice) {
        banner.hidden = false;
        banner.textContent = `📢 Aviso del Servidor: ${cfg.system_notice}`;
      } else {
        banner.hidden = true;
      }
    }
    const regSwitch = document.getElementById('registerSwitchRow');
    if (regSwitch) {
      regSwitch.style.display = cfg.allow_registration === false ? 'none' : '';
    }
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
    document.getElementById('btnAdminCleanupFailedTop')?.addEventListener('click', () => this.adminCleanupFailed());
    document.getElementById('btnAdminCleanupFailedQueue')?.addEventListener('click', () => this.adminCleanupFailed());
    document.getElementById('btnDangerCleanupFailed')?.addEventListener('click', () => this.adminCleanupFailed());
    document.getElementById('btnRefreshAdminStats')?.addEventListener('click', () => this.loadAdminStats());
    document.getElementById('btnRefreshStorage')?.addEventListener('click', () => this.loadAdminStorage());
    document.getElementById('btnQuickToggleQueue')?.addEventListener('click', () => this.adminBulkAction('toggle_pause_queue'));
    document.getElementById('btnAdminBulkRetry')?.addEventListener('click', () => this.adminBulkAction('retry_failed'));
    document.getElementById('btnAdminBulkCancel')?.addEventListener('click', () => {
      if (confirm('¿Cancelar todas las tareas activas en el servidor?')) this.adminBulkAction('cancel_active');
    });
    document.getElementById('adminSettingsForm').addEventListener('submit', event => this.saveAdminSettings(event));
    document.getElementById('adminCreateUserForm')?.addEventListener('submit', event => this.createAdminUser(event));
    document.getElementById('adminJobFilter').addEventListener('change', () => this.loadAdminJobs().catch(error => this.showToast(error.message, 'error')));
    document.getElementById('adminJobOwner').addEventListener('change', () => this.loadAdminJobs().catch(error => this.showToast(error.message, 'error')));
    document.getElementById('adminJobSearch')?.addEventListener('input', () => this.loadAdminJobs().catch(() => {}));
    document.getElementById('adminUserSearch')?.addEventListener('input', e => this.filterAdminUsersTable(e.target.value));
    document.querySelectorAll('.admin-tab-btn').forEach(btn => {
      btn.addEventListener('click', () => this.switchAdminTab(btn.dataset.adminTab));
    });
    document.getElementById('btnAdminDiagnostics').addEventListener('click', () => this.runAdminDiagnostics());
    document.getElementById('btnSaveCookies')?.addEventListener('click', () => this.saveAdminCookies());
    document.getElementById('btnDeleteCookies')?.addEventListener('click', () => this.deleteAdminCookies());
    document.getElementById('adminCookieFileInput')?.addEventListener('change', e => this.handleCookieFileUpload(e));
    document.getElementById('btnUpdateYtdlp')?.addEventListener('click', () => this.updateAdminYtdlp());
    document.getElementById('btnAdminFailures').addEventListener('click', () => {
      const filter = document.getElementById('adminJobFilter');
      filter.value = filter.value === 'error' ? '' : 'error';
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
      this.clearAuthAlert();
      document.getElementById('loginForm').classList.remove('active');
      document.getElementById('registerForm').classList.add('active');
    });
    document.getElementById('showLogin')?.addEventListener('click', e => {
      e.preventDefault();
      this.clearAuthAlert();
      document.getElementById('registerForm').classList.remove('active');
      document.getElementById('loginForm').classList.add('active');
    });
    document.getElementById('loginForm')?.addEventListener('submit', e => {
      e.preventDefault();
      this.handleLogin();
    });
    document.getElementById('registerForm')?.addEventListener('submit', e => {
      e.preventDefault();
      this.handleRegister();
    });
    document.querySelectorAll('.btn-toggle-pwd').forEach(btn => {
      btn.addEventListener('click', () => {
        const input = document.getElementById(btn.dataset.target);
        if (!input) return;
        input.type = input.type === 'password' ? 'text' : 'password';
        btn.textContent = input.type === 'password' ? '👁️' : '🙈';
      });
    });
  }

  registerServiceWorker() {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).catch(() => { });
    }
  }

  // ==========================================
  // AUTH (Sesión Nativa de Django)
  // ==========================================
  clearAuthAlert() {
    const box = document.getElementById('authAlertBox');
    if (box) { box.hidden = true; box.textContent = ''; }
  }

  async handleLogin() {
    this.clearAuthAlert();
    const username = document.getElementById('loginUsername').value.trim();
    const password = document.getElementById('loginPassword').value;
    const rememberMe = document.getElementById('loginRememberMe')?.checked ?? true;
    const btn = document.getElementById('btnLogin');
    if (!username || !password) return this.showAuthError('Ingresa tu usuario/correo y contraseña');

    btn.classList.add('loading'); btn.disabled = true;
    try {
      await authManager.login(username, password, rememberMe);
      document.getElementById('authScreen').close();
      document.getElementById('loginPassword').value = '';
      this.updateUserProfile();
      this.restoreQueue();
      if (this.currentPage === 'history') this.loadHistory();
      this.showToast('¡Sesión iniciada correctamente!', 'success');
    } catch (err) {
      this.showAuthError(err.message);
    } finally {
      btn.classList.remove('loading'); btn.disabled = false;
    }
  }

  async handleRegister() {
    this.clearAuthAlert();
    const username = document.getElementById('registerUsername').value.trim();
    const email = document.getElementById('registerEmail').value.trim();
    const fullName = document.getElementById('registerFullName').value.trim();
    const password = document.getElementById('registerPassword').value;
    const confirm = document.getElementById('registerPasswordConfirm').value;
    const btn = document.getElementById('btnRegister');

    if (!username || !email || !password) return this.showAuthError('Completa usuario, correo y contraseña', 'register');
    if (password !== confirm) return this.showAuthError('Las contraseñas no coinciden', 'register');
    if (password.length < 8) return this.showAuthError('La contraseña debe tener al menos 8 caracteres', 'register');

    btn.classList.add('loading'); btn.disabled = true;
    try {
      await authManager.register(username, email, password, fullName);
      document.getElementById('authScreen').close();
      this.updateUserProfile();
      this.restoreQueue();
      this.showToast('¡Cuenta creada y sesión iniciada!', 'success');
    } catch (err) {
      this.showAuthError(err.message, 'register');
    } finally {
      btn.classList.remove('loading'); btn.disabled = false;
    }
  }

  showAuthError(msg) {
    const box = document.getElementById('authAlertBox');
    if (box) {
      box.hidden = false;
      box.textContent = `⚠️ ${msg}`;
    }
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
      this.adminRefresh = setInterval(() => {
        if (document.getElementById('adminLiveToggle')?.checked) {
          this.refreshAdminLiveTick().catch(() => {});
        }
      }, 15000);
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
      clearInterval(this.queuePollTimer);
      this.queuePollTimer = null;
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
    this.pollingIntervals.delete(taskId);
    if (!this.pollingIntervals.size) {
      clearInterval(this.queuePollTimer);
      this.queuePollTimer = null;
    }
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
    this.pollingIntervals.set(taskId, true);
    if (this.queuePollTimer) return;
    this.queuePollTimer = setInterval(async () => {
      if (this.queuePollPending || Date.now() < (this.queuePollRetryAt || 0)) return;
      this.queuePollPending = true;
      const generation = this.queueRestoreRequest;
      const tracked = new Set(this.pollingIntervals.keys());
      try {
        const tasks = await api.getTasks();
        if (generation !== this.queueRestoreRequest) return;
        const byId = new Map(tasks.map(t => [t.id, t]));
        for (const id of tracked) {
          const task = byId.get(id);
          if (!task) { this.removeTask(id); continue; }
          this.trackTask(task);
          if (['completed', 'error', 'paused', 'expired'].includes(task.status)) this.stopPolling(id);
        }
        this.queuePollFailures = 0;
      } catch (error) {
        this.queuePollFailures = (this.queuePollFailures || 0) + 1;
        this.queuePollRetryAt = Date.now() + Math.min(30000, 2000 * 2 ** this.queuePollFailures);
        if (error.status && error.status < 500 && error.status !== 429) {
          clearInterval(this.queuePollTimer);
          this.queuePollTimer = null;
          this.pollingIntervals.clear();
          this.showToast(error.message, 'error');
        }
      } finally { this.queuePollPending = false; }
    }, 3000);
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

  switchAdminTab(tab) {
    document.querySelectorAll('.admin-tab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.adminTab === tab);
    });
    document.querySelectorAll('#admin-page [data-admin-pane]').forEach(pane => {
      pane.style.display = (tab === 'all' || pane.dataset.adminPane === tab) ? '' : 'none';
    });
  }

  async refreshAdminLiveTick() {
    if (this.currentPage !== 'admin') return;
    try {
      const [statsRes] = await Promise.all([
        authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/stats`),
        this.loadAdminJobs(),
      ]);
      if (statsRes.ok) {
        const data = await statsRes.json();
        this.renderAdminStats(data);
      }
    } catch {}
  }

  async loadAdminStats() {
    const user = authManager.getCurrentUser();
    if (!user?.is_admin) { this.showToast('Acceso denegado', 'error'); this.switchPage('search'); return; }

    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/stats`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      this.renderAdminStats(data);
      this.renderAdminCharts(data);
      await Promise.all([
        this.loadAdminUsers(), this.loadAdminDownloads(), this.loadAdminSessions(),
        this.loadAdminSettings(), this.loadAdminJobs(), this.loadAdminStorage(),
        this.loadAdminCookies(), this.loadAdminSystemInfo(), this.loadAdminAudit()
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
        checks.map(check => {
          const badge = document.createElement('span');
          badge.className = `badge ${check.ok ? 'badge-active' : 'badge-inactive'}`;
          badge.textContent = check.ok ? '✔ Disponible' : '✖ Falló';
          return [check.name, badge, `${check.duration_ms} ms`, check.detail];
        }));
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
      const item = fields.namedItem(name);
      if (!item) continue;
      if (typeof value === 'boolean') item.checked = value;
      else item.value = value;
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
      allow_registration: fields.allow_registration ? fields.allow_registration.checked : true,
      max_job_size_mb: fields.max_job_size_mb ? (isNaN(fields.max_job_size_mb.valueAsNumber) ? 0 : fields.max_job_size_mb.valueAsNumber) : 10240,
      max_user_quota_mb: fields.max_user_quota_mb ? (isNaN(fields.max_user_quota_mb.valueAsNumber) ? 0 : fields.max_user_quota_mb.valueAsNumber) : 51200,
      max_total_storage_mb: fields.max_total_storage_mb ? (isNaN(fields.max_total_storage_mb.valueAsNumber) ? 0 : fields.max_total_storage_mb.valueAsNumber) : 102400,
      rate_limit_mbps: fields.rate_limit_mbps ? (isNaN(fields.rate_limit_mbps.valueAsNumber) ? 0 : fields.rate_limit_mbps.valueAsNumber) : 0,
      max_active_per_user: fields.max_active_per_user ? (isNaN(fields.max_active_per_user.valueAsNumber) ? 10 : fields.max_active_per_user.valueAsNumber) : 10,
      system_notice: fields.system_notice ? fields.system_notice.value.trim() : '',
      admin_unlimited_storage: fields.admin_unlimited_storage ? fields.admin_unlimited_storage.checked : true
    };
    try {
      const updated = await this.adminRequest('settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      });
      this.applyPublicConfig(updated);
      this.showToast('Configuración guardada', 'success');
      await Promise.all([this.loadAdminAudit(), this.refreshAdminLiveTick()]);
    } catch (error) { this.showToast(error.message, 'error'); }
  }

  renderAdminTable(id, columns, rows) {
    const container = document.getElementById(id);
    if (!container) return;
    container.replaceChildren();
    if (!rows.length) { container.textContent = 'No hay registros para mostrar.'; return; }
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
    const searchEl = document.getElementById('adminJobSearch');
    if (!filter || !origin) return;
    const status = filter.value;
    const owner = origin.value;
    const q = searchEl ? searchEl.value.trim() : '';
    const result = await this.adminRequest(`jobs?${new URLSearchParams({ status, owner, q })}`);
    if (filter.value !== status || origin.value !== owner) return;
    const labels = Object.fromEntries([...filter.options].map(option => [option.value, option.textContent]));

    // Render clickable status pills
    const countsContainer = document.getElementById('adminJobCounts');
    if (countsContainer) {
      countsContainer.replaceChildren();
      const totalAll = Object.values(result.counts).reduce((a, b) => a + b, 0);
      const makePill = (key, label, count) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `status-pill-btn ${filter.value === key ? 'active' : ''}`;
        btn.textContent = `${label} · ${count}`;
        btn.addEventListener('click', () => {
          filter.value = key;
          filter.dispatchEvent(new Event('change'));
        });
        return btn;
      };
      countsContainer.append(makePill('', 'Todas', totalAll));
      for (const [key, value] of Object.entries(result.counts)) {
        countsContainer.append(makePill(key, labels[key] || key, value));
      }
    }

    const allowed = {
      pending: ['pause', 'cancel', 'delete'],
      downloading: ['pause', 'cancel'],
      pausing: ['cancel'],
      paused: ['resume', 'cancel', 'delete'],
      completed: ['delete'],
      error: ['retry', 'delete'],
      cancelled: ['retry', 'delete'],
      expired: ['retry', 'delete']
    };
    const captions = {
      pause: '⏸ Pausar', cancel: '✖ Cancelar', resume: '▶ Reanudar', retry: '🔄 Reintentar',
      prioritize: '⚡ Prioridad', normal_priority: 'Normal', delete: '🗑️ Borrar'
    };
    const rows = result.jobs.map(job => {
      const controls = document.createElement('div');
      controls.className = 'table-controls';
      const actions = [...(allowed[job.status] || [])];
      if (job.status === 'pending') actions.unshift(job.priority_at ? 'normal_priority' : 'prioritize');
      for (const action of actions) {
        const button = document.createElement('button');
        button.className = action === 'delete' ? 'btn-table btn-table-delete' : 'btn-table';
        button.textContent = captions[action];
        button.addEventListener('click', async () => {
          if (action === 'cancel' && !confirm('¿Cancelar esta tarea?')) return;
          if (action === 'delete' && !confirm('¿Eliminar esta tarea y borrar sus archivos del disco?')) return;
          button.disabled = true;
          try {
            await this.adminRequest(`jobs/${job.id}/${action}`, { method: 'POST' });
            await Promise.all([this.loadAdminJobs(), this.loadAdminStorage(), this.loadAdminAudit()]);
          } catch (error) { this.showToast(error.message, 'error'); }
          finally { button.disabled = false; }
        });
        controls.append(button);
      }
      const statusBadge = document.createElement('span');
      statusBadge.className = `badge ${job.status === 'completed' ? 'badge-active' : job.status === 'error' ? 'badge-inactive' : job.status === 'downloading' ? 'badge-admin' : ''}`;
      statusBadge.textContent = (labels[job.status] || job.status) + (job.status === 'pending' && job.priority_at ? ' ⚡' : '');

      const progWrap = document.createElement('div');
      progWrap.innerHTML = `<div class="admin-mini-progress"><span style="width:${job.progress || 0}%"></span></div><strong>${job.progress || 0}%</strong> <span style="color:var(--text-secondary);font-size:11px">(${job.disk_mb || 0} MB)</span>`;

      const errNode = document.createElement('span');
      errNode.style.color = job.error ? 'var(--accent-red)' : 'var(--text-muted)';
      errNode.style.fontSize = '12px';
      errNode.textContent = job.error || '—';

      return [job.titulo, job.username || 'Invitado', statusBadge, progWrap, job.attempts, errNode, controls];
    });
    this.renderAdminTable('adminJobsTable', ['Tarea', 'Usuario', 'Estado', 'Progreso / Disco', 'Intentos', 'Detalle de Error', 'Acciones'], rows);
  }

  async loadAdminStorage(offset = 0) {
    const container = document.getElementById('adminStorageTable');
    if (!container) return;
    try {
      const { items, has_more } = await this.adminRequest(`storage?offset=${offset}`);
      const statusNames = {
        completed: 'Completada', downloading: 'Descargando', pending: 'En espera',
        paused: 'Pausada', error: 'Con error', cancelled: 'Cancelada',
        expired: 'Vencida', orphan: 'Huérfana (Sin tarea)'
      };
      const rows = items.map(item => {
        const badge = document.createElement('span');
        const isBad = ['error', 'cancelled', 'expired', 'orphan'].includes(item.job_status) || item.has_incomplete;
        badge.className = `badge ${item.job_status === 'completed' ? 'badge-active' : isBad ? 'badge-inactive' : 'badge-warn'}`;
        badge.textContent = (statusNames[item.job_status] || item.job_status) + (item.has_incomplete ? ' · .part incompleto' : '');

        const delBtn = document.createElement('button');
        delBtn.className = 'btn-table btn-table-delete';
        delBtn.textContent = '🗑️ Eliminar carpeta';
        delBtn.disabled = ['pending', 'downloading', 'pausing', 'paused', 'cancelling'].includes(item.job_status);
        delBtn.addEventListener('click', () => this.deleteStorageFolder(item.folder, item.title));

        const folderCode = document.createElement('code');
        folderCode.style.fontSize = '11px';
        folderCode.textContent = item.folder.slice(0, 12) + '…';
        folderCode.title = item.folder;

        return [
          item.title,
          folderCode,
          item.username,
          badge,
          `${item.size_mb} MB`,
          new Date(item.updated_at).toLocaleString(),
          delBtn
        ];
      });
      this.renderAdminTable('adminStorageTable', ['Video / Carpeta', 'ID', 'Usuario', 'Estado en Disco', 'Tamaño', 'Modificado', 'Acción'], rows);
      const navigation = document.createElement('div');
      navigation.className = 'table-controls';
      for (const [label, next, disabled] of [['Anterior', Math.max(0, offset - 100), offset === 0], ['Siguiente', offset + 100, !has_more]]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn-table';
        button.textContent = label;
        button.disabled = disabled;
        button.addEventListener('click', () => this.loadAdminStorage(next));
        navigation.append(button);
      }
      container.append(navigation);
    } catch (err) {
      container.textContent = `No se pudo leer el almacenamiento: ${err.message}`;
    }
  }

  async deleteStorageFolder(folderName, title) {
    if (!confirm(`¿Eliminar físicamente la carpeta de "${title}" del disco?`)) return;
    try {
      const res = await this.adminRequest(`storage/${folderName}`, { method: 'DELETE' });
      this.showToast(res.message || 'Carpeta eliminada', 'success');
      await Promise.all([this.loadAdminStorage(), this.loadAdminJobs(), this.refreshAdminLiveTick(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async adminCleanupFailed() {
    if (!confirm('¿Borrar todos los archivos que no se descargaron por error, descargas incompletas (.part) y limpiar tareas fallidas de la cola?')) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/cleanup-failed`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ delete_records: true })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Error limpiando archivos fallidos');
      this.showToast(`🧹 ${data.message}`, 'success');
      await this.loadAdminStats();
    } catch (err) {
      this.showToast(`Error: ${err.message}`, 'error');
    }
  }

  async adminBulkAction(action) {
    try {
      const data = await this.adminRequest('jobs-bulk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action })
      });
      this.showToast(data.message || 'Acción ejecutada', 'success');
      await Promise.all([this.loadAdminStats(), this.loadAdminJobs(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async loadAdminAudit() {
    const events = await this.adminRequest('audit');
    const labels = {
      settings_update: '⚙️ Configuración guardada',
      cache_clear: '🧹 Caché vaciada',
      cleanup: '🗑️ Archivos finalizados limpiados',
      cleanup_failed: '🧹 Limpieza de descargas con error',
      storage_delete: '💾 Carpeta de disco eliminada',
      bulk_retry: '🔄 Reintento masivo',
      bulk_cancel: '⛔ Cancelación masiva',
      session_revoke: '🔐 Sesión revocada',
      user_create: '➕ Usuario creado',
      user_update: '👤 Usuario actualizado',
      user_delete: '🗑️ Usuario eliminado',
      task_pause: '⏸ Tarea pausada',
      task_cancel: '✖ Tarea cancelada',
      task_resume: '▶ Tarea reanudada',
      task_retry: '🔄 Tarea reintentada',
      task_delete: '🗑️ Tarea eliminada',
      task_prioritize: '⚡ Prioridad asignada',
      task_normal_priority: 'Prioridad normal'
    };
    this.renderAdminTable('adminAuditTable', ['Fecha', 'Administrador', 'Acción', 'Detalle'],
      events.map(event => [new Date(event.created_at).toLocaleString(), event.username,
      labels[event.action] || event.action, event.target]));
  }

  renderAdminStats(data) {
    const el = document.getElementById('adminStatsContent');
    if (!el) return;

    // Update top queue state badge & button
    const qBadge = document.getElementById('adminQueueStateBadge');
    const qBtn = document.getElementById('btnQuickToggleQueue');
    if (qBadge) {
      qBadge.className = `badge ${data.system.queue_paused ? 'badge-warn' : 'badge-active'}`;
      qBadge.textContent = data.system.queue_paused ? '⏸ Cola Pausada' : '🟢 Cola Activa';
    }
    if (qBtn) {
      qBtn.textContent = data.system.queue_paused ? '▶ Reanudar Cola' : '⏸ Pausar Cola';
    }

    // Update top cleanup badge
    const failedCount = (data.system.failed_Jobs_total || 0) + (data.system.orphan_folders_count || 0);
    const failedBadge = document.getElementById('failedCleanupBadge');
    if (failedBadge) {
      failedBadge.hidden = failedCount === 0 && (data.system.failed_storage_mb || 0) === 0;
      failedBadge.textContent = `${failedCount} (${(data.system.failed_storage_mb || 0).toFixed(1)} MB)`;
    }

    const diskPct = Math.min(100, data.system.disk_percent || 0);
    const totalDls = data.downloads.total || 1;
    const audioPct = Math.round(((data.downloads.audio || 0) / totalDls) * 100);

    el.innerHTML = `
      <div class="admin-stat-card">
        <div class="stat-value">${data.users.total} <span class="badge badge-admin">${data.users.admins || 1} Admin</span></div>
        <div class="stat-label">👥 Usuarios Registrados</div>
        <div class="stat-sublabel">${data.users.active} cuentas activas en el sistema</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.downloads.total} <span class="badge badge-active">+${data.downloads.today} hoy</span></div>
        <div class="stat-label">⬇️ Descargas Completadas</div>
        <div class="stat-progress-track"><div class="stat-progress-fill" style="width:${audioPct}%"></div></div>
        <div class="stat-sublabel">🎵 ${data.downloads.audio || 0} Audios MP3 · 🎬 ${data.downloads.video || 0} Videos MP4</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.system.disk_usage_mb.toFixed(1)} MB <span class="badge ${diskPct > 85 ? 'badge-inactive' : 'badge-active'}">${diskPct}% disco</span></div>
        <div class="stat-label">💾 Almacenamiento DynaTube</div>
        <div class="stat-progress-track"><div class="stat-progress-fill ${diskPct > 85 ? 'warn' : ''}" style="width:${diskPct}%"></div></div>
        <div class="stat-sublabel">${data.system.downloads_mb.toFixed(1)} MB descargas · ${(data.system.free_mb / 1024).toFixed(1)} GB libres en servidor</div>
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.system.active_tasks}</div>
        <div class="stat-label">⚡ Tareas Activas Ahora</div>
        <div class="stat-sublabel">${data.activity.completed || 0} completadas en las últimas 24 h</div>
      </div>
      <div class="admin-stat-card" style="border-color:${failedCount > 0 || data.system.failed_storage_mb > 0 ? 'rgba(245, 158, 11, 0.5)' : 'var(--border-color)'}">
        <div class="stat-value" style="color:${failedCount > 0 ? '#fbbf24' : 'var(--accent-cyan)'}">
          ${(data.system.failed_storage_mb || 0).toFixed(1)} MB
          <span class="badge ${failedCount > 0 ? 'badge-warn' : 'badge-active'}">${failedCount} pendientes</span>
        </div>
        <div class="stat-label">🧹 Archivos con Error / Incompletos</div>
        <div class="stat-sublabel">${data.activity.failures} fallos en 24h · ${data.system.orphan_folders_count || 0} carpetas huérfanas</div>
        ${(failedCount > 0 || data.system.failed_storage_mb > 0) ? `<button type="button" class="btn-cleanup-failed" style="margin-top:8px;width:100%;justify-content:center" onclick="app.adminCleanupFailed()">🧹 Borrar archivos fallidos ahora</button>` : ''}
      </div>
      <div class="admin-stat-card">
        <div class="stat-value">${data.activity.guests + data.activity.accounts}</div>
        <div class="stat-label">📈 Tráfico de Cola (24 h)</div>
        <div class="stat-sublabel">👤 ${data.activity.guests} de invitados · 🔐 ${data.activity.accounts} de cuentas</div>
      </div>
    `;
  }

  renderAdminCharts(data) {
    const container = document.getElementById('adminChartsContent');
    if (!container) return;
    const days = data.downloads_by_day || [];
    const maxCount = Math.max(1, ...days.map(d => d.count));
    const topUsers = data.top_users || [];
    const maxUserDl = Math.max(1, ...topUsers.map(u => u.download_count));
    const medals = ['🥇', '🥈', '🥉', '4️⃣', '5️⃣'];

    container.innerHTML = `
      <div class="admin-chart-card">
        <div class="admin-section-title">📊 Rendimiento de Descargas (Últimos 7 días)</div>
        <div class="bar-chart-wrap">
          ${days.map(d => {
            const heightPct = Math.max(6, Math.round((d.count / maxCount) * 100));
            return `
              <div class="bar-col" title="${d.date}: ${d.count} descargas">
                <span class="bar-val">${d.count}</span>
                <div class="bar-fill" style="height:${heightPct}%"></div>
                <span class="bar-lbl">${d.day}</span>
              </div>
            `;
          }).join('')}
        </div>
      </div>
      <div class="admin-chart-card">
        <div class="admin-section-title">🏆 Top Usuarios con Más Descargas</div>
        <div style="margin-top:10px">
          ${topUsers.length ? topUsers.map((u, idx) => {
            const pct = Math.round((u.download_count / maxUserDl) * 100);
            return `
              <div class="top-user-row">
                <div style="min-width:0;flex:1">
                  <div style="display:flex;justify-content:space-between;margin-bottom:4px">
                    <strong>${medals[idx] || '👤'} ${this.escapeHtml(u.username)}</strong>
                    <span class="badge badge-active">${u.download_count} descargas</span>
                  </div>
                  <div class="stat-progress-track" style="margin:0"><div class="stat-progress-fill" style="width:${pct}%"></div></div>
                </div>
              </div>
            `;
          }).join('') : '<p class="stat-sublabel">Aún no hay actividad registrada.</p>'}
        </div>
      </div>
    `;
  }

  async loadAdminUsers(offset = 0, query = this.adminUserQuery || '') {
    const el = document.getElementById('adminUsersTable');
    if (!el) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/users?offset=${offset}&q=${encodeURIComponent(query)}`);
      if (!res.ok) throw new Error('No se pudieron cargar los usuarios');
      this.adminUserOffset = offset;
      this.adminUserQuery = query;
      this.allAdminUsers = await res.json();
      this.renderAdminUsersList(this.allAdminUsers);
    } catch { }
  }

  filterAdminUsersTable(query) {
    clearTimeout(this.adminUserSearchTimer);
    this.adminUserSearchTimer = setTimeout(() => this.loadAdminUsers(0, (query || '').trim()), 300);
  }

  renderAdminUsersList(users) {
    const el = document.getElementById('adminUsersTable');
    if (!el) return;
    el.innerHTML = `
      <table>
        <thead>
          <tr><th>ID</th><th>Usuario</th><th>Email</th><th>Descargas</th><th>Último Acceso</th><th>Estado</th><th>Rol</th><th>Acciones</th></tr>
        </thead>
        <tbody>
          ${users.map(u => `
            <tr>
              <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">#${u.id}</code></td>
              <td><strong>${this.escapeHtml(u.username)}</strong></td>
              <td style="color:var(--text-secondary)">${this.escapeHtml(u.email)}</td>
              <td style="text-align:center"><span class="badge">${u.download_count}</span></td>
              <td style="font-size:11.5px;color:var(--text-secondary)">${u.last_login ? new Date(u.last_login).toLocaleString() : 'Nunca'}</td>
              <td><span class="badge ${u.is_active ? 'badge-active' : 'badge-inactive'}">${u.is_active ? 'Activo' : 'Inactivo'}</span></td>
              <td>${u.is_admin ? '<span class="badge badge-admin">Admin</span>' : '<span style="color:var(--text-muted)">Usuario</span>'}</td>
              <td>
                <div class="table-controls">
                  <button class="btn-table ${u.is_active ? 'btn-table-deactivate' : 'btn-table-activate'}" onclick="app.toggleUserActive(${u.id},${!u.is_active})">${u.is_active ? 'Desactivar' : 'Activar'}</button>
                  <button class="btn-table btn-table-admin" onclick="app.toggleUserAdmin(${u.id},${!u.is_admin})">${u.is_admin ? 'Quitar Admin' : 'Hacer Admin'}</button>
                  <button class="btn-table" onclick="app.resetUserPassword(${u.id}, '${this.escapeHtml(u.username)}')">🔑 Clave</button>
                  ${u.id !== authManager.getCurrentUser()?.id ? `<button class="btn-table btn-table-delete" onclick="app.deleteUser(${u.id})">🗑️</button>` : ''}
                </div>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
      <div class="table-controls">
        <button type="button" class="btn-table" ${!this.adminUserOffset ? 'disabled' : ''}
          onclick="app.loadAdminUsers(Math.max(0, app.adminUserOffset - 100))">Anterior</button>
        <span>Página ${Math.floor((this.adminUserOffset || 0) / 100) + 1}</span>
        <button type="button" class="btn-table" ${users.length < 100 ? 'disabled' : ''}
          onclick="app.loadAdminUsers(app.adminUserOffset + 100)">Siguiente</button>
      </div>
    `;
  }

  async createAdminUser(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = form.elements;
    const body = {
      username: fields.username.value.trim(),
      email: fields.email.value.trim(),
      password: fields.password.value,
      is_admin: fields.is_admin.checked
    };
    try {
      await this.adminRequest('users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      this.showToast(`Usuario "${body.username}" creado exitosamente`, 'success');
      form.reset();
      await Promise.all([this.loadAdminUsers(), this.loadAdminAudit(), this.refreshAdminLiveTick()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async resetUserPassword(userId, username) {
    const newPassword = prompt(`Ingresa la nueva contraseña para "${username}" (mínimo 6 caracteres):`);
    if (!newPassword) return;
    if (newPassword.length < 6) {
      this.showToast('La contraseña debe tener al menos 6 caracteres', 'error');
      return;
    }
    try {
      await this.adminRequest(`users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: newPassword })
      });
      this.showToast(`Contraseña de ${username} actualizada`, 'success');
      await this.loadAdminAudit();
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async loadAdminDownloads() {
    const el = document.getElementById('adminDownloadsTable');
    if (!el) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/downloads?limit=50`);
      const dls = await res.json();
      el.innerHTML = `
        <div class="admin-page-header" style="margin-bottom:10px">
          <div class="admin-section-title" style="margin:0">⬇️ Últimas Descargas Completadas en el Servidor</div>
          <button class="btn-refresh" type="button" onclick="app.exportAdminCSV('downloads')">📥 Exportar Descargas (.CSV)</button>
        </div>
        <div class="admin-table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Usuario</th><th>Título</th><th>Tipo</th><th>Tamaño</th><th>Fecha</th></tr></thead>
            <tbody>
              ${dls.slice(0, 25).map(d => `
                <tr>
                  <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">#${d.id}</code></td>
                  <td><strong>${this.escapeHtml(d.username || 'Invitado')}</strong></td>
                  <td style="max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${this.escapeHtml(d.title)}</td>
                  <td><span class="badge">${d.type === 'audio' ? '🎵 MP3' : '🎬 MP4'}</span></td>
                  <td style="font-family:var(--font-mono);font-size:11.5px">${d.file_size ? (d.file_size / (1024 * 1024)).toFixed(1) + ' MB' : '—'}</td>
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
        <div class="admin-page-header" style="margin-bottom:10px">
          <div>
            <div class="admin-section-title" style="margin:0">🔐 Sesiones Nativas Activas de Django (<code>django_session</code>)</div>
            <p class="stat-sublabel" style="margin:2px 0 0">Sesiones gestionadas en servidor (PostgreSQL + Redis). Revocar una sesión desconecta inmediatamente el dispositivo.</p>
          </div>
          <button class="btn-table btn-table-delete" type="button" onclick="app.revokeAllAdminSessions()">🚫 Cerrar todas las demás sesiones</button>
        </div>
        <div class="admin-table-wrap">
          <table>
            <thead><tr><th>Clave Sesión</th><th>Usuario</th><th>IP / Origen</th><th>Navegador / Dispositivo</th><th>Iniciada</th><th>Expira</th><th>Acción</th></tr></thead>
            <tbody>
              ${sessions.map(s => `
                <tr>
                  <td><code style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">${this.escapeHtml(s.short_key || s.id)}</code></td>
                  <td>
                    <strong>${this.escapeHtml(s.username)}</strong>
                    ${s.is_current ? '<span class="badge badge-active" style="margin-left:5px">Tu sesión actual</span>' : ''}
                  </td>
                  <td style="font-family:var(--font-mono);font-size:11px">${this.escapeHtml(s.ip_address)}</td>
                  <td style="font-size:11.5px;color:var(--text-secondary);max-width:210px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${this.escapeHtml(s.user_agent || '')}">${this.escapeHtml(s.user_agent || 'Navegador Web')}</td>
                  <td style="font-family:var(--font-mono);font-size:11px;color:var(--text-secondary)">${new Date(s.created_at).toLocaleString()}</td>
                  <td style="font-family:var(--font-mono);font-size:11px;color:var(--text-secondary)">${s.expires_at ? new Date(s.expires_at).toLocaleDateString() : '—'}</td>
                  <td><button class="btn-table btn-table-revoke" onclick="app.revokeSession('${this.escapeHtml(s.session_key || s.id)}')">Revocar</button></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    } catch { }
  }

  async revokeAllAdminSessions() {
    if (!confirm('¿Cerrar todas las sesiones activas de otros dispositivos/usuarios (excepto tu sesión actual)?')) return;
    try {
      const data = await this.adminRequest('sessions/revoke-all', { method: 'POST' });
      this.showToast(data.message || 'Sesiones revocadas', 'success');
      await Promise.all([this.loadAdminSessions(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async loadAdminCookies() {
    const badge = document.getElementById('adminCookieBadge');
    const info = document.getElementById('adminCookieInfo');
    if (!badge || !info) return;
    try {
      const data = await this.adminRequest('cookies');
      if (data.active) {
        badge.className = 'badge badge-active';
        badge.textContent = `✔ Activas (${data.entries} cookies · ${data.size_kb} KB)`;
        info.textContent = `Archivo cookies.txt cargado en el volumen compartido. Última actualización: ${new Date(data.updated_at).toLocaleString()}.`;
      } else {
        badge.className = 'badge badge-warn';
        badge.textContent = 'Sin configurar';
        info.textContent = 'No hay archivo cookies.txt cargado actualmente. Las descargas usan extracción estándar.';
      }
    } catch {}
  }

  handleCookieFileUpload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const textarea = document.getElementById('adminCookieTextarea');
      if (textarea) textarea.value = String(reader.result || '');
      this.showToast(`Archivo "${file.name}" cargado en el editor. Pulsa Guardar Cookies para aplicar.`, 'info');
    };
    reader.readAsText(file);
  }

  async saveAdminCookies() {
    const textarea = document.getElementById('adminCookieTextarea');
    const content = textarea ? textarea.value.trim() : '';
    if (!content) {
      this.showToast('Pega el contenido de cookies.txt o carga un archivo .txt primero', 'error');
      return;
    }
    try {
      const data = await this.adminRequest('cookies', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content })
      });
      this.showToast(data.message || 'Cookies guardadas', 'success');
      textarea.value = '';
      await Promise.all([this.loadAdminCookies(), this.loadAdminSystemInfo(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async deleteAdminCookies() {
    if (!confirm('¿Eliminar el archivo cookies.txt del servidor?')) return;
    try {
      const data = await this.adminRequest('cookies', { method: 'DELETE' });
      this.showToast(data.message || 'Cookies eliminadas', 'success');
      await Promise.all([this.loadAdminCookies(), this.loadAdminSystemInfo(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    }
  }

  async loadAdminSystemInfo() {
    const grid = document.getElementById('adminSystemVersionsGrid');
    if (!grid) return;
    try {
      const info = await this.adminRequest('system-info');
      grid.innerHTML = `
        <div class="admin-stat-card">
          <div class="stat-value" style="font-size:18px">${this.escapeHtml(info.ytdlp_version)}</div>
          <div class="stat-label">📦 Motor yt-dlp</div>
          <div class="stat-sublabel">Extractor multimedia activo</div>
        </div>
        <div class="admin-stat-card">
          <div class="stat-value" style="font-size:18px">Django ${this.escapeHtml(info.django_version)}</div>
          <div class="stat-label">🐍 Python ${this.escapeHtml(info.python_version)}</div>
          <div class="stat-sublabel">Sesiones: <code>${this.escapeHtml(info.session_engine)}</code></div>
        </div>
        <div class="admin-stat-card">
          <div class="stat-value" style="font-size:16px">${this.escapeHtml(info.ffmpeg_version.slice(0, 22))}</div>
          <div class="stat-label">🎬 Motor FFmpeg</div>
          <div class="stat-sublabel">Conversión y remuxing</div>
        </div>
        <div class="admin-stat-card">
          <div class="stat-value" style="font-size:16px">${this.escapeHtml(info.os_platform)}</div>
          <div class="stat-label">🖥️ Entorno del Servidor</div>
          <div class="stat-sublabel">Cookies: ${info.cookies_active ? '✔ Activas' : 'No cargadas'}</div>
        </div>
      `;
    } catch {}
  }

  async updateAdminYtdlp() {
    const btn = document.getElementById('btnUpdateYtdlp');
    if (!confirm('¿Actualizar yt-dlp a la última versión disponible desde PyPI?')) return;
    if (btn) { btn.disabled = true; btn.textContent = '⏳ Actualizando yt-dlp...'; }
    try {
      const data = await this.adminRequest('system-info', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'update_ytdlp' })
      });
      this.showToast(data.message || 'yt-dlp actualizado', 'success');
      await Promise.all([this.loadAdminSystemInfo(), this.loadAdminAudit()]);
    } catch (error) {
      this.showToast(error.message, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '🔄 Actualizar motor yt-dlp ahora'; }
    }
  }

  async exportAdminCSV(dataset) {
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/export/${dataset}`);
      if (!res.ok) throw new Error('No se pudo exportar el archivo CSV');
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `dynatube_${dataset}_${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      this.showToast(`Reporte ${dataset}.csv descargado`, 'success');
      await this.loadAdminAudit();
    } catch (err) {
      this.showToast(err.message, 'error');
    }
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
    if (!confirm('¿Revocar esta sesión del servidor?')) return;
    try {
      const res = await authManager.fetchWithAuth(`${authManager.API_BASE}/api/admin/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error();
      this.showToast('Sesión revocada', 'success');
      this.loadAdminSessions();
    } catch { this.showToast('Error revocando sesión', 'error'); }
  }

  async adminForceCleanup() {
    if (!confirm('¿Eliminar los archivos físicos de las tareas ya finalizadas?')) return;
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
