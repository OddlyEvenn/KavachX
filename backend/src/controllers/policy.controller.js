import {
  evaluateContainmentPolicy,
  getSectorPolicies,
} from '../services/policyEngine.service.js';

export const listPolicies = (_req, res) => {
  res.json(getSectorPolicies());
};

export const simulatePolicyDecision = (req, res) => {
  const result = evaluateContainmentPolicy(req.body || {});
  res.json(result);
};
