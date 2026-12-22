import jwt from 'jsonwebtoken';
import bcrypt from 'bcryptjs';
import crypto from 'crypto';
import pool from '../utils/db.js';
import { getJwtSecret } from '../config/security.js';
import { sendOTPEmail, sendResetPasswordEmail } from '../utils/mailer.js';

const MAX_OTP_ATTEMPTS = 5;

function hashSecretValue(val) {
    return crypto.createHash('sha256').update(String(val)).digest('hex');
}

export const register = async (req, res) => {
    const { email, password, role, name } = req.body || {};

    if (!email || typeof email !== 'string' || !password || typeof password !== 'string' || !name || typeof name !== 'string') {
        return res.status(400).json({ success: false, message: 'Valid email, password, and name are required' });
    }
    if (password.length < 8) {
        return res.status(400).json({ success: false, message: 'Password must be at least 8 characters' });
    }
    // Prevent privilege escalation: public registration is strictly restricted to ANALYST
    if (role && String(role).toUpperCase() !== 'ANALYST') {
        return res.status(403).json({ success: false, message: 'Privileged roles cannot be self-assigned' });
    }

    try {
        const hashedPassword = await bcrypt.hash(password, 10);
        const otp = crypto.randomInt(100000, 1000000).toString();
        const hashedOtp = hashSecretValue(otp);

        // 1. Check if user already exists
        const checkUserQuery = 'SELECT id FROM users WHERE email = $1';
        const { rows: existingUsers } = await pool.query(checkUserQuery, [email]);
        if (existingUsers.length > 0) return res.status(400).json({ success: false, message: 'User already exists' });

        // 2. Create unverified ANALYST user
        const insertUserQuery = `
            INSERT INTO users (email, password, role, name, sector, is_verified)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, email, role, name, sector, is_verified
        `;
        const userValues = [email, hashedPassword, 'ANALYST', name.trim(), null, false];
        await pool.query(insertUserQuery, userValues);

        // 3. Store hashed single-use OTP
        await pool.query('DELETE FROM otp_verifications WHERE email = $1 AND purpose = $2', [email, 'REGISTER']);
        const insertOTPQuery = `
            INSERT INTO otp_verifications (email, otp_code, purpose, attempts, expires_at)
            VALUES ($1, $2, $3, $4, $5)
        `;
        const otpValues = [
            email,
            hashedOtp,
            'REGISTER',
            0,
            new Date(Date.now() + 10 * 60 * 1000).toISOString()
        ];
        await pool.query(insertOTPQuery, otpValues);

        // 4. Send Email and check result
        const mailResult = await sendOTPEmail(email, otp);
        if (mailResult && mailResult.success === false) {
            return res.status(502).json({ success: false, message: 'Failed to deliver verification email' });
        }

        res.status(201).json({ success: true, message: 'OTP sent to email. Please verify to complete registration.' });
    } catch (error) {
        console.error('[Auth Controller] Registration Error:', error);
        res.status(500).json({ success: false, message: 'Registration failed' });
    }
};

export const verifyOTP = async (req, res) => {
    const { email, otp, purpose } = req.body || {};

    if (!email || !otp || !purpose) {
        return res.status(400).json({ success: false, message: 'Email, OTP, and purpose are required' });
    }

    try {
        const { rows: otpRecords } = await pool.query(
            `SELECT * FROM otp_verifications
             WHERE email = $1 AND purpose = $2 AND expires_at > $3
             ORDER BY created_at DESC LIMIT 1`,
            [email, purpose, new Date().toISOString()]
        );
        const verification = otpRecords[0];

        if (!verification) {
            return res.status(400).json({ success: false, message: 'Invalid or expired OTP' });
        }

        const attempts = verification.attempts || 0;
        if (attempts >= MAX_OTP_ATTEMPTS) {
            await pool.query('DELETE FROM otp_verifications WHERE id = $1', [verification.id]);
            return res.status(429).json({ success: false, message: 'Too many failed OTP attempts. Please request a new code.' });
        }

        const hashedInput = hashSecretValue(String(otp).trim());
        if (hashedInput !== verification.otp_code) {
            const nextAttempts = attempts + 1;
            if (nextAttempts >= MAX_OTP_ATTEMPTS) {
                await pool.query('DELETE FROM otp_verifications WHERE id = $1', [verification.id]);
                return res.status(429).json({ success: false, message: 'Too many failed OTP attempts. Please request a new code.' });
            }
            await pool.query('UPDATE otp_verifications SET attempts = $1 WHERE id = $2', [nextAttempts, verification.id]);
            return res.status(400).json({ success: false, message: 'Invalid or expired OTP' });
        }

        if (purpose === 'REGISTER') {
            await pool.query('UPDATE users SET is_verified = true WHERE email = $1', [email]);
        }

        // Single use OTP - delete after use
        await pool.query('DELETE FROM otp_verifications WHERE id = $1', [verification.id]);

        // For password recovery, issue a single-use resetToken bound to this user & purpose
        if (purpose === 'FORGOT_PASSWORD') {
            const resetToken = crypto.randomBytes(32).toString('hex');
            const hashedResetToken = hashSecretValue(resetToken);
            await pool.query(
                `INSERT INTO otp_verifications (email, otp_code, purpose, attempts, expires_at)
                 VALUES ($1, $2, $3, $4, $5)`,
                [email, hashedResetToken, 'RESET_TOKEN', 0, new Date(Date.now() + 15 * 60 * 1000).toISOString()]
            );
            return res.json({ success: true, message: 'Verification successful', resetToken });
        }

        res.json({ success: true, message: 'Verification successful' });
    } catch (error) {
        console.error('[Auth Controller] OTP Verification Error:', error);
        res.status(500).json({ success: false, message: 'OTP verification failed' });
    }
};

export const login = async (req, res) => {
    const { email, password } = req.body || {};

    if (!email || !password) {
        return res.status(400).json({ success: false, message: 'Email and password are required' });
    }

    try {
        const selectUserQuery = 'SELECT * FROM users WHERE email = $1';
        const { rows: userRows } = await pool.query(selectUserQuery, [email]);
        const user = userRows[0];

        if (!user) return res.status(401).json({ success: false, message: 'Invalid credentials' });

        const isMatch = await bcrypt.compare(password, user.password);
        if (!isMatch) return res.status(401).json({ success: false, message: 'Invalid credentials' });

        if (!user.is_active) return res.status(403).json({ success: false, message: 'Account is disabled' });
        if (!user.is_verified) return res.status(403).json({ success: false, message: 'Please verify your email first' });

        const token = jwt.sign(
            { id: user.id, email: user.email, role: user.role, name: user.name, sector: user.sector },
            getJwtSecret(),
            { algorithm: 'HS256', expiresIn: '24h' }
        );

        res.cookie('token', token, {
            httpOnly: true,
            secure: process.env.NODE_ENV === 'production',
            sameSite: process.env.NODE_ENV === 'production' ? 'none' : 'lax',
            maxAge: 24 * 60 * 60 * 1000,
        });

        res.json({ success: true, user: { id: user.id, email: user.email, role: user.role, name: user.name, sector: user.sector } });
    } catch (error) {
        console.error('[Auth Controller] Login Error:', error);
        res.status(500).json({ success: false, message: 'Login failed' });
    }
};

export const forgotPassword = async (req, res) => {
    const { email } = req.body || {};
    if (!email || typeof email !== 'string') {
        return res.status(400).json({ success: false, message: 'Valid email is required' });
    }

    try {
        const checkUserQuery = 'SELECT id FROM users WHERE email = $1';
        const { rows: userRows } = await pool.query(checkUserQuery, [email]);

        // Generic response prevents account enumeration
        if (userRows.length === 0) {
            return res.json({ success: true, message: 'If an account exists, a password reset link has been sent.' });
        }

        const resetToken = crypto.randomBytes(32).toString('hex');
        const hashedToken = hashSecretValue(resetToken);

        await pool.query('DELETE FROM otp_verifications WHERE email = $1 AND purpose = $2', [email, 'FORGOT_PASSWORD']);
        const insertOTPQuery = `
            INSERT INTO otp_verifications (email, otp_code, purpose, attempts, expires_at)
            VALUES ($1, $2, $3, $4, $5)
        `;
        const otpValues = [
            email,
            hashedToken,
            'FORGOT_PASSWORD',
            0,
            new Date(Date.now() + 30 * 60 * 1000).toISOString()
        ];
        await pool.query(insertOTPQuery, otpValues);

        await sendResetPasswordEmail(email, resetToken);

        res.json({ success: true, message: 'If an account exists, a password reset link has been sent.' });
    } catch (error) {
        console.error('[Auth Controller] Forgot Password Error:', error);
        res.status(500).json({ success: false, message: 'Failed to process password reset request' });
    }
};

export const resetPassword = async (req, res) => {
    const { token, newPassword } = req.body || {};
    if (!token || typeof token !== 'string' || !newPassword || typeof newPassword !== 'string') {
        return res.status(400).json({ success: false, message: 'Reset token and new password are required' });
    }
    if (newPassword.length < 8) {
        return res.status(400).json({ success: false, message: 'Password must be at least 8 characters' });
    }

    const hashedToken = hashSecretValue(token);

    try {
        const selectOTPQuery = `
            SELECT * FROM otp_verifications
            WHERE otp_code = $1 AND purpose IN ('FORGOT_PASSWORD', 'RESET_TOKEN') AND expires_at > $2
            LIMIT 1
        `;
        const { rows: verificationRows } = await pool.query(selectOTPQuery, [hashedToken, new Date().toISOString()]);
        const verification = verificationRows[0];

        if (!verification) return res.status(400).json({ success: false, message: 'Invalid or expired reset link' });

        const newHashedPassword = await bcrypt.hash(newPassword, 10);

        await pool.query('UPDATE users SET password = $1 WHERE email = $2', [newHashedPassword, verification.email]);
        await pool.query('DELETE FROM otp_verifications WHERE id = $1', [verification.id]);

        res.json({ success: true, message: 'Password reset successful' });
    } catch (error) {
        console.error('[Auth Controller] Reset Password Error:', error);
        res.status(500).json({ success: false, message: 'Password reset failed' });
    }
};

export const logout = (req, res) => {
    res.clearCookie('token');
    res.json({ success: true, message: 'Logged out successfully' });
};

export const getMe = (req, res) => {
    res.json({ success: true, user: req.user });
};

