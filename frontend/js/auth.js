// ==========================================
// AUTHENTICATION MANAGER (Native Django Sessions + JWT Hybrid)
// ==========================================

class AuthManager {
    constructor() {
        this.accessToken = localStorage.getItem('access_token');
        this.refreshToken = localStorage.getItem('refresh_token');
        try {
            const userStr = localStorage.getItem('user');
            this.currentUser = (userStr && userStr !== 'undefined') ? JSON.parse(userStr) : null;
        } catch (e) {
            this.currentUser = null;
            localStorage.removeItem('user');
        }
        this.API_BASE = window.location.origin;
    }

    isAuthenticated() {
        return !!this.currentUser;
    }

    getAccessToken() {
        return this.accessToken;
    }

    async csrfHeaders() {
        const read = () => document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.split('=').slice(1).join('=');
        let token = read();
        if (!token) {
            const response = await fetch(`${this.API_BASE}/api/config`, { credentials: 'same-origin' });
            const config = await response.json();
            token = read() || config.csrf_token;
        }
        return { 'X-CSRFToken': decodeURIComponent(token || '') };
    }

    getCurrentUser() {
        return this.currentUser;
    }

    /**
     * Sincroniza la sesión nativa de Django (cookie HttpOnly sessionid)
     * con el estado del frontend al iniciar la aplicación.
     */
    async syncSessionWithDjango() {
        try {
            const headers = {};
            if (this.accessToken) {
                headers['Authorization'] = `Bearer ${this.accessToken}`;
            }
            const response = await fetch(`${this.API_BASE}/api/auth/me`, {
                method: 'GET',
                credentials: 'same-origin',
                headers
            });
            if (response.ok) {
                const data = await response.json();
                this.currentUser = data.user;
                localStorage.setItem('user', JSON.stringify(data.user));
                return data.user;
            } else if ([401, 403].includes(response.status)) {
                this.clearLocalState();
            }
        } catch (e) {
            // Conservar estado en caso de fallo temporal de red
        }
        return this.currentUser;
    }

    clearLocalState() {
        this.accessToken = null;
        this.refreshToken = null;
        this.currentUser = null;
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');
        localStorage.removeItem('user');
    }

    /**
     * Login de usuario (Sesión nativa de Django + Token)
     */
    async login(username, password, rememberMe = true) {
        try {
            const response = await fetch(`${this.API_BASE}/api/auth/login`, {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json', ...await this.csrfHeaders() },
                body: JSON.stringify({ username, password, remember_me: rememberMe })
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || 'Error en inicio de sesión');
            }

            this.accessToken = data.access_token;
            this.refreshToken = data.refresh_token;
            this.currentUser = data.user;

            if (data.access_token) localStorage.setItem('access_token', data.access_token);
            if (data.refresh_token) localStorage.setItem('refresh_token', data.refresh_token);
            localStorage.setItem('user', JSON.stringify(data.user));

            return { success: true, user: data.user };
        } catch (error) {
            console.error('Error en login:', error);
            throw error;
        }
    }

    /**
     * Registro de nuevo usuario (Inicia sesión nativa de Django automáticamente)
     */
    async register(username, email, password, fullName) {
        try {
            const response = await fetch(`${this.API_BASE}/api/auth/register`, {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json', ...await this.csrfHeaders() },
                body: JSON.stringify({
                    username,
                    email,
                    password,
                    full_name: fullName
                })
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || 'Error en registro');
            }

            if (data.access_token) {
                this.accessToken = data.access_token;
                this.refreshToken = data.refresh_token;
                this.currentUser = data.user;
                localStorage.setItem('access_token', data.access_token);
                localStorage.setItem('refresh_token', data.refresh_token);
                localStorage.setItem('user', JSON.stringify(data.user));
            }

            return { success: true, user: data.user };
        } catch (error) {
            console.error('Error en registro:', error);
            throw error;
        }
    }

    /**
     * Cerrar sesión nativa de Django (flush de django_session) + limpiar cliente
     */
    async logout() {
        const headers = await this.csrfHeaders();
        if (this.accessToken) headers['Authorization'] = `Bearer ${this.accessToken}`;
        try {
            await fetch(`${this.API_BASE}/api/auth/logout`, {
                method: 'POST',
                credentials: 'same-origin',
                headers
            });
        } catch (e) {}
        this.clearLocalState();
    }

    async refreshAccessToken() {
        if (!this.refreshRequest) {
            this.refreshRequest = this.requestAccessToken().finally(() => { this.refreshRequest = null; });
        }
        return this.refreshRequest;
    }

    async requestAccessToken() {
        const refreshToken = this.refreshToken;
        try {
            const headers = { 'Content-Type': 'application/json', ...await this.csrfHeaders() };
            const response = await fetch(`${this.API_BASE}/api/auth/refresh`, {
                method: 'POST',
                credentials: 'same-origin',
                headers,
                body: JSON.stringify({ refresh_token: refreshToken })
            });

            const data = await response.json();

            if (!response.ok) {
                if ([401, 403, 422].includes(response.status)) await this.logout();
                const error = new Error(data.error || data.msg || 'No se pudo renovar la sesión');
                error.status = response.status;
                throw error;
            }

            this.accessToken = data.access_token;
            localStorage.setItem('access_token', data.access_token);
            if (data.user) {
                this.currentUser = data.user;
                localStorage.setItem('user', JSON.stringify(data.user));
            }
            return data.access_token;
        } catch (error) {
            console.error('Error renovando token:', error);
            throw error;
        }
    }

    async fetchCurrentUser() {
        return this.syncSessionWithDjango();
    }

    async changePassword(currentPassword, newPassword) {
        const response = await this.fetchWithAuth(`${this.API_BASE}/api/auth/change-password`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                current_password: currentPassword,
                new_password: newPassword
            })
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Error cambiando contraseña');
        }
        return { success: true };
    }

    /**
     * Fetch autenticado (combina Cookie de Sesión Nativa de Django + JWT Bearer)
     */
    async fetchWithAuth(url, options = {}) {
        options.credentials = 'same-origin';
        if (!options.headers) {
            options.headers = {};
        }
        if (!['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase())) {
            Object.assign(options.headers, await this.csrfHeaders());
        }

        if (this.accessToken) {
            options.headers['Authorization'] = `Bearer ${this.accessToken}`;
        }

        let response = await fetch(url, options);

        const isWrite = !['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase());
        if ((response.status === 401 || (response.status === 403 && !isWrite && this.accessToken)) && (this.refreshToken || this.currentUser)) {
            try {
                await this.refreshAccessToken();
                if (this.accessToken) {
                    options.headers['Authorization'] = `Bearer ${this.accessToken}`;
                } else {
                    delete options.headers['Authorization'];
                }
                response = await fetch(url, options);
            } catch (error) {
                this.clearLocalState();
                delete options.headers['Authorization'];
                if (!isWrite) {
                    return fetch(url, options);
                }
                throw error;
            }
        }

        return response;
    }
}

const authManager = new AuthManager();
