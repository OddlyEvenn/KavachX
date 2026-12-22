import jwt from 'jsonwebtoken';
import { getJwtSecret } from '../config/security.js';
import pool from '../utils/db.js';

const authMiddleware = async (req, res, next) => {
    const token = req.cookies?.token;

    if (!token) {
        return res.status(401).json({ success: false, message: 'Authentication required' });
    }

    try {
        const decoded = jwt.verify(token, getJwtSecret(), { algorithms: ['HS256'] });

        // Verify user is still active in DB (rejects disabled/revoked sessions)
        const { rows } = await pool.query(
            'SELECT id, email, role, name, sector, is_active, is_verified FROM users WHERE id = $1 LIMIT 1',
            [decoded.id]
        );
        const user = rows[0];
        if (!user || !user.is_active || !user.is_verified) {
            return res.status(401).json({ success: false, message: 'Account disabled or session revoked' });
        }

        req.user = {
            id: user.id,
            email: user.email,
            role: user.role,
            name: user.name,
            sector: user.sector,
        };
        next();
    } catch (error) {
        return res.status(401).json({ success: false, message: 'Invalid or expired token' });
    }
};

export const protect = authMiddleware;

export const isAdmin = (req, res, next) => {
    if (req.user && req.user.role === 'ADMIN') {
        next();
    } else {
        res.status(403).json({ success: false, message: 'Admin access required' });
    }
};

export default authMiddleware;
