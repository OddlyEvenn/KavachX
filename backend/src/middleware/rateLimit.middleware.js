import redisClient from '../utils/redisClient.js';

const memoryBuckets = new Map();

/**
 * Rate-limiting middleware backed by Redis INCR+EXPIRE when connected,
 * with an in-memory fallback for isolated/offline test environments.
 */
export function createRateLimiter({ windowMs = 60_000, max = 30, keyPrefix = 'rl' } = {}) {
    const windowSec = Math.max(1, Math.ceil(windowMs / 1000));

    return async (req, res, next) => {
        const identifier = req.ip || req.socket?.remoteAddress || 'unknown';
        const bucketKey = `${keyPrefix}:${identifier}`;
        const now = Date.now();

        try {
            if (redisClient?.isOpen) {
                const count = await redisClient.incr(bucketKey);
                if (count === 1) {
                    await redisClient.expire(bucketKey, windowSec);
                }
                if (count > max) {
                    return res.status(429).json({
                        success: false,
                        message: 'Too many requests. Please try again later.'
                    });
                }
                return next();
            }
        } catch {
            // Fall through to in-memory limiter if Redis errors
        }

        const entry = memoryBuckets.get(bucketKey);
        if (!entry || now > entry.resetAt) {
            memoryBuckets.set(bucketKey, { count: 1, resetAt: now + windowMs });
            return next();
        }

        entry.count += 1;
        if (entry.count > max) {
            return res.status(429).json({
                success: false,
                message: 'Too many requests. Please try again later.'
            });
        }
        return next();
    };
}

export function resetRateLimiterMemory() {
    memoryBuckets.clear();
}
