import express from 'express';
import { login, logout, getMe, register, verifyOTP, forgotPassword, resetPassword } from '../controllers/auth.controller.js';
import authMiddleware from '../middleware/auth.middleware.js';
import { createRateLimiter } from '../middleware/rateLimit.middleware.js';

const router = express.Router();
const authLimiter = createRateLimiter({ windowMs: 60_000, max: 20, keyPrefix: 'rl:auth' });

router.post('/register', authLimiter, register);
router.post('/verify-otp', authLimiter, verifyOTP);
router.post('/login', authLimiter, login);
router.post('/logout', logout);
router.post('/forgot-password', authLimiter, forgotPassword);
router.post('/reset-password', authLimiter, resetPassword);
router.get('/me', authMiddleware, getMe);

export default router;
