import express from 'express';
import { ingestEvent, getEventStats } from '../controllers/events.controller.js';
import authMiddleware from '../middleware/auth.middleware.js';
import { requireApiKey } from '../middleware/apiKey.middleware.js';
import { createRateLimiter } from '../middleware/rateLimit.middleware.js';

const router = express.Router();
const ingestLimiter = createRateLimiter({ windowMs: 60_000, max: 300, keyPrefix: 'rl:ingest' });

// Require scoped API key and rate limit on sensor ingestion
router.post('/ingest', ingestLimiter, requireApiKey, ingestEvent);
router.get('/stats', authMiddleware, getEventStats);

export default router;
