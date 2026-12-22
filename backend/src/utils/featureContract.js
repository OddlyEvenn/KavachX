import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CONTRACTS_DIR = path.resolve(__dirname, '../../../contracts');

const featureContract = JSON.parse(
    fs.readFileSync(path.join(CONTRACTS_DIR, 'feature_contract.json'), 'utf8')
);
const labelMap = JSON.parse(
    fs.readFileSync(path.join(CONTRACTS_DIR, 'label_map.json'), 'utf8')
);

/**
 * Validates an incoming telemetry payload against the canonical feature contract track.
 * Mirrors ML/kavachx_ml/contracts.py for train/serve parity.
 */
export function validateFeaturePayload(payload, track = 'network') {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
        return { valid: false, errorType: 'invalid_type', message: 'Payload must be an object' };
    }

    const trackSpec = featureContract.tracks?.[track];
    if (!trackSpec) {
        return { valid: false, errorType: 'invalid_track', message: `Unknown track: ${track}` };
    }

    const missingRequired = [];
    const normalized = {};

    for (const feat of trackSpec.features) {
        const rawVal = payload[feat.name];
        if (rawVal === undefined || rawVal === null) {
            if (feat.required) {
                missingRequired.push(feat.name);
            }
            continue;
        }

        if (typeof rawVal === 'boolean' || typeof rawVal === 'string' || typeof rawVal === 'object') {
            return {
                valid: false,
                errorType: 'invalid_type',
                message: `Feature '${feat.name}' must be a finite number`,
            };
        }

        const num = Number(rawVal);
        if (!Number.isFinite(num)) {
            return {
                valid: false,
                errorType: 'invalid_type',
                message: `Feature '${feat.name}' must be finite`,
            };
        }

        if (feat.min !== undefined && num < feat.min) {
            return {
                valid: false,
                errorType: 'out_of_bounds',
                message: `Feature '${feat.name}' (${num}) < min (${feat.min})`,
            };
        }
        if (feat.max !== undefined && num > feat.max) {
            return {
                valid: false,
                errorType: 'out_of_bounds',
                message: `Feature '${feat.name}' (${num}) > max (${feat.max})`,
            };
        }

        normalized[feat.name] = feat.type === 'int64' ? Math.trunc(num) : num;
    }

    if (missingRequired.length > 0) {
        return {
            valid: false,
            errorType: 'missing_required',
            missingRequired,
            message: `Missing required features: ${missingRequired.join(', ')}`,
        };
    }

    return { valid: true, normalized };
}

export function mapRawLabel(dataset, rawLabel) {
    const dsMap = labelMap.datasets?.[dataset]?.raw_to_canonical || {};
    const family = dsMap[rawLabel] || 'Unsupported';
    const binary = labelMap.binary_map?.[family] ?? 1;
    return { rawLabel, family, binary };
}

export { featureContract, labelMap };
