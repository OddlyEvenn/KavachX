const STATE_CHANGING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

/**
 * Custom-header CSRF protection for cookie-authenticated state-changing requests.
 * Requires `X-Requested-With: XMLHttpRequest` whenever a session cookie is used.
 */
export const csrfProtection = (req, res, next) => {
    if (!STATE_CHANGING_METHODS.has(req.method)) {
        return next();
    }

    // API-key-authenticated ingestion does not rely on browser cookies
    if (req.path === '/api/events/ingest' && req.headers['x-api-key']) {
        return next();
    }

    // Enforce custom header when cookie auth is present
    if (req.cookies?.token) {
        const requestedWith = req.headers['x-requested-with'];
        if (requestedWith !== 'XMLHttpRequest') {
            return res.status(403).json({
                success: false,
                message: 'CSRF validation failed: missing X-Requested-With header'
            });
        }
    }

    return next();
};
