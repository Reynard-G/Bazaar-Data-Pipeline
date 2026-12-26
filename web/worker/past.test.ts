import { beforeEach, expect, test, vi } from "vitest";
import { past, type PastEnv } from "./past";

const NOW = 1.8e12, URL_OF_PAST = "https://planner.test/past", UPLOADER = "nightly@project.test";
const SIGNING = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) };
const [google, stranger] = await Promise.all([1, 2].map(() => crypto.subtle.generateKey(SIGNING, true, ["sign", "verify"]) as Promise<CryptoKeyPair>));
const encode = (part: Uint8Array) => btoa(String.fromCharCode(...part)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const json = (part: object) => encode(new TextEncoder().encode(JSON.stringify(part)));
const claims = { iss: "https://accounts.google.com", aud: URL_OF_PAST, email: UPLOADER, email_verified: true, exp: NOW / 1000 + 3600 };
async function token(changed = {}, signer = google!, head = { alg: "RS256", kid: "one" }) {
  const signed = `${json(head)}.${json({ ...claims, ...changed })}`;
  return `${signed}.${encode(new Uint8Array(await crypto.subtle.sign(SIGNING, signer.privateKey, new TextEncoder().encode(signed))))}`;
}

let kept: { value: ArrayBuffer; metadata: { day: string } } | null = null;
const PAST = {
  getWithMetadata: async () => ({ value: kept && new Response(kept.value).body, metadata: kept?.metadata ?? null }),
  put: async (_: string, value: ArrayBuffer, { metadata }: { metadata: { day: string } }) => void (kept = { value, metadata }),
};
const env = { PAST, UPLOADER } as unknown as PastEnv;
beforeEach(() => {
  kept = null;
  vi.useFakeTimers({ now: NOW });
  vi.stubGlobal("fetch", async () => Response.json({ keys: [{ ...(await crypto.subtle.exportKey("jwk", google!.publicKey)), kid: "one" }] }));
});
async function upload(day: string, file: string, signedIn: string, length = file.length) {
  const answer = await past(new Request(`${URL_OF_PAST}?day=${day}`, { method: "PUT", body: file, headers: { authorization: `Bearer ${signedIn}`, "content-length": String(length) } }), env);
  return [answer.status, await answer.text()];
}
const read = (etag = "") => past(new Request(URL_OF_PAST, { headers: { "if-none-match": etag } }), env);

test("the nightly job replaces past prices, and an older day never replaces a newer one", async () => {
  expect((await read()).status).toBe(404);
  expect(await upload("2026-12-25", "first", await token())).toEqual([200, "Saved 2026-12-25"]);
  expect(await upload("2026-12-26", "second", await token())).toEqual([200, "Saved 2026-12-26"]);
  expect(await upload("2026-12-20", "older", await token())).toEqual([200, "Kept 2026-12-26"]);
  const answer = await read();
  expect([await answer.text(), answer.headers.get("content-encoding")]).toEqual(["second", "gzip"]);
});

test("a browser that already has the newest day downloads nothing", async () => {
  await upload("2026-12-25", "first", await token());
  const etag = (await read()).headers.get("etag")!;
  // Cloudflare may mark it as weak on the way.
  expect(await Promise.all([etag, `W/${etag}`, '"2026-12-24"'].map(async (known) => (await read(known)).status))).toEqual([304, 304, 200]);
});

test("nobody else can replace them", async () => {
  const forged = await Promise.all([
    "", "a.b.c", token({}, stranger), token({ email: "someone@project.test" }), token({ aud: "https://elsewhere.test" }), token({ exp: NOW / 1000 - 1 }),
    token({ email_verified: false }), token({ iss: "https://elsewhere.test" }), token({}, google, { alg: "none", kid: "one" }), token({}, google, { alg: "RS256", kid: "other" }),
  ]);
  for (const signedIn of forged) expect(await upload("2026-12-25", "forged", signedIn)).toEqual([403, "Not allowed"]);
  expect(await upload("tomorrow", "bad", await token())).toEqual([400, "Bad file"]);
  expect(await upload("2026-12-25", "huge", await token(), 6_000_000)).toEqual([400, "Bad file"]);
  expect(kept).toBeNull();
});
