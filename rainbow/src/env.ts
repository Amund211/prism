import { z } from "zod";

const envSchema = z.object({
    // NOTE: The flashlight API does **not** allow third-party access.
    //       Do not send any requests to any endpoints without explicit permission.
    //       Reach out on Discord for more information. https://discord.gg/k4FGUnEHYg
    VITE_FLASHLIGHT_URL: z.url(),
    VITE_SENTRY_DSN: z.url().optional(),
    VITE_CLIENT_BUILD: z.string().optional(),
    VITE_CLIENT_KEY: z.string().optional(),
    VITE_CLIENT_KEY_ID: z.string().optional(),
});

const parse = (source: unknown) => {
    const env = envSchema.safeParse(source);
    if (!env.success) {
        // For better error messages when developing
        throw new Error(`Failed to parse environment: ${env.error.message}`);
    }
    return env.data;
};

export const env = parse(import.meta.env);
