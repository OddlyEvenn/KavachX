import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import bcrypt from 'bcryptjs';
import jwt from 'jsonwebtoken';
import request from 'supertest';

// Set strong test JWT secret BEFORE dynamically importing app (ESM static imports hoist)
process.env.NODE_ENV = 'test';
process.env.JWT_SECRET = 'test_super_strong_jwt_secret_at_least_64_characters_long_1234567890';

const { default: pool } = await import('../src/utils/db.js');
const { default: app } = await import('../src/index.js');
const { validateSecurityConfig } = await import('../src/config/security.js');
const { resetRateLimiterMemory } = await import('../src/middleware/rateLimit.middleware.js');

// --- In-memory mock state for pool.query ---
const state = {
    users: [],
    otps: [],
    apiKeys: [],
    alerts: [],
    events: [],
};

function hashSha256(val) {
    return crypto.createHash('sha256').update(String(val)).digest('hex');
}

const originalQuery = pool.query.bind(pool);

test.before(async () => {
    const pwHash = await bcrypt.hash('Password123!', 4);
    state.users = [
        {
            id: '11111111-1111-1111-1111-111111111111',
            email: 'admin@kavachx.test',
            password: pwHash,
            role: 'ADMIN',
            sector: null,
            name: 'Admin User',
            is_verified: true,
            is_active: true,
        },
        {
            id: '22222222-2222-2222-2222-222222222222',
            email: 'health@kavachx.test',
            password: pwHash,
            role: 'SECTOR_OWNER',
            sector: 'HEALTHCARE',
            name: 'Health Owner',
            is_verified: true,
            is_active: true,
        },
        {
            id: '33333333-3333-3333-3333-333333333333',
            email: 'disabled@kavachx.test',
            password: pwHash,
            role: 'ANALYST',
            sector: null,
            name: 'Disabled User',
            is_verified: true,
            is_active: false,
        },
    ];

    state.apiKeys = [
        {
            id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            label: 'Healthcare Sensor Key',
            key_hash: hashSha256('kx_test_health_key_1234567890abcdef'),
            key_prefix: 'kx_test_hea',
            sector: 'HEALTHCARE',
            is_active: true,
        },
    ];

    state.alerts = [
        {
            id: '99999999-9999-9999-9999-999999999999',
            sector: 'URBAN',
            type: 'ML_DDOS',
            severity: 'HIGH',
            score: 0.92,
            status: 'ACTIVE',
            metadata: {},
        },
    ];

    pool.query = async (sql, params = []) => {
        const q = String(sql).replace(/\s+/g, ' ').trim();

        if (q.startsWith('SELECT id, email, role, name, sector, is_active, is_verified FROM users WHERE id = $1')) {
            const u = state.users.find((x) => x.id === params[0]);
            return { rows: u ? [u] : [] };
        }
        if (q.startsWith('SELECT * FROM users WHERE email = $1')) {
            const u = state.users.find((x) => x.email === params[0]);
            return { rows: u ? [u] : [] };
        }
        if (q.startsWith('SELECT id FROM users WHERE email = $1')) {
            const u = state.users.find((x) => x.email === params[0]);
            return { rows: u ? [{ id: u.id }] : [] };
        }
        if (q.startsWith('INSERT INTO users')) {
            const newUser = {
                id: crypto.randomUUID(),
                email: params[0],
                password: params[1],
                role: params[2],
                name: params[3],
                sector: params[4],
                is_verified: params[5],
                is_active: true,
            };
            state.users.push(newUser);
            return { rows: [newUser] };
        }
        if (q.startsWith('UPDATE users SET is_verified = true WHERE email = $1')) {
            const u = state.users.find((x) => x.email === params[0]);
            if (u) u.is_verified = true;
            return { rows: [] };
        }
        if (q.startsWith('UPDATE users SET password = $1 WHERE email = $2')) {
            const u = state.users.find((x) => x.email === params[1]);
            if (u) u.password = params[0];
            return { rows: [] };
        }
        if (q.startsWith('DELETE FROM otp_verifications WHERE email = $1 AND purpose = $2')) {
            state.otps = state.otps.filter((o) => !(o.email === params[0] && o.purpose === params[1]));
            return { rows: [] };
        }
        if (q.startsWith('INSERT INTO otp_verifications')) {
            const rec = {
                id: crypto.randomUUID(),
                email: params[0],
                otp_code: params[1],
                purpose: params[2],
                attempts: params[3],
                expires_at: params[4],
            };
            state.otps.push(rec);
            return { rows: [rec] };
        }
        if (q.startsWith('SELECT * FROM otp_verifications WHERE email = $1 AND purpose = $2')) {
            const now = params[2];
            const found = state.otps.filter(
                (o) => o.email === params[0] && o.purpose === params[1] && o.expires_at > now
            );
            return { rows: found.slice(-1) };
        }
        if (q.startsWith('SELECT * FROM otp_verifications WHERE otp_code = $1 AND purpose IN')) {
            const now = params[1];
            const found = state.otps.filter(
                (o) =>
                    o.otp_code === params[0] &&
                    (o.purpose === 'FORGOT_PASSWORD' || o.purpose === 'RESET_TOKEN') &&
                    o.expires_at > now
            );
            return { rows: found.slice(0, 1) };
        }
        if (q.startsWith('UPDATE otp_verifications SET attempts = $1 WHERE id = $2')) {
            const rec = state.otps.find((o) => o.id === params[1]);
            if (rec) rec.attempts = params[0];
            return { rows: [] };
        }
        if (q.startsWith('DELETE FROM otp_verifications WHERE id = $1')) {
            state.otps = state.otps.filter((o) => o.id !== params[0]);
            return { rows: [] };
        }
        if (q.startsWith('SELECT id, label, sector, is_active FROM api_keys WHERE key_hash = $1')) {
            const k = state.apiKeys.find((x) => x.key_hash === params[0] && x.is_active);
            return { rows: k ? [k] : [] };
        }
        if (q.startsWith('SELECT * FROM alerts WHERE id = $1')) {
            const a = state.alerts.find((x) => x.id === params[0]);
            return { rows: a ? [a] : [] };
        }
        if (q.startsWith('SELECT sector FROM alerts WHERE id = $1')) {
            const a = state.alerts.find((x) => x.id === params[0]);
            return { rows: a ? [{ sector: a.sector }] : [] };
        }
        if (q.startsWith('SELECT id, sector FROM alerts WHERE id = ANY')) {
            const ids = params[0] || [];
            const rows = state.alerts.filter((x) => ids.includes(x.id)).map((x) => ({ id: x.id, sector: x.sector }));
            return { rows };
        }
        if (q.startsWith('INSERT INTO events')) {
            const ev = {
                id: crypto.randomUUID(),
                sector: params[0],
                type: params[1],
                severity: params[2],
                metadata: JSON.parse(params[3]),
                created_at: params[4],
            };
            state.events.push(ev);
            return { rows: [ev] };
        }
        if (q.startsWith('INSERT INTO alerts')) {
            const al = {
                id: crypto.randomUUID(),
                sector: params[0],
                type: params[1],
                severity: params[2],
                score: params[3],
                explanation: params[4],
                metadata: JSON.parse(params[5]),
                status: params[6],
                created_at: params[7],
            };
            state.alerts.push(al);
            return { rows: [al] };
        }

        return { rows: [] };
    };
});

test.after(() => {
    pool.query = originalQuery;
});

test.beforeEach(() => {
    resetRateLimiterMemory();
});

function signCookieFor(user) {
    const token = jwt.sign(
        { id: user.id, email: user.email, role: user.role, sector: user.sector },
        process.env.JWT_SECRET,
        { algorithm: 'HS256', expiresIn: '1h' }
    );
    return `token=${token}`;
}

test('Security Config: fails fast if JWT_SECRET is missing or weak', () => {
    const prev = process.env.JWT_SECRET;
    try {
        delete process.env.JWT_SECRET;
        assert.throws(() => validateSecurityConfig(), /FATAL: JWT_SECRET/);
        process.env.JWT_SECRET = 'short';
        assert.throws(() => validateSecurityConfig(), /FATAL: JWT_SECRET/);
    } finally {
        process.env.JWT_SECRET = prev;
    }
});

test('Auth: rejects self-assigned privileged role on registration (403)', async () => {
    const res = await request(app)
        .post('/api/auth/register')
        .send({ email: 'attacker@kavachx.test', password: 'Password123!', role: 'ADMIN', name: 'Attacker' });
    assert.equal(res.status, 403);
});

test('Auth: disabled user cannot log in (403) or use existing JWT (401)', async () => {
    const loginRes = await request(app)
        .post('/api/auth/login')
        .send({ email: 'disabled@kavachx.test', password: 'Password123!' });
    assert.equal(loginRes.status, 403);

    const cookie = signCookieFor(state.users[2]);
    const meRes = await request(app).get('/api/auth/me').set('Cookie', cookie);
    assert.equal(meRes.status, 401);
});

test('Auth: forgot-password returns generic 200 and OTP brute-force locks out after 5 attempts', async () => {
    const forgotRes = await request(app)
        .post('/api/auth/forgot-password')
        .send({ email: 'nonexistent@kavachx.test' });
    assert.equal(forgotRes.status, 200);

    // Seed a hashed OTP for FORGOT_PASSWORD
    const rawOtp = '654321';
    state.otps.push({
        id: crypto.randomUUID(),
        email: 'health@kavachx.test',
        otp_code: hashSha256(rawOtp),
        purpose: 'FORGOT_PASSWORD',
        attempts: 0,
        expires_at: new Date(Date.now() + 600_000).toISOString(),
    });

    for (let i = 0; i < 4; i++) {
        const bad = await request(app)
            .post('/api/auth/verify-otp')
            .send({ email: 'health@kavachx.test', otp: '000000', purpose: 'FORGOT_PASSWORD' });
        assert.equal(bad.status, 400);
    }
    const fifth = await request(app)
        .post('/api/auth/verify-otp')
        .send({ email: 'health@kavachx.test', otp: '000000', purpose: 'FORGOT_PASSWORD' });
    assert.equal(fifth.status, 429);
});

test('Auth: VerifyOTP FORGOT_PASSWORD issues resetToken accepted by reset-password', async () => {
    const rawOtp = '987654';
    state.otps.push({
        id: crypto.randomUUID(),
        email: 'health@kavachx.test',
        otp_code: hashSha256(rawOtp),
        purpose: 'FORGOT_PASSWORD',
        attempts: 0,
        expires_at: new Date(Date.now() + 600_000).toISOString(),
    });

    const verifyRes = await request(app)
        .post('/api/auth/verify-otp')
        .send({ email: 'health@kavachx.test', otp: rawOtp, purpose: 'FORGOT_PASSWORD' });
    assert.equal(verifyRes.status, 200);
    assert.ok(verifyRes.body.resetToken);

    const resetRes = await request(app)
        .post('/api/auth/reset-password')
        .send({ token: verifyRes.body.resetToken, newPassword: 'NewStrongPassword123!' });
    assert.equal(resetRes.status, 200);
});

test('RBAC & IDOR: SECTOR_OWNER cannot access or act on another sector alert, dossier, or admin logs', async () => {
    const healthCookie = signCookieFor(state.users[1]); // HEALTHCARE owner
    const urbanAlertId = state.alerts[0].id;

    const getRes = await request(app).get(`/api/alerts/${urbanAlertId}`).set('Cookie', healthCookie);
    assert.equal(getRes.status, 403);

    const resolveRes = await request(app)
        .patch(`/api/alerts/${urbanAlertId}/resolve`)
        .set('Cookie', healthCookie)
        .set('X-Requested-With', 'XMLHttpRequest')
        .send({ notes: 'unauthorized' });
    assert.equal(resolveRes.status, 403);

    const respRes = await request(app)
        .post('/api/responses/execute')
        .set('Cookie', healthCookie)
        .set('X-Requested-With', 'XMLHttpRequest')
        .send({ alertId: urbanAlertId, action: 'BLOCK_IP', target: '1.2.3.4' });
    assert.equal(respRes.status, 403);

    const dossierRes = await request(app)
        .post('/api/dashboard/send-dossier')
        .set('Cookie', healthCookie)
        .set('X-Requested-With', 'XMLHttpRequest')
        .send({ sectorId: 'URBAN' });
    assert.equal(dossierRes.status, 403);

    const logsRes = await request(app).get('/api/simulator/logs').set('Cookie', healthCookie);
    assert.equal(logsRes.status, 403);
});

test('CSRF: rejects cookie-authenticated state-changing request without X-Requested-With', async () => {
    const adminCookie = signCookieFor(state.users[0]);
    const res = await request(app)
        .post('/api/responses/execute')
        .set('Cookie', adminCookie)
        .send({ alertId: state.alerts[0].id, action: 'BLOCK_IP', target: '1.2.3.4' });
    assert.equal(res.status, 403);
});

test('Ingest: requires scoped API key, prevents IP spoofing, and skips alerts when ML is degraded', async () => {
    const noKeyRes = await request(app)
        .post('/api/events/ingest')
        .send({ sector: 'HEALTHCARE', type: 'TELEMETRY' });
    assert.equal(noKeyRes.status, 401);

    const wrongSectorRes = await request(app)
        .post('/api/events/ingest')
        .set('X-API-Key', 'kx_test_health_key_1234567890abcdef')
        .send({ sector: 'URBAN', type: 'TELEMETRY' });
    assert.equal(wrongSectorRes.status, 403);

    const initialAlertsCount = state.alerts.length;
    const okRes = await request(app)
        .post('/api/events/ingest')
        .set('X-API-Key', 'kx_test_health_key_1234567890abcdef')
        .send({ sector: 'HEALTHCARE', type: 'TELEMETRY', metadata: { ip: '8.8.8.8' } });
    assert.equal(okRes.status, 201);

    const storedEvent = state.events[state.events.length - 1];
    assert.equal(storedEvent.metadata.reported_ip, '8.8.8.8');
    assert.notEqual(storedEvent.metadata.peer_ip, '8.8.8.8');
    assert.equal(storedEvent.metadata.ip, storedEvent.metadata.peer_ip);
    // ML is not running in unit test -> degraded -> must NOT create a fake threat alert
    assert.equal(state.alerts.length, initialAlertsCount);
});
