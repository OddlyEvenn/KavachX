import crypto from 'crypto';
import pool from '../utils/db.js';

export function hashApiKey(rawKey) {
    return crypto.createHash('sha256').update(String(rawKey)).digest('hex');
}

/**
 * Validates X-API-Key header against SHA-256 hashed active keys in api_keys.
 * Enforces optional sector scoping when key.sector is configured.
 */
export const requireApiKey = async (req, res, next) => {
    const rawKey = req.headers['x-api-key'];
    if (!rawKey || typeof rawKey !== 'string' || rawKey.trim().length < 16) {
        return res.status(401).json({
            success: false,
            message: 'Missing or invalid API key'
        });
    }

    try {
        const keyHash = hashApiKey(rawKey.trim());
        const { rows } = await pool.query(
            `SELECT id, label, sector, is_active
             FROM api_keys
             WHERE key_hash = $1 AND is_active = true
             LIMIT 1`,
            [keyHash]
        );

        const apiKeyRecord = rows[0];
        if (!apiKeyRecord) {
            return res.status(401).json({
                success: false,
                message: 'Unauthorized API key'
            });
        }

        // Enforce sector scope if key is bound to a specific sector
        if (apiKeyRecord.sector && req.body?.sector) {
            if (String(req.body.sector).toUpperCase() !== apiKeyRecord.sector.toUpperCase()) {
                return res.status(403).json({
                    success: false,
                    message: 'API key is not authorized for the requested sector'
                });
            }
        }

        req.apiKey = apiKeyRecord;
        next();
    } catch (error) {
        console.error('[API Key Middleware] Validation error:', error.message);
        return res.status(500).json({
            success: false,
            message: 'API key validation failed'
        });
    }
};
