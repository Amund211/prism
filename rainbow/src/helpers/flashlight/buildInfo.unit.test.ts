import { describe, expect, test } from "vitest";

import { buildInfoFrom, clientTimeFrom } from "./buildInfo.ts";

// Shared with flashlight/internal/clientbuild tests
const KEY = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=";
const RAINBOW_PREFIX = "rainbow.1.1766000000.";

describe(buildInfoFrom, () => {
    test.each([
        [undefined, undefined],
        ["", undefined],
        ["abc.def", "abc.def"],
    ])("%s -> %s", (value, expected) => {
        expect(buildInfoFrom(value)).toBe(expected);
    });
});

describe(clientTimeFrom, () => {
    test("signs the timestamp", async () => {
        await expect(clientTimeFrom(KEY, "prism:1", 1_766_000_000_700)).resolves.toBe(
            "prism.1.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0",
        );
    });

    test("uses the key id", async () => {
        const value = await clientTimeFrom(KEY, "rainbow:1", 1_766_000_000_000);

        expect(value?.startsWith(RAINBOW_PREFIX)).toBe(true);
    });

    test.each([
        [undefined, "prism:1"],
        [KEY, undefined],
        ["", "prism:1"],
        ["not base64!", "prism:1"],
        [KEY, "prism"],
        [KEY, ":1"],
        [KEY, "prism:"],
        [KEY, "pri.sm:1"],
        [KEY, "prism:1:2"],
    ])("%s, %s -> undefined", async (key, keyId) => {
        await expect(
            clientTimeFrom(key, keyId, 1_766_000_000_000),
        ).resolves.toBeUndefined();
    });
});
