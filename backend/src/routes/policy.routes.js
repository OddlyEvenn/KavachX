import express from 'express';
import { listPolicies, simulatePolicyDecision } from '../controllers/policy.controller.js';
import authMiddleware from '../middleware/auth.middleware.js';

const router = express.Router();

router.get('/', authMiddleware, listPolicies);
router.post('/evaluate', authMiddleware, simulatePolicyDecision);

export default router;
