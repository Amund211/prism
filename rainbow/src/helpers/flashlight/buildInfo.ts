import { env } from "#env.ts";

// Optional build info sent to flashlight. Experimental and not in use yet.
// Deploys get the VITE_CLIENT_* values from CI; other builds don't, and then
// nothing is sent.

export const buildInfoFrom = (value: string | undefined): string | undefined =>
    value === undefined || value === "" ? undefined : value;

const keyCache = new Map<string, Promise<CryptoKey>>();

const importKey = async (key: string): Promise<CryptoKey> => {
    let cached = keyCache.get(key);
    if (cached === undefined) {
        const raw = Uint8Array.from(atob(key), (char) => char.codePointAt(0) ?? 0);
        if (raw.length === 0) {
            throw new Error("empty key");
        }
        cached = crypto.subtle.importKey(
            "raw",
            raw,
            { name: "HMAC", hash: "SHA-256" },
            false,
            ["sign"],
        );
        keyCache.set(key, cached);
    }
    return cached;
};

const base64Url = (bytes: Uint8Array): string =>
    btoa(String.fromCodePoint(...bytes))
        .replaceAll("+", "-")
        .replaceAll("/", "_")
        .replaceAll("=", "");

export const clientTimeFrom = async (
    key: string | undefined,
    keyId: string | undefined,
    nowMillis: number,
): Promise<string | undefined> => {
    if (key === undefined || keyId === undefined || keyId.includes(".")) {
        return undefined;
    }
    const parts = keyId.split(":");
    const [client, version] = parts;
    if (
        parts.length !== 2 ||
        client === undefined ||
        client === "" ||
        version === undefined ||
        version === ""
    ) {
        return undefined;
    }
    const timestamp = Math.floor(nowMillis / 1000).toString();
    try {
        const cryptoKey = await importKey(key);
        const mac = await crypto.subtle.sign(
            "HMAC",
            cryptoKey,
            new TextEncoder().encode(`t1:${keyId}:${timestamp}`),
        );
        return `${client}.${version}.${timestamp}.${base64Url(new Uint8Array(mac))}`;
    } catch {
        keyCache.delete(key);
        return undefined;
    }
};

export const getBuildInfoHeaders = async (): Promise<Record<string, string>> => {
    const headers: Record<string, string> = {};
    const buildInfo = buildInfoFrom(env.VITE_CLIENT_BUILD);
    if (buildInfo !== undefined) {
        headers["X-Client-Build"] = buildInfo;
    }
    const clientTime = await clientTimeFrom(
        env.VITE_CLIENT_KEY,
        env.VITE_CLIENT_KEY_ID,
        Date.now(),
    );
    if (clientTime !== undefined) {
        headers["X-Client-Time"] = clientTime;
    }
    return headers;
};
