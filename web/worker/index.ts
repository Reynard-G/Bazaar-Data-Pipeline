import { DurableObject } from "cloudflare:workers";
import { HYPIXEL, taxTimesOf, trim, type Book, type Election } from "../src/feed";

interface Env {
  PRICES: DurableObjectNamespace<Prices>;
}
interface Tax {
  times: number;
  checked: number;
}
/** Hypixel publishes every 20 seconds. */
const NEW_AFTER = 21_000, RETRY_AFTER = 5_000, TOO_OLD = 60_000, TAX_CHECK = 10 * 60_000;

async function ask<Answer>(path: string): Promise<Answer> {
  const answer = await fetch(HYPIXEL + path, { headers: { "user-agent": "flip-planner" }, signal: AbortSignal.timeout(5000) });
  if (!answer.ok) throw new Error(`Hypixel answered ${answer.status}`);
  return answer.json();
}

/** The one copy of current prices. Everyone waiting shares a single request to Hypixel, and nothing runs without visitors. */
export class Prices extends DurableObject<Env> {
  private body: ArrayBuffer | null = null;
  private taken = 0;
  /** When the last request that brought nothing new was sent. */
  private tried = 0;
  private failed = false;
  private pending: Promise<void> | null = null;

  /** Kept in storage, because the object forgets everything else after 10 idle seconds. */
  private async taxTimes() {
    const known = await this.ctx.storage.get<Tax>("tax");
    if (known && Date.now() - known.checked < TAX_CHECK) return known.times;
    try {
      const times = taxTimesOf(await ask<Election>("resources/skyblock/election"));
      await this.ctx.storage.put<Tax>("tax", { times, checked: Date.now() });
      return times;
    } catch (error) {
      console.warn("Couldn't read the mayor.", String(error));
      return known?.times ?? 1;
    }
  }
  private async refresh() {
    this.tried = Date.now();
    try {
      const [book, taxTimes] = await Promise.all([ask<Book>("skyblock/bazaar"), this.taxTimes()]);
      this.failed = false;
      if (book.lastUpdated <= this.taken) return;
      const zipped = new Response(JSON.stringify(trim(book, taxTimes))).body!.pipeThrough(new CompressionStream("gzip"));
      this.body = await new Response(zipped).arrayBuffer();
      this.taken = book.lastUpdated;
      this.tried = 0;
    } catch (error) {
      this.failed = true;
      console.warn("Couldn't refresh prices.", String(error));
    }
  }
  override async fetch() {
    const now = Date.now();
    if (now - this.taken > NEW_AFTER && (this.pending || now - this.tried > RETRY_AFTER)) {
      this.pending ??= this.refresh().finally(() => (this.pending = null));
      await this.pending;
    }
    // An error sends the page to its backup, so old prices only count while Hypixel itself has nothing newer.
    if (!this.body || (this.failed && Date.now() - this.taken > TOO_OLD)) return new Response("No prices", { status: 503 });
    const headers = { "content-type": "application/json", "content-encoding": "gzip", "cache-control": "no-store", "x-now": String(Date.now()) };
    return new Response(this.body, { encodeBody: "manual", headers });
  }
}

/** Files in dist are served before this runs, without counting toward the daily limit. */
export default {
  fetch(request, env) {
    const { pathname, search } = new URL(request.url);
    if (request.method !== "GET" || pathname !== "/live" || search) return new Response("Not found", { status: 404 });
    return env.PRICES.get(env.PRICES.idFromName("only")).fetch(request);
  },
} satisfies ExportedHandler<Env>;
