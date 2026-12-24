import redisClient from '../utils/redisClient.js';
import { processEvent } from '../services/eventProcessor.service.js';
import { EVENTS_DLQ_STREAM, EVENTS_STREAM } from '../services/ingestionQueue.service.js';

const CONSUMER_GROUP = process.env.EVENTS_CONSUMER_GROUP || 'kavachx_workers';
const CONSUMER_NAME = process.env.HOSTNAME || `worker-${process.pid}`;
const MAX_DELIVERIES = parseInt(process.env.MAX_STREAM_DELIVERIES || '3', 10);

export async function ensureConsumerGroup() {
    if (!redisClient?.isOpen) return;
    try {
        await redisClient.xGroupCreate(EVENTS_STREAM, CONSUMER_GROUP, '0', { MKSTREAM: true });
    } catch (err) {
        if (!String(err.message).includes('BUSYGROUP')) {
            throw err;
        }
    }
}

export async function processStreamEntry(entry) {
    const { id, message } = entry;
    const payload = JSON.parse(message.payload);
    const result = await processEvent(payload);
    if (!result.success) {
        throw new Error(result.error || 'Event processing failed');
    }
    await redisClient.xAck(EVENTS_STREAM, CONSUMER_GROUP, id);
    return result;
}

export async function moveToDeadLetter(entry, reason) {
    await redisClient.xAdd(EVENTS_DLQ_STREAM, '*', {
        originalId: entry.id,
        payload: entry.message?.payload || '',
        reason: String(reason).slice(0, 500),
        failedAt: String(Date.now()),
    });
    await redisClient.xAck(EVENTS_STREAM, CONSUMER_GROUP, entry.id);
}

export async function pollOnce(count = 16, blockMs = 1000) {
    if (!redisClient?.isOpen) return 0;
    const streams = await redisClient.xReadGroup(
        CONSUMER_GROUP,
        CONSUMER_NAME,
        [{ key: EVENTS_STREAM, id: '>' }],
        { COUNT: count, BLOCK: blockMs }
    );
    if (!streams || streams.length === 0) return 0;

    let processed = 0;
    for (const stream of streams) {
        for (const entry of stream.messages) {
            try {
                await processStreamEntry(entry);
                processed += 1;
            } catch (err) {
                console.error(`[IngestionWorker] Failed ${entry.id}:`, err.message);
                // Reclaim/DLQ check on pending count
                try {
                    const pending = await redisClient.xPendingRange(EVENTS_STREAM, CONSUMER_GROUP, entry.id, entry.id, 1);
                    const deliveries = pending?.[0]?.deliveriesCounter || 1;
                    if (deliveries >= MAX_DELIVERIES) {
                        await moveToDeadLetter(entry, err.message);
                    }
                } catch {
                    // Ignore pending inspection error
                }
            }
        }
    }
    return processed;
}

export function startIngestionWorker() {
    let stopped = false;
    (async () => {
        try {
            await ensureConsumerGroup();
            console.log(`[IngestionWorker] Listening on stream '${EVENTS_STREAM}' (group '${CONSUMER_GROUP}')`);
            while (!stopped) {
                try {
                    await pollOnce(16, 1000);
                } catch (err) {
                    console.error('[IngestionWorker] Poll error:', err.message);
                    await new Promise((r) => setTimeout(r, 1000));
                }
            }
        } catch (err) {
            console.error('[IngestionWorker] Startup error:', err.message);
        }
    })();
    return () => {
        stopped = true;
    };
}
