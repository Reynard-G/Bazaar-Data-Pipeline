import { DurableObject } from "cloudflare:workers";
import { checksum, diff } from "../src/delta";
import { HYPIXEL, taxTimesOf, trim, type Book, type Election, type Feed } from "../src/feed";

interface Env {
  PRICES: DurableObjectNamespace<Prices>;
}
interface Tax {
  times: number;
  checked: number;
}
/** The newest prices, and the changes that led to them, oldest first. */
interface Kept {
  taken: number;
  /** JSON, ready to send. As strings these cost far less CPU to store than as objects. */
  feed: string;
  checksum: number;
  steps: { from: number; json: string }[];
}
const KEPT = "prices";
/** 3 minutes of books. A page further behind gets everything again, which 9 steps cost more than half of. */
const STEPS_KEPT = 9;
/** Hypixel publishes every 20 seconds. */
const NEW_AFTER = 21_000, RETRY_AFTER = 5_000, TOO_OLD = 60_000, TAX_CHECK = 10 * 60_000;

/** Null when there is nothing to compare with, such as prices stored by a version with other columns. */
function stepFrom(kept: Kept | null, feed: Feed) {
  try {
    return kept && diff(JSON.parse(kept.feed), feed);
  } catch {
    return null;
  }
}
const gzip = (text: string) => new Response(new Response(text).body!.pipeThrough(new CompressionStream("gzip"))).arrayBuffer();

async function ask<Answer>(path: string): Promise<Answer> {
  const answer = await fetch(HYPIXEL + path, { headers: { "user-agent": "flip-planner" }, signal: AbortSignal.timeout(5000) });
  if (!answer.ok) throw new Error(`Hypixel answered ${answer.status}`);
  return answer.json();
}

/** The one copy of current prices. Everyone waiting shares a single request to Hypixel, and nothing runs without visitors. */
export class Prices extends DurableObject<Env> {
  /** Read back from storage, because the object forgets everything else after 10 idle seconds. */
  private kept: Kept | null = null;
  private readonly loaded = this.ctx.storage.get<Kept>(KEPT).then((kept) => (this.kept = kept ?? null));
  /** Answers already compressed, by the `since` they serve. 0 is everything. */
  private zipped = new Map<number, Promise<ArrayBuffer>>();
  /** When the last request that brought nothing new was sent. */
  private tried = 0;
  private failed = false;
  private pending: Promise<void> | null = null;

  private get taken() {
    return this.kept?.taken ?? 0;
  }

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
      const feed = trim(book, taxTimes), text = JSON.stringify(feed), step = stepFrom(this.kept, feed);
      const steps = step ? [...this.kept!.steps, { from: step.from, json: JSON.stringify(step) }].slice(-STEPS_KEPT) : [];
      this.kept = { taken: feed.taken, feed: text, checksum: checksum(text), steps };
      this.zipped.clear();
      this.tried = 0;
      await this.ctx.storage.put<Kept>(KEPT, this.kept);
    } catch (error) {
      this.failed = true;
      console.warn("Couldn't refresh prices.", String(error));
    }
  }
  /** Only what changed for a page that says which prices it has, and everything for any other. */
  private answer({ taken, feed, checksum, steps }: Kept, since: number) {
    const from = since === taken ? steps.length : steps.findIndex((step) => step.from === since);
    const key = from < 0 ? 0 : since;
    let body = this.zipped.get(key);
    if (!body) this.zipped.set(key, (body = gzip(from < 0 ? feed : `{"steps":[${steps.slice(from).map((step) => step.json).join(",")}],"checksum":${checksum}}`)));
    return body;
  }
  override async fetch(request: Request) {
    await this.loaded;
    const now = Date.now();
    if (now - this.taken > NEW_AFTER && (this.pending || now - this.tried > RETRY_AFTER)) {
      this.pending ??= this.refresh().finally(() => (this.pending = null));
      await this.pending;
    }
    // An error sends the page to its backup, so old prices only count while Hypixel itself has nothing newer.
    if (!this.kept || (this.failed && Date.now() - this.taken > TOO_OLD)) return new Response("No prices", { status: 503 });
    const body = await this.answer(this.kept, Number(new URL(request.url).searchParams.get("since")));
    const headers = { "content-type": "application/json", "content-encoding": "gzip", "cache-control": "no-store", "x-now": String(Date.now()) };
    return new Response(body, { encodeBody: "manual", headers });
  }
}

/** Files in dist are served before this runs, without counting toward the daily limit. */
export default {
  fetch(request, env) {
    const { pathname, search } = new URL(request.url);
    if (request.method !== "GET" || pathname !== "/live" || !/^(\?since=\d{13})?$/.test(search)) return new Response("Not found", { status: 404 });
    return env.PRICES.get(env.PRICES.idFromName("only")).fetch(request);
  },
} satisfies ExportedHandler<Env>;
