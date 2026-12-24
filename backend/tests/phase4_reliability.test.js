import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import jwt from 'jsonwebtoken';
import request from 'supertest';

process.env.NODE_ENV = 'test';
process.env.JWT_SECRET = 'test_super_strong_jwt_secret_at_least_64_characters_long_1234567890';

const { default: pool } = await import('../src/utils/db.js');
const { default: redisClient } = await import('../src/utils/redisClient.js');
const { default: app } = await import('../src/index.js');
const { resetRateLimiterMemory } = await import('../src/middleware/rateLimit.middleware.js');
const { recordSlidingWindowEvent } = await import('../src/utils/redisWindow.js');

function hashSha256(val) {
    return crypto.createHash('sha256').update(String(val)).digest('hex');
}

const originalQuery = pool.query.bind(pool);
const state = {
    admin: {
        id: '11111111-1111-1111-1111-111111111111',
        email: 'admin@kavachx.test',
        role: 'ADMIN',
        name: 'Admin',
        sector: null,
        is_active: true,
        is_verified: true,
    },
    apiKey: {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        label: 'Test Key',
        key_hash: hashSha256('kx_phase4_test_key_1234567890abcdef'),
        sector: 'HEALTHCARE',
        is_active: true,
    },
    alerts: [
        { id: '00000000-0000-0000-0000-000000000003', sector: 'HEALTHCARE', severity: 'HIGH', status: 'ACTIVE', created_at: '2026-12-24T10:03:00Z' },
        { id: '00000000-0000-0000-0000-000000000002', sector: 'HEALTHCARE', severity: 'MEDIUM', status: 'ACTIVE', created_at: '2026-12-24T10:02:00Z' },
        { id: '00000000-0000-0000-0000-000000000001', sector: 'HEALTHCARE', severity: 'LOW', status: 'ACTIVE', created_at: '2026-12-24T10:01:00Z' },
    ],
    bulkUpdates: 0,
};

test.before(() => {
    pool.query = async (sql, params = []) => {
        const q = String(sql).replace(/\s+/g, ' ').trim();
        if (q.startsWith('SELECT id, email, role, name, sector, is_active, is_verified FROM users WHERE id = $1')) {
            return { rows: params[0] === state.admin.id ? [state.admin] : [] };
        }
        if (q.startsWith('SELECT id, label, sector, is_active FROM api_keys WHERE key_hash = $1')) {
            return { rows: params[0] === state.apiKey.key_hash ? [state.apiKey] : [] };
        }
        if (q.startsWith('SELECT * FROM alerts')) {
            let rows = [...state.alerts];
            if (q.includes('created_at <')) {
                const cursor = params[0];
                rows = rows.filter((r) => r.created_at < cursor);
            }
            const limit = params[params.length - 1];
            return { rows: rows.slice(0, limit) };
        }
        if (q.startsWith('UPDATE alerts SET metadata = COALESCE(metadata')) {
            state.bulkUpdates += 1;
            return { rowCount: (params[3] || []).length, rows: [] };
        }
        return { rows: [] };
    };
});

test.after(async () => {
    pool.query = originalQuery;
    delete process.env.ASYNC_INGEST;
    if (redisClient?.isOpen) {
        await redisClient.quit().catch(() => {});
    }
});

test.beforeEach(() => {
    resetRateLimiterMemory();
});

test('Phase 04: Keyset cursor pagination on GET /api/alerts', async () => {
    const token = jwt.sign({ id: state.admin.id }, process.env.JWT_SECRET, { algorithm: 'HS256', expiresIn: '1h' });
    const res1 = await request(app).get('/api/alerts?limit=2').set('Cookie', `token=${token}`);
    assert.equal(res1.status, 200);
    assert.equal(res1.body.alerts.length, 2);
    assert.equal(res1.body.hasMore, true);
    assert.equal(res1.body.nextCursor, '2026-12-24T10:02:00Z');

    const res2 = await request(app).get(`/api/alerts?limit=2&cursor=${encodeURIComponent(res1.body.nextCursor)}`).set('Cookie', `token=${token}`);
    assert.equal(res2.status, 200);
    assert.equal(res2.body.alerts.length, 1);
    assert.equal(res2.body.hasMore, false);
});

test('Phase 04: Atomic single-query bulk response (no N+1)', async () => {
    state.bulkUpdates = 0;
    const token = jwt.sign({ id: state.admin.id }, process.env.JWT_SECRET, { algorithm: 'HS256', expiresIn: '1h' });
    const res = await request(app)
        .post('/api/responses/execute-bulk')
        .set('Cookie', `token=${token}`)
        .set('X-Requested-With', 'XMLHttpRequest')
        .send({
            alertIds: ['00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002'],
            action: 'DISABLE_USER',
            target: 'bad@kavachx.test',
        });
    assert.equal(res.status, 200);
    assert.equal(state.bulkUpdates, 1);
    assert.equal(res.body.resolvedCount, 2);
});

test('Phase 04: Redis Streams async 202, Idempotency-Key deduplication, and 503 backpressure', async () => {
    process.env.ASYNC_INGEST = 'true';
    const seenIdem = new Set();
    let fakeStreamLen = 0;

    // Temporarily stub Redis methods on redisClient
    const origIsOpen = Object.getOwnPropertyDescriptor(redisClient, 'isOpen');
    Object.defineProperty(redisClient, 'isOpen', { value: true, configurable: true });
    redisClient.set = async (k) => {
        if (seenIdem.has(k)) return null;
        seenIdem.add(k);
        return 'OK';
    };
    redisClient.xLen = async () => fakeStreamLen;
    redisClient.xAdd = async () => {
        fakeStreamLen += 1;
        return '1700000000000-0';
    };
    redisClient.sIsMember = async () => false;
    redisClient.incr = async () => 1;
    redisClient.expire = async () => true;

    try {
        // 1. First request -> 202 Accepted
        const r1 = await request(app)
            .post('/api/events/ingest')
            .set('X-API-Key', 'kx_phase4_test_key_1234567890abcdef')
            .set('Idempotency-Key', 'idem-001')
            .send({ sector: 'HEALTHCARE', type: 'FLOW' });
        assert.equal(r1.status, 202);
        assert.equal(r1.body.queued, true);

        // 2. Duplicate Idempotency-Key -> 200 duplicate
        const r2 = await request(app)
            .post('/api/events/ingest')
            .set('X-API-Key', 'kx_phase4_test_key_1234567890abcdef')
            .set('Idempotency-Key', 'idem-001')
            .send({ sector: 'HEALTHCARE', type: 'FLOW' });
        assert.equal(r2.status, 200);
        assert.equal(r2.body.duplicate, true);

        // 3. Saturated backlog -> 503 Service Unavailable
        fakeStreamLen = 50000;
        const r3 = await request(app)
            .post('/api/events/ingest')
            .set('X-API-Key', 'kx_phase4_test_key_1234567890abcdef')
            .send({ sector: 'HEALTHCARE', type: 'FLOW' });
        assert.equal(r3.status, 503);
    } finally {
        if (origIsOpen) Object.defineProperty(redisClient, 'isOpen', origIsOpen);
        else delete redisClient.isOpen;
    }
});

test('Phase 04: recordSlidingWindowEvent executes atomic Lua or falls back safely', async () => {
    const res = await recordSlidingWindowEvent('HEALTHCARE', '10.0.0.5', 'ev-1');
    assert.ok(res.count >= 1);
    assert.ok(['redis_lua', 'offline_fallback'].includes(res.mode));
});
