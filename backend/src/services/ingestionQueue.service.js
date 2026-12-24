import crypto from 'crypto';
import redisClient from '../utils/redisClient.js';

export const EVENTS_STREAM = process.env.EVENTS_STREAM_KEY || 'stream:events';
export const EVENTS_DLQ_STREAM = process.env.EVENTS_DLQ_KEY || 'stream:events:dlq';
export const MAX_STREAM_BACKLOG = parseInt(process.env.MAX_STREAM_BACKLOG || '50000', 10);

/**
 * Enqueues an authenticated event into Redis Streams with bounded backpressure
 * and optional Idempotency-Key deduplication.
 */
export async function enqueueIngestionEvent(eventPayload, idempotencyKey = null) {
    if (!redisClient?.isOpen) {
        return { queued: false, reason: 'redis_unavailable' };
    }

    if (idempotencyKey) {
        const idemKey = `idem:ingest:${idempotencyKey}`;
        const setRes = await redisClient.set(idemKey, '1', { NX: true, EX: 3600 });
        if (setRes === null) {
            return { queued: false, duplicate: true };
        }
    }

    const backlog = await redisClient.xLen(EVENTS_STREAM);
    if (backlog >= MAX_STREAM_BACKLOG) {
        return { queued: false, saturated: true, backlog };
    }

    const eventId = crypto.randomUUID();
    const streamId = await redisClient.xAdd(
        EVENTS_STREAM,
        '*',
        {
            eventId,
            payload: JSON.stringify(eventPayload),
            idempotencyKey: idempotencyKey || '',
            enqueuedAt: String(Date.now())
        },
        { TRIM: { strategy: 'MAXLEN', strategyModifier: '~', threshold: MAX_STREAM_BACKLOG } }
    );

    return { queued: true, eventId, streamId };
}
