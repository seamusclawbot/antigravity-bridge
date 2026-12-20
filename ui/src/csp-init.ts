// Configure Zod before ext-apps loads it. Even a caught eval probe violates CSP.
const scope = globalThis as typeof globalThis & { __zod_globalConfig?: Record<string, unknown> };
scope.__zod_globalConfig = { ...(scope.__zod_globalConfig ?? {}), jitless: true };
