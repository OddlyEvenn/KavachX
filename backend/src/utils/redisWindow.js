import redisClient from './redisClient.js';

/**
 * Atomic Redis Lua sliding-window counter scoped per sector and source IP.
 * Executes ZADD + ZREMRANGEBYSCORE + ZCARD + EXPIRE in a single atomic script.
 */
const SLIDING_WINDOW_LUA = `
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local ttl_sec = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZADD', key, now, member)
redis.call('ZREMRANGEBYSCORE', key, 0, now - window_ms)
local count = redis.call('ZCARD', key)
redis.call('EXPIRE', key, ttl_sec)
return count
`;

export async function recordSlidingWindowEvent(sector, ip, memberId, nowMs = Date.now(), windowMs = 60_000) {
    const safeSector = String(sector || 'UNKNOWN').toUpperCase();
    const safeIp = String(ip || '127.0.0.1');
    const key = `window:events:${safeSector}:${safeIp}`;
    const ttlSec = Math.max(60, Math.ceil((windowMs * 2) / 1000));

    if (!redisClient?.isOpen) {
        return { count: 1, mode: 'offline_fallback' };
    }

    try {
        const count = await redisClient.eval(SLIDING_WINDOW_LUA, {
            keys: [key],
            arguments: [String(nowMs), String(windowMs), String(ttlSec), String(memberId)]
        });
        return { count: Number(count) || 1, mode: 'redis_lua' };
    } catch (err) {
        console.warn('[RedisWindow] Lua eval fallback:', err.message);
        return { count: 1, mode: 'error_fallback' };
    }
}
