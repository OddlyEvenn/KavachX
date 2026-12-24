import pool from '../utils/db.js';
import { sendAlertEmail } from '../utils/mailer.js';

// Auto-resolve function that can be called after a delay
const autoResolveAlert = async (alertId, severity) => {
    try {
        const queryText = `
            UPDATE alerts
            SET 
                status = 'RESOLVED',
                resolution_type = 'AUTOMATED',
                resolved_at = $1,
                resolution_notes = $2
            WHERE id = $3 AND status = 'ACTIVE'
            RETURNING *
        `;
        const values = [
            new Date().toISOString(),
            `Auto-resolved by system: ${severity} severity alerts are automatically mitigated after a short delay.`,
            alertId
        ];

        const { rows } = await pool.query(queryText, values);
        
        if (rows.length > 0) {
            console.log(`[Alert Service] Auto-resolved ${severity} severity alert: ${alertId} after delay`);
        }
    } catch (error) {
        console.error(`[Alert Service] Auto-resolve failed for alert ${alertId}:`, error.message);
    }
};

export const createAlert = async (alertData) => {
    const { sector, type, severity, score, explanation, metadata } = alertData;
    if (!severity || severity.toUpperCase() === 'NONE') {
        return { success: true, skipped: true, reason: 'Non-threat / normal event' };
    }
    const normalizedSeverity = severity.toUpperCase();

    try {
        const queryText = `
            INSERT INTO alerts (sector, type, severity, score, explanation, metadata, status, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING *
        `;
        const values = [
            sector,
            type,
            normalizedSeverity,
            score,
            explanation,
            JSON.stringify(metadata),
            'ACTIVE',
            new Date().toISOString()
        ];

        const { rows } = await pool.query(queryText, values);
        const alert = rows[0] || alertData;

        // Durable scheduled job for LOW-severity operational archival (replaces volatile setTimeout).
        // Genuine MEDIUM/HIGH threats are never auto-resolved solely by a timer.
        if (normalizedSeverity === 'LOW' && alert?.id) {
            const runAfter = new Date(Date.now() + 5 * 60 * 1000).toISOString();
            try {
                await pool.query(
                    `INSERT INTO scheduled_jobs (job_type, payload, run_after)
                     VALUES ($1, $2, $3)`,
                    ['AUTO_ARCHIVE_LOW_ALERT', JSON.stringify({ alertId: alert.id, severity: normalizedSeverity }), runAfter]
                );
            } catch (jobErr) {
                console.warn('[Alert Service] Durable job scheduling skipped:', jobErr.message);
            }
        }

        // Transactional outbox event for downstream SSE / notification workers
        if (alert?.id) {
            try {
                await pool.query(
                    `INSERT INTO outbox_events (aggregate_type, aggregate_id, event_type, payload)
                     VALUES ($1, $2, $3, $4)`,
                    ['alert', alert.id, 'ALERT_CREATED', JSON.stringify({ id: alert.id, sector, type, severity: normalizedSeverity })]
                );
            } catch (outboxErr) {
                console.warn('[Alert Service] Outbox insert skipped:', outboxErr.message);
            }
        }

        if (normalizedSeverity === 'HIGH') {
            try {
                // Fetch email settings from DB
                const settingsQuery = 'SELECT admin_email, email_enabled FROM settings_notifications ORDER BY updated_at DESC LIMIT 1';
                const { rows: settingsRows } = await pool.query(settingsQuery);
                const emailSettings = settingsRows[0];

                if (emailSettings && emailSettings.email_enabled) {
                    await sendAlertEmail(emailSettings.admin_email, alert);
                } else {
                    console.log('[Alert Service] Email disabled by governance policy');
                }
            } catch (emailError) {
                console.error('Non-critical: Alert email failed:', emailError.message);
            }
        }

        return { success: true, alert };
    } catch (error) {
        console.error('Error creating alert:', error);
        const errorMessage = typeof error === 'object' ? JSON.stringify(error) : error.toString();
        return { success: false, error: errorMessage };
    }
};

export const resolveAlert = async (alertId, resolutionData) => {
    try {
        // 1. Check existing resolution_type
        const checkQuery = 'SELECT resolution_type FROM alerts WHERE id = $1';
        const { rows: existingRows } = await pool.query(checkQuery, [alertId]);
        const existingAlert = existingRows[0];

        let queryText;
        let values;

        if (existingAlert?.resolution_type === 'AUTOMATED') {
            queryText = `
                UPDATE alerts
                SET 
                    status = 'RESOLVED',
                    resolution_notes = $1,
                    resolved_at = $2,
                    resolved_by = $3
                WHERE id = $4
                RETURNING *
            `;
            values = [resolutionData.notes, new Date().toISOString(), resolutionData.userId, alertId];
        } else {
            queryText = `
                UPDATE alerts
                SET 
                    status = 'RESOLVED',
                    resolution_notes = $1,
                    resolved_at = $2,
                    resolved_by = $3,
                    resolution_type = 'MANUAL'
                WHERE id = $4
                RETURNING *
            `;
            values = [resolutionData.notes, new Date().toISOString(), resolutionData.userId, alertId];
        }

        const { rows } = await pool.query(queryText, values);
        return { success: true, alert: rows[0] };
    } catch (error) {
        console.error('Error resolving alert:', error);
        return { success: false, error: error.message };
    }
};

