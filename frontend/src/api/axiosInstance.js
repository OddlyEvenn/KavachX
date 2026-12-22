import axios from 'axios';

const api = axios.create({
    baseURL: import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:5000/api' : '/api'),
    withCredentials: true,
    headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
    },
});

let onUnauthorized = null;

export const setUnauthorizedHandler = (handler) => {
    onUnauthorized = handler;
};

const IGNORED_401_PATHS = ['/auth/login', '/auth/register', '/auth/me'];

api.interceptors.response.use(
    (response) => response,
    (error) => {
        const status = error.response?.status;
        const url = error.config?.url || '';
        const isIgnored = IGNORED_401_PATHS.some((path) => url.includes(path));

        if (status === 401 && !isIgnored && typeof onUnauthorized === 'function') {
            onUnauthorized();
        }
        return Promise.reject(error);
    }
);

export default api;
