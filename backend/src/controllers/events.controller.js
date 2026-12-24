import * as eventProcessor from '../services/eventProcessor.service.js';
import { enqueueIngestionEvent } from '../services/ingestionQueue.service.js';
import pool from '../utils/db.js';

export const ingestEvent = async (req, res) => {
    // Note: `severity` is intentionally NOT destructured from req.body.
    // Severity categorization (High / Medium / Low) is determined exclusively
    // by the ML model. External clients should not and cannot override it.
    const { sector, type, metadata } = req.body || {};

    if (!sector || typeof sector !== 'string' || !type || typeof type !== 'string') {
        return res.status(400).json({
            success: false,
            message: 'Missing or invalid required event fields: sector, type'
        });
    }

    const peerIp = req.ip || req.socket?.remoteAddress || '127.0.0.1';
    const safeMetadata = metadata && typeof metadata === 'object' && !Array.isArray(metadata) ? metadata : {};
    const idempotencyKey = req.headers['idempotency-key'] ? String(req.headers['idempotency-key']).slice(0, 128) : null;

    // Keep authenticated peer IP separate from any sensor-reported IP so metadata cannot spoof peer identity
    const enhancedMetadata = {
        ...safeMetadata,
        reported_ip: safeMetadata.ip || null,
        peer_ip: peerIp,
        ip: peerIp
    };

    const eventPayload = { sector, type, metadata: enhancedMetadata, idempotencyKey };

    // Async Redis Streams path when enabled
    if (process.env.ASYNC_INGEST === 'true') {
        const qRes = await enqueueIngestionEvent(eventPayload, idempotencyKey);
        if (qRes.duplicate) {
            return res.status(200).json({ success: true, duplicate: true, message: 'Duplicate event ignored (idempotent)' });
        }
        if (qRes.saturated) {
            res.setHeader('Retry-After', '5');
            return res.status(503).json({ success: false, message: 'Ingestion queue saturated; retry later', backlog: qRes.backlog });
        }
        if (qRes.queued) {
            return res.status(202).json({
                success: true,
                queued: true,
                message: 'Event accepted for asynchronous processing',
                eventId: qRes.eventId,
                streamId: qRes.streamId
            });
        }
    }

    const result = await eventProcessor.processEvent(eventPayload);

    if (result.success) {
        res.status(201).json({
            success: true,
            message: 'Event ingested and processed',
            eventId: result.eventId
        });
    } else {
        res.status(500).json({
            success: false,
            message: 'Failed to process event',
            error: result.error
        });
    }
};

export const getEventStats = async (req, res) => {
    try {
        const queryText = `
            SELECT COUNT(*) FROM events 
            WHERE created_at > $1
        `;
        const values = [new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString()];

        const { rows } = await pool.query(queryText, values);
        const count = parseInt(rows[0].count, 10);

        res.json({ success: true, count });
    } catch (error) {
        res.status(500).json({ success: false, message: error.message });
    }
};

