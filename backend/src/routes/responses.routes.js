import express from 'express';
import { executeAction, executeBulkAction } from '../controllers/responses.controller.js';
import { protect } from '../middleware/auth.middleware.js';
import roleMiddleware from '../middleware/role.middleware.js';

const router = express.Router();

router.post('/execute', protect, roleMiddleware(['ADMIN', 'ANALYST', 'SECTOR_OWNER']), executeAction);
router.post('/execute-bulk', protect, roleMiddleware(['ADMIN', 'ANALYST', 'SECTOR_OWNER']), executeBulkAction);

export default router;
