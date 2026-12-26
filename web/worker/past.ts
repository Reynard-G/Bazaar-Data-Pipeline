import { isSignedIn } from "./google";

export interface PastEnv {
  PAST: KVNamespace;
  /** The Google account of the nightly job, the only one that may replace past prices. */
  UPLOADER: string;
}
const KEY = "daily", LARGEST = 5_000_000;

/** Past prices, compressed, named by their last day so a browser that has them downloads nothing. */
async function send(request: Request, env: PastEnv) {
  const { value, metadata } = await env.PAST.getWithMetadata<{ day: string }>(KEY, "stream");
  if (!value || !metadata) return new Response("Not found", { status: 404 });
  const headers = { "content-type": "application/json", "cache-control": "no-cache", etag: `"${metadata.day}"` };
  if (request.headers.get("if-none-match")?.includes(headers.etag)) {
    await value.cancel();
    return new Response(null, { status: 304, headers });
  }
  return new Response(value, { encodeBody: "manual", headers: { ...headers, "content-encoding": "gzip" } });
}
async function replace(request: Request, env: PastEnv) {
  const { origin, pathname, searchParams } = new URL(request.url), day = searchParams.get("day") ?? "";
  const token = request.headers.get("authorization")?.replace("Bearer ", "") ?? "";
  if (!(await isSignedIn(token, env.UPLOADER, origin + pathname))) return new Response("Not allowed", { status: 403 });
  if (!/^\d{4}-\d\d-\d\d$/.test(day) || !(Number(request.headers.get("content-length")) <= LARGEST)) return new Response("Bad file", { status: 400 });
  const { metadata } = await env.PAST.getWithMetadata<{ day: string }>(KEY, "stream");
  // Rebuilding an old day must not take newer prices away.
  if (metadata && metadata.day > day) return new Response(`Kept ${metadata.day}`);
  await env.PAST.put(KEY, await request.arrayBuffer(), { metadata: { day } });
  return new Response(`Saved ${day}`);
}
export function past(request: Request, env: PastEnv) {
  if (request.method === "GET") return send(request, env);
  if (request.method === "PUT") return replace(request, env);
  return new Response("Not found", { status: 404 });
}
