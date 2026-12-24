import redisClient from '../utils/redisClient.js';

/**
 * Gateway blocklist middleware checking Redis set `security:blocked_ips`.
 * Defaults to shadow mode (BLOCKLIST_ENFORCE=false) per Phase 04 safety contract.
 */
export const blocklistMiddleware = async (req, res, next) => {
    if (!redisClient?.isOpen) {
        return next();
    }

    const peerIp = req.ip || req.socket?.remoteAddress || '';
    if (!peerIp) return next();

    try {
        const isBlocked = await redisClient.sIsMember('security:blocked_ips', peerIp);
        if (isBlocked) {
            const enforce = process.env.BLOCKLIST_ENFORCE === 'true';
            req.blocklistShadowHit = true;
            if (enforce) {
                return res.status(403).json({
                    success: false,
                    message: 'Request blocked by gateway security policy'
                });
            }
            console.warn(`[Blocklist SHADOW] Matched blocked peer IP: ${peerIp}`);
        }
    } catch {
        // Fail open on Redis transient errors
    }
    return next();
};
