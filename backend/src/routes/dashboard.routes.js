import express from 'express';
import { getDashboardData, emailDossier } from '../controllers/dashboard.controller.js';
import authMiddleware from '../middleware/auth.middleware.js';
import roleMiddleware from '../middleware/role.middleware.js';

const router = express.Router();

router.get('/', authMiddleware, getDashboardData);
router.post('/send-dossier', authMiddleware, roleMiddleware(['ADMIN', 'SECTOR_OWNER']), emailDossier);

export default router;
