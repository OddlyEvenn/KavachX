import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateFeaturePayload, mapRawLabel } from '../src/utils/featureContract.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const fixtures = JSON.parse(
    fs.readFileSync(path.resolve(__dirname, '../../contracts/golden_fixtures.json'), 'utf8')
);

test('Node Feature Contract Parity: valid network events pass', () => {
    for (const tc of fixtures.valid_network_events) {
        const res = validateFeaturePayload(tc.payload, 'network');
        assert.equal(res.valid, tc.expected_valid, `Failed fixture: ${tc.name}`);
    }
});

test('Node Feature Contract Parity: invalid network events rejected with expected errorType', () => {
    for (const tc of fixtures.invalid_network_events) {
        const res = validateFeaturePayload(tc.payload, 'network');
        assert.equal(res.valid, tc.expected_valid, `Should fail fixture: ${tc.name}`);
        assert.equal(res.errorType, tc.expected_error_type, `Error type mismatch for: ${tc.name}`);
    }
});

test('Node Label Map Parity: raw labels map to canonical family and binary target', () => {
    for (const tc of fixtures.label_parity_cases) {
        const mapped = mapRawLabel(tc.dataset, tc.raw);
        assert.equal(mapped.family, tc.expected_family);
        assert.equal(mapped.binary, tc.expected_binary);
    }
});
