import assert from 'node:assert/strict';
import test from 'node:test';
import {
  evaluateContainmentPolicy,
  getSectorPolicies,
  isShadowMode,
} from '../src/services/policyEngine.service.js';

test('shadow mode is enabled by default', () => {
  delete process.env.CONTAINMENT_SHADOW_MODE;
  assert.equal(isShadowMode(), true);
  const policies = getSectorPolicies();
  assert.equal(policies.shadowMode, true);
  assert.ok(policies.sectors.HEALTHCARE);
  assert.ok(policies.sectors.AGRICULTURE);
  assert.ok(policies.sectors.URBAN);
});

test('critical healthcare asset is never blocked', () => {
  const res = evaluateContainmentPolicy({
    sector: 'HEALTHCARE',
    assetCriticality: 'CRITICAL',
    assetId: 'icu-pump-01',
    severity: 'HIGH',
  });
  assert.equal(res.decision, 'ALERT_ONLY');
  assert.equal(res.executed, false);
});

test('allowlisted IP returns NO_OP_ALLOWLISTED', () => {
  const res = evaluateContainmentPolicy({
    sector: 'URBAN',
    assetCriticality: 'MEDIUM',
    srcIp: '127.0.0.1',
    severity: 'HIGH',
  });
  assert.equal(res.decision, 'NO_OP_ALLOWLISTED');
  assert.equal(res.executed, false);
});

test('conformal uncertainty routes to UNCERTAIN_REVIEW', () => {
  const res = evaluateContainmentPolicy({
    sector: 'AGRICULTURE',
    assetCriticality: 'MEDIUM',
    conformalUncertain: true,
    severity: 'HIGH',
  });
  assert.equal(res.decision, 'UNCERTAIN_REVIEW');
  assert.equal(res.executed, false);
});

test('blast radius guardrail escalates when limit exceeded', () => {
  const res = evaluateContainmentPolicy({
    sector: 'HEALTHCARE',
    assetCriticality: 'MEDIUM',
    impactedAssetCount: 5,
    severity: 'HIGH',
  });
  assert.equal(res.decision, 'ESCALATE_BLAST_RADIUS');
  assert.equal(res.requiresHumanApproval, true);
  assert.equal(res.executed, false);
});

test('medium asset logs SHADOW_ action by default', () => {
  const res = evaluateContainmentPolicy({
    sector: 'URBAN',
    assetCriticality: 'MEDIUM',
    assetId: 'edge-gw-04',
    severity: 'HIGH',
    impactedAssetCount: 1,
  });
  assert.equal(res.decision, 'SHADOW_RATE_LIMIT');
  assert.equal(res.shadowMode, true);
  assert.equal(res.executed, false);
  assert.equal(res.ttlSec, 300);
});
