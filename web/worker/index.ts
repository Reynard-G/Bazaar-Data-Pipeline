import { DurableObject } from "cloudflare:workers";
import { checksum, diff } from "../src/delta";
import { HYPIXEL, taxTimesOf, trim, type Book, type Election, type Feed } from "../src/feed";
import { past, type PastEnv } from "./past";

interface Env extends PastEnv {
  PRICES: DurableObjectNamespace<Prices>;
  MOST_PER_VISITOR: number;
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
/** Hypixel publishes every 20 seconds, and its new prices can be read about 2 seconds later. */
const NEW_AFTER = 22_000, RETRY_AFTER = 5_000, TOO_OLD = 60_000, TAX_CHECK = 10 * 60_000;
/** Close codes: try again later, and not allowed. */
const TRY_LATER = 1013, NOT_ALLOWED = 1008;

/** Null when there is nothing to compare with, such as prices stored by a version with other columns. */
function stepFrom(kept: Kept | null, feed: Feed) {
  try {
    return kept && diff(JSON.parse(kept.feed), feed);
  } catch {
    return null;
  }
}
const gzip = (text: string) => new Response(new Response(text).body!.pipeThrough(new CompressionStream("gzip"))).arrayBuffer();

/** An address, or for IPv6 the network it is in, because one visitor has a whole network of those. */
function visitorOf(request: Request) {
  const address = request.headers.get("cf-connecting-ip") ?? "unknown";
  return address.includes(":") ? address.split(":").slice(0, 4).join(":") : address;
}

async function ask<Answer>(path: string): Promise<Answer> {
  // AbortSignal.timeout would keep the object awake, and counting toward the daily limit, for all 5 seconds.
  const giveUp = new AbortController(), timer = setTimeout(() => giveUp.abort(), 5000);
  try {
    const answer = await fetch(HYPIXEL + path, { headers: { "user-agent": "flip-planner" }, signal: giveUp.signal });
    if (!answer.ok) throw new Error(`Hypixel answered ${answer.status}`);
    return await answer.json();
  } finally {
    clearTimeout(timer);
  }
}

/** The one copy of current prices, sent to every open page as it changes. Nothing runs without open pages. */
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
      const next: Kept = { taken: feed.taken, feed: text, checksum: checksum(text), steps }, since = this.taken;
      const zipped = new Map<number, Promise<ArrayBuffer>>(), news = await this.answer(next, since, zipped);
      // No waiting between these two, so a page that joins meanwhile gets this book once.
      [this.kept, this.zipped, this.tried] = [next, zipped, 0];
      this.sendAll(news);
      await this.ctx.storage.put<Kept>(KEPT, next);
    } catch (error) {
      this.failed = true;
      console.warn("Couldn't refresh prices.", String(error));
    }
  }
  /** Asks Hypixel when a new book is due. Everyone waiting shares one request. */
  private async update() {
    const now = Date.now();
    if (now - this.taken < NEW_AFTER || (!this.pending && now - this.tried < RETRY_AFTER)) return;
    this.pending ??= this.refresh().finally(() => (this.pending = null));
    await this.pending;
  }
  /** Old prices only count while Hypixel itself has nothing newer. Without prices, pages use their backup. */
  private get hasPrices() {
    return this.kept !== null && !(this.failed && Date.now() - this.taken > TOO_OLD);
  }
  /** Only what changed for a page that says which prices it has, and everything for any other. */
  private answer({ feed, checksum, steps }: Kept, since: number, zipped: Map<number, Promise<ArrayBuffer>>) {
    const from = steps.findIndex((step) => step.from === since), key = from < 0 ? 0 : since;
    let body = zipped.get(key);
    if (!body) zipped.set(key, (body = gzip(from < 0 ? feed : `{"steps":[${steps.slice(from).map((step) => step.json).join(",")}],"checksum":${checksum}}`)));
    return body;
  }
  private sendAll(message: string | ArrayBuffer) {
    for (const page of this.ctx.getWebSockets()) {
      try {
        page.send(message);
      } catch {
        // It left a moment ago.
      }
    }
  }
  /** Waits longer the older the prices are, from 5 seconds to a minute, for when Hypixel stops publishing. */
  private setNextRound() {
    const age = Date.now() - this.taken;
    return this.ctx.storage.setAlarm(age < NEW_AFTER ? this.taken + NEW_AFTER : Date.now() + Math.min(60_000, Math.max(RETRY_AFTER, age / 4)));
  }
  override async alarm() {
    await this.loaded;
    if (!this.ctx.getWebSockets().length) return;
    await this.update();
    if (!this.hasPrices) return this.ctx.getWebSockets().forEach((page) => page.close(TRY_LATER));
    // Also tells each page that its connection still works.
    this.sendAll(String(Date.now()));
    await this.setNextRound();
  }
  override async fetch(request: Request) {
    await this.loaded;
    await this.update();
    if (!this.hasPrices) return new Response("No prices", { status: 503 });
    const since = Number(new URL(request.url).searchParams.get("since")), visitor = visitorOf(request);
    let kept: Kept, prices: ArrayBuffer | null;
    do {
      kept = this.kept!;
      prices = since === kept.taken ? null : await this.answer(kept, since, this.zipped);
    } while (kept !== this.kept);
    if (this.ctx.getWebSockets(visitor).length >= this.env.MOST_PER_VISITOR) return new Response("Too many connections", { status: 429 });
    const { 0: theirs, 1: ours } = new WebSocketPair();
    this.ctx.acceptWebSocket(ours, [visitor]);
    ours.send(String(Date.now()));
    if (prices) ours.send(prices);
    if ((await this.ctx.storage.getAlarm()) === null) await this.setNextRound();
    return new Response(null, { status: 101, webSocket: theirs });
  }
  /** Pages have nothing to say, and each message they send counts toward the daily limit. */
  override webSocketMessage(page: WebSocket) {
    page.close(NOT_ALLOWED);
  }
}

/** Files in dist are served before this runs, without counting toward the daily limit. */
export default {
  async fetch(request, env) {
    const { pathname, search, host } = new URL(request.url), origin = request.headers.get("origin");
    if (pathname === "/past") return past(request, env);
    // Browsers always say which site is connecting, so other sites can't use up the daily limit with their visitors.
    const isOurs = request.headers.get("upgrade") === "websocket" && !!origin && URL.canParse(origin) && new URL(origin).host === host;
    if (!isOurs || pathname !== "/live" || !/^(\?since=\d{13})?$/.test(search)) return new Response("Not found", { status: 404 });
    return env.PRICES.get(env.PRICES.idFromName("only")).fetch(request);
  },
} satisfies ExportedHandler<Env>;
