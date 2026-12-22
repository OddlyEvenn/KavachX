import * as responseService from '../services/response.service.js';
import pool from '../utils/db.js';

async function verifySectorScope(user, alertIds) {
    if (user?.role !== 'SECTOR_OWNER' || !user.sector) {
        return { allowed: true };
    }
    const { rows } = await pool.query(
        'SELECT id, sector FROM alerts WHERE id = ANY($1::uuid[])',
        [alertIds]
    );
    if (rows.length !== alertIds.length) {
        return { allowed: false, status: 404, message: 'One or more alerts not found' };
    }
    const unauthorized = rows.some(
        (r) => String(r.sector).toUpperCase() !== String(user.sector).toUpperCase()
    );
    if (unauthorized) {
        return { allowed: false, status: 403, message: 'Access denied: cross-sector response forbidden' };
    }
    return { allowed: true };
}

export const executeAction = async (req, res) => {
    const { alertId, action, target } = req.body || {};

    if (!alertId || !action || !target) {
        return res.status(400).json({
            success: false,
            message: 'Missing required fields: alertId, action, target'
        });
    }

    const scope = await verifySectorScope(req.user, [alertId]);
    if (!scope.allowed) {
        return res.status(scope.status).json({ success: false, message: scope.message });
    }

    const result = await responseService.executeResponse(alertId, action, target);

    if (result.success) {
        res.json(result);
    } else {
        res.status(500).json(result);
    }
};

export const executeBulkAction = async (req, res) => {
    const { alertIds, action, target } = req.body || {};

    if (!alertIds || !Array.isArray(alertIds) || alertIds.length === 0 || !action || !target) {
        return res.status(400).json({
            success: false,
            message: 'Missing required fields: alertIds (non-empty array), action, target'
        });
    }

    const scope = await verifySectorScope(req.user, alertIds);
    if (!scope.allowed) {
        return res.status(scope.status).json({ success: false, message: scope.message });
    }

    const result = await responseService.executeBulkResponse(alertIds, action, target);

    if (result.success) {
        res.json(result);
    } else {
        res.status(500).json(result);
    }
};
