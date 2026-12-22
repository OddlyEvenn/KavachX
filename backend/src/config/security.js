/**
 * Security configuration and startup validation.
 * Fails fast if JWT_SECRET is missing or weak; never falls back to a hardcoded secret.
 */
export const MIN_JWT_SECRET_LENGTH = 32;

export function getJwtSecret() {
    const secret = process.env.JWT_SECRET;
    if (!secret || secret.length < MIN_JWT_SECRET_LENGTH) {
        throw new Error(
            `FATAL: JWT_SECRET must be set and at least ${MIN_JWT_SECRET_LENGTH} characters long.`
        );
    }
    return secret;
}

export function validateSecurityConfig() {
    getJwtSecret();
}
