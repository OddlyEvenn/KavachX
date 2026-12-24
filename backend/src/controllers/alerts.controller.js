import * as alertService from '../services/alert.service.js';
import pool from '../utils/db.js';

export const getAlerts = async (req, res) => {
    try {
        const { sector, severity, status, cursor } = req.query;
        const limit = Math.min(Math.max(parseInt(req.query.limit || '50', 10) || 50, 1), 200);

        let queryText = 'SELECT * FROM alerts';
        let conditions = [];
        let values = [];

        // Sector Scoping: SECTOR_OWNERs only see their assigned sector
        if (req.user.role === 'SECTOR_OWNER' && req.user.sector) {
            conditions.push(`sector = $${values.length + 1}`);
            values.push(req.user.sector);
        } else if (sector) {
            conditions.push(`sector = $${values.length + 1}`);
            values.push(sector);
        }

        if (severity) {
            conditions.push(`severity = $${values.length + 1}`);
            values.push(severity);
        }
        if (status) {
            conditions.push(`status = $${values.length + 1}`);
            values.push(status);
        }
        if (cursor) {
            conditions.push(`created_at < $${values.length + 1}`);
            values.push(cursor);
        }

        if (conditions.length > 0) {
            queryText += ' WHERE ' + conditions.join(' AND ');
        }

        values.push(limit + 1);
        queryText += ` ORDER BY created_at DESC, id DESC LIMIT $${values.length}`;

        const { rows } = await pool.query(queryText, values);
        const hasMore = rows.length > limit;
        const alerts = hasMore ? rows.slice(0, limit) : rows;
        const nextCursor = hasMore && alerts.length > 0 ? alerts[alerts.length - 1].created_at : null;

        res.json({ success: true, alerts, nextCursor, hasMore });
    } catch (error) {
        res.status(500).json({ success: false, message: error.message });
    }
};

export const getAlertById = async (req, res) => {
    try {
        const { id } = req.params;
        const { rows } = await pool.query('SELECT * FROM alerts WHERE id = $1', [id]);
        const alert = rows[0];

        if (!alert) return res.status(404).json({ success: false, message: 'Alert not found' });

        if (req.user.role === 'SECTOR_OWNER' && req.user.sector &&
            alert.sector?.toUpperCase() !== req.user.sector.toUpperCase()) {
            return res.status(403).json({ success: false, message: 'Access denied for this sector' });
        }

        res.json({ success: true, alert });
    } catch (error) {
        res.status(404).json({ success: false, message: 'Alert not found' });
    }
};

export const resolveAlert = async (req, res) => {
    const { id } = req.params;
    const { notes } = req.body || {};

    try {
        if (req.user.role === 'SECTOR_OWNER' && req.user.sector) {
            const { rows } = await pool.query('SELECT sector FROM alerts WHERE id = $1', [id]);
            if (rows.length === 0) {
                return res.status(404).json({ success: false, message: 'Alert not found' });
            }
            if (rows[0].sector?.toUpperCase() !== req.user.sector.toUpperCase()) {
                return res.status(403).json({ success: false, message: 'Access denied for this sector' });
            }
        }

        const result = await alertService.resolveAlert(id, { notes, userId: req.user.id });

        if (result.success) {
            res.json({ success: true, message: 'Alert resolved', alert: result.alert });
        } else {
            res.status(500).json({ success: false, message: result.error });
        }
    } catch (error) {
        res.status(500).json({ success: false, message: error.message });
    }
};

