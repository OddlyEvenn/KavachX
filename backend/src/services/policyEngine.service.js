const SECTOR_POLICIES = {
  HEALTHCARE: {
    sector: 'HEALTHCARE',
    defaultAction: 'RATE_LIMIT',
    criticalAssetAction: 'ALERT_ONLY',
    ttlSec: 300,
    maxBlastRadiusAssets: 2,
    requiresHumanApproval: true,
    notes: 'Never block clinical telemetry, ICU, or life-support devices.',
  },
  AGRICULTURE: {
    sector: 'AGRICULTURE',
    defaultAction: 'QUARANTINE_SUBNET',
    criticalAssetAction: 'ALERT_ONLY',
    ttlSec: 600,
    maxBlastRadiusAssets: 5,
    requiresHumanApproval: true,
    notes: 'Never interrupt physical irrigation, greenhouse, or pump actuators.',
  },
  URBAN: {
    sector: 'URBAN',
    defaultAction: 'RATE_LIMIT',
    criticalAssetAction: 'ALERT_ONLY',
    ttlSec: 300,
    maxBlastRadiusAssets: 3,
    requiresHumanApproval: true,
    notes: 'Protect traffic, power grid, and water telemetry continuity.',
  },
};

const DEFAULT_ALLOWLIST = new Set(['127.0.0.1', '::1', 'localhost']);

export const isShadowMode = () => process.env.CONTAINMENT_SHADOW_MODE !== 'false';

export const getSectorPolicies = () => ({
  shadowMode: isShadowMode(),
  sectors: SECTOR_POLICIES,
});

export const evaluateContainmentPolicy = ({
  sector = 'URBAN',
  assetCriticality = 'MEDIUM',
  assetId = 'unknown-asset',
  srcIp = '',
  severity = 'MEDIUM',
  conformalUncertain = false,
  impactedAssetCount = 1,
  allowlist = [],
} = {}) => {
  const normalizedSector = String(sector || 'URBAN').toUpperCase();
  const policy = SECTOR_POLICIES[normalizedSector] || SECTOR_POLICIES.URBAN;
  const criticality = String(assetCriticality || 'MEDIUM').toUpperCase();
  const shadowMode = isShadowMode();

  const mergedAllowlist = new Set([
    ...DEFAULT_ALLOWLIST,
    ...allowlist.map((v) => String(v).trim()),
  ]);

  if (mergedAllowlist.has(String(assetId)) || (srcIp && mergedAllowlist.has(String(srcIp)))) {
    return {
      decision: 'NO_OP_ALLOWLISTED',
      executed: false,
      shadowMode,
      requiresHumanApproval: false,
      sector: policy.sector,
      assetCriticality: criticality,
      ttlSec: 0,
      reason: 'Asset or source IP is on the protected allowlist.',
    };
  }

  if (conformalUncertain) {
    return {
      decision: 'UNCERTAIN_REVIEW',
      executed: false,
      shadowMode,
      requiresHumanApproval: true,
      sector: policy.sector,
      assetCriticality: criticality,
      ttlSec: 0,
      reason: 'Conformal prediction set is uncertain; routed to analyst review.',
    };
  }

  if (criticality === 'CRITICAL') {
    return {
      decision: policy.criticalAssetAction,
      executed: false,
      shadowMode,
      requiresHumanApproval: true,
      sector: policy.sector,
      assetCriticality: criticality,
      ttlSec: 0,
      reason: policy.notes,
    };
  }

  if (Number(impactedAssetCount) > policy.maxBlastRadiusAssets) {
    return {
      decision: 'ESCALATE_BLAST_RADIUS',
      executed: false,
      shadowMode,
      requiresHumanApproval: true,
      sector: policy.sector,
      assetCriticality: criticality,
      ttlSec: 0,
      reason: `Impacted assets (${impactedAssetCount}) exceed sector blast-radius limit (${policy.maxBlastRadiusAssets}).`,
    };
  }

  const proposedAction =
    String(severity).toUpperCase() === 'LOW' ? 'ALERT_ONLY' : policy.defaultAction;

  return {
    decision: shadowMode ? `SHADOW_${proposedAction}` : proposedAction,
    proposedAction,
    executed: !shadowMode && !policy.requiresHumanApproval && proposedAction !== 'ALERT_ONLY',
    shadowMode,
    requiresHumanApproval: policy.requiresHumanApproval,
    sector: policy.sector,
    assetCriticality: criticality,
    ttlSec: proposedAction === 'ALERT_ONLY' ? 0 : policy.ttlSec,
    reason: shadowMode
      ? 'Shadow mode enabled by default; containment action logged without enforcement.'
      : 'Policy evaluated; awaiting human approval before enforcement.',
  };
};
