import express from 'express';
import { listPolicies, simulatePolicyDecision } from '../controllers/policy.controller.js';
import { authenticateToken } from '../middleware/auth.middleware.js';

const router = express.Router();

router.get('/', authenticateToken, listPolicies);
router.post('/evaluate', authenticateToken, simulatePolicyDecision);

export default router;
