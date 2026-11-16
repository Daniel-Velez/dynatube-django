// ==========================================
// API CLIENT - Comunicación con el Backend
// ==========================================

const API_BASE_URL = window.location.origin;

class DynatubeAPI {
    async dismissCompletedTasks() {
        return this.handleResponse(await this.fetchWithAuth(`${this.baseURL}/api/tasks/completed`, {
            method: 'PATCH'
        }));
    }

    constructor(baseURL = API_BASE_URL) {
        this.baseURL = baseURL;
    }

    /**
     * Fetch con autenticación
     */
    async fetchWithAuth(url, options = {}) {
        return authManager.fetchWithAuth(url, options);
    }

    /**
     * Manejo genérico de errores
     */
    async handleResponse(response) {
        if (!response.ok) {
            const error = await response.json().catch(() => ({ error: 'Error desconocido' }));
            const failure = new Error(error.error || error.msg || `HTTP ${response.status}`);
            failure.status = response.status;
            throw failure;
        }
        return response.json();
    }

    /**
     * Buscar videos en YouTube
     */
    async searchVideos(query, startIndex = 0, signal) {
        try {
            const response = await fetch(`${this.baseURL}/api/search`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ query, start_index: startIndex }),
                signal
            });

            return await this.handleResponse(response);
        } catch (error) {
            if (error.name !== 'AbortError') console.error('Error en búsqueda:', error);
            throw error;
        }
    }

    /**
     * Obtener calidades disponibles para un video
     */
    async getQualities(videoUrl) {
        try {
            const encodedUrl = encodeURIComponent(videoUrl);
            const response = await fetch(`${this.baseURL}/api/qualities?url=${encodedUrl}`);

            return await this.handleResponse(response);
        } catch (error) {
            console.error('Error obteniendo calidades:', error);
            throw error;
        }
    }

    /**
     * Iniciar descarga de video/audio
     */
    async startDownload(url, tipo = 'video', formatId = null, titulo = 'video') {
        try {
            if (!this.tasksInitialized) await this.getTasks();
            const response = await this.fetchWithAuth(`${this.baseURL}/api/download`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    url,
                    tipo,
                    format_id: formatId,
                    titulo
                })
            });

            return await this.handleResponse(response);
        } catch (error) {
            console.error('Error iniciando descarga:', error);
            throw error;
        }
    }

    /**
     * Obtener estado de una tarea
     */
    async getTaskStatus(taskId) {
        return this.handleResponse(await this.fetchWithAuth(`${this.baseURL}/api/task/${taskId}`));
    }

    getTasks() {
        if (!this.tasksRequest) {
            this.tasksRequest = this.fetchWithAuth(`${this.baseURL}/api/tasks`)
                .then(response => this.handleResponse(response))
                .then(tasks => {
                    this.tasksInitialized = true;
                    return tasks;
                })
                .finally(() => { this.tasksRequest = null; });
        }
        return this.tasksRequest;
    }

    downloadFile(fileUrl) {
        const link = document.createElement('a');
        link.href = fileUrl;
        link.download = '';
        link.click();
    }

    async controlTask(taskId, action) {
        return this.handleResponse(await this.fetchWithAuth(`${this.baseURL}/api/task/${taskId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action })
        }));
    }

    async repeatHistory(historyId) {
        return this.handleResponse(await this.fetchWithAuth(`${this.baseURL}/api/history/${historyId}/retry`, {
            method: 'POST'
        }));
    }

    /**
     * Convertir video a MP3
     */
    async convertToMP3(file, onProgress = null) {
        try {
            const formData = new FormData();
            formData.append('file', file);

            const xhr = new XMLHttpRequest();

            return new Promise((resolve, reject) => {
                xhr.upload.addEventListener('progress', (e) => {
                    if (e.lengthComputable && onProgress) {
                        const progress = (e.loaded / e.total) * 100;
                        onProgress(progress);
                    }
                });

                xhr.addEventListener('load', () => {
                    if (xhr.status === 200) {
                        const blob = xhr.response;
                        const url = window.URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = file.name.replace(/\.[^/.]+$/, '') + '.mp3';
                        document.body.appendChild(a);
                        a.click();
                        document.body.removeChild(a);
                        window.URL.revokeObjectURL(url);
                        resolve({ success: true });
                    } else {
                        xhr.response?.text().then(text => {
                            try { reject(new Error(JSON.parse(text).error || `Error ${xhr.status}`)); }
                            catch { reject(new Error(`Error ${xhr.status}`)); }
                        }) ?? reject(new Error(`Error ${xhr.status}`));
                    }
                });

                xhr.addEventListener('error', () => {
                    reject(new Error('Error de red'));
                });

                xhr.responseType = 'blob';
                xhr.open('POST', `${this.baseURL}/api/convert`);
                xhr.send(formData);
            });
        } catch (error) {
            console.error('Error en conversión:', error);
            throw error;
        }
    }

    /**
     * Obtener historial de descargas
     */
    async getHistory(filters = {}) {
        const query = new URLSearchParams(filters);
        return this.handleResponse(await this.fetchWithAuth(`${this.baseURL}/api/history?${query}`));
    }

    /**
     * Limpiar historial
     */
    async clearHistory() {
        try {
            const response = await this.fetchWithAuth(`${this.baseURL}/api/history`, {
                method: 'DELETE'
            });

            return await this.handleResponse(response);
        } catch (error) {
            console.error('Error limpiando historial:', error);
            throw error;
        }
    }
}

// Exportar instancia global
const api = new DynatubeAPI();
