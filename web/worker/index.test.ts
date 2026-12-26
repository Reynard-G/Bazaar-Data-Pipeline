import { beforeEach, expect, test, vi } from "vitest";
import { patch, type Changes } from "../src/delta";
import type { Feed } from "../src/feed";

vi.mock("cloudflare:workers", () => ({ DurableObject: class { constructor(readonly ctx: unknown, readonly env: unknown) {} } }));
const { default: worker, Prices } = await import("./index");
type Prices = InstanceType<typeof Prices>;

const START = 1.8e12, stored = new Map<string, unknown>();
/** One browser's end. Cloudflare keeps these connected while the object sleeps, so they outlive it here too. */
class Page {
  frames: (string | ArrayBuffer)[] = [];
  closed = 0;
  constructor(readonly visitor = "") {}
  send(frame: string | ArrayBuffer) {
    if (this.closed) throw new TypeError("Can't call WebSocket send() after close().");
    this.frames.push(frame);
  }
  close(code: number) {
    this.closed ||= code;
  }
  get prices() {
    return Promise.all(this.frames.filter((frame) => typeof frame !== "string").map(async (frame): Promise<Feed | Changes> => JSON.parse(await new Response(new Response(frame).body!.pipeThrough(new DecompressionStream("gzip"))).text())));
  }
  /** The prices this page ends up with, from everything it was sent. */
  async holds(held?: Feed) {
    for (const reply of await this.prices) held = "steps" in reply ? patch(held!, reply) : reply;
    return held!;
  }
}
let pages: Page[] = [], alarm: number | null = null;
const RealResponse = Response;
let published = START, status = 200, perk = "Marauder", asked: string[] = [];
const level = [{ pricePerUnit: 100, amount: 5 }];
beforeEach(() => {
  [published, status, perk, asked] = [START, 200, "Marauder", []];
  stored.clear();
  [pages, alarm] = [[], null];
  vi.useFakeTimers({ now: START + 2000 });
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("WebSocketPair", class { 0 = {}; 1 = new Page(); });
  // Node refuses the status Cloudflare uses for an accepted connection.
  vi.stubGlobal("Response", class extends RealResponse { constructor(body?: BodyInit | null, init?: ResponseInit) { super(body, init?.status === 101 ? { status: 200, headers: { accepted: "yes" } } : init); } });
  vi.stubGlobal("fetch", async (url: string) => {
    asked.push(url.split("/").at(-1)!);
    await new Promise((done) => setTimeout(done, 100));
    if (url.endsWith("election")) return Response.json({ mayor: { perks: [{ name: perk }] } }, { status });
    return Response.json({ lastUpdated: published, products: { COAL: { sell_summary: level, buy_summary: level, quick_status: { sellMovingWeek: 168, buyMovingWeek: 168 } } } }, { status });
  });
});
const storage = {
  get: async (key: string) => stored.get(key),
  put: async (key: string, value: unknown) => void stored.set(key, value),
  getAlarm: async () => alarm,
  setAlarm: async (at: number) => void (alarm = at),
};
const open = (visitor?: string) => pages.filter((page) => !page.closed && (visitor === undefined || page.visitor === visitor));
/** A new object, as after 10 idle seconds. Open pages stay connected to it. */
const wake = () => new Prices({ storage, getWebSockets: open, acceptWebSocket: (page: Page, [visitor]: string[]) => pages.push(Object.assign(page, { visitor })) } as never, { MOST_PER_VISITOR: 3 } as never);
const request = (since?: number, visitor = "203.0.113.7") => new Request(`https://planner.test/live${since === undefined ? "" : `?since=${since}`}`, { headers: { "cf-connecting-ip": visitor } });
async function settle<Result>(work: Promise<Result>) {
  await vi.advanceTimersByTimeAsync(200);
  return work;
}
/** The page it opened, or the status it was refused with. */
async function join(prices: Prices, since?: number, visitor?: string) {
  const answer = await settle(prices.fetch(request(since, visitor)));
  return answer.headers.has("accepted") ? pages.at(-1)! : answer.status;
}
const joined = async (...from: Parameters<typeof join>) => (await join(...from)) as Page;
/** Runs the next alarm on a newly woken object, as Cloudflare does between books. */
async function nextRound() {
  vi.setSystemTime(Math.max(alarm!, Date.now()));
  alarm = null;
  await settle(wake().alarm());
}
const publish = () => (published += 20_000);
const books = () => asked.filter((name) => name === "bazaar").length;

test("a crowd shares one request to Hypixel, and each page gets the time and every price", async () => {
  const prices = wake();
  await settle(Promise.all(Array.from({ length: 200 }, (_, n) => prices.fetch(request(undefined, `203.0.113.${n}`)))));
  expect([pages.length, books()]).toEqual([200, 1]);
  expect(Number(pages[0]!.frames[0])).toBeGreaterThan(START);
  for (const page of pages) expect((await page.holds()).ids).toEqual(["COAL"]);
});

test("every open page is sent each new book soon after Hypixel publishes it, as changes only", async () => {
  await join(wake());
  await joined(wake(), undefined, "198.51.100.1");
  for (let round = 0; round < 3; round++) {
    publish();
    await nextRound();
    expect(Date.now() - published).toBeLessThan(3000);
  }
  expect(books()).toBe(4);
  for (const page of pages) {
    expect((await page.prices).map((reply) => "steps" in reply)).toEqual([false, true, true, true]);
    expect((await page.holds()).taken).toBe(published);
  }
});

test("no timer is left running after a round, which would keep the object awake", async () => {
  // The pretend clock doesn't see these, and they can't be cancelled.
  const uncancellable = vi.spyOn(AbortSignal, "timeout");
  await join(wake());
  publish();
  await nextRound();
  expect([vi.getTimerCount(), uncancellable.mock.calls.length]).toEqual([0, 0]);
});

test("nothing runs once the last page has left", async () => {
  const page = await joined(wake());
  page.close(1001);
  await nextRound();
  expect([alarm, books()]).toEqual([null, 1]);
});

test("while Hypixel has nothing newer, it is asked less and less, and pages still hear every round", async () => {
  const page = await joined(wake());
  let rounds = 0;
  for (; Date.now() < START + 3600_000; rounds++) {
    const before = Date.now();
    await nextRound();
    // Pages take 75 silent seconds as a lost connection.
    expect(Date.now() - before).toBeLessThan(62_000);
  }
  expect(rounds).toBeLessThan(80);
  expect(page.frames.filter((frame) => typeof frame === "string")).toHaveLength(rounds + 1);
  expect(await page.prices).toHaveLength(1);
});

test("sends pages to their backup once prices are a minute old because Hypixel can't be reached", async () => {
  const page = await joined(wake());
  status = 403;
  await nextRound();
  expect(page.closed).toBe(0);
  while (alarm) await nextRound();
  expect([page.closed, Date.now() - START < 90_000]).toEqual([1013, true]);
  expect(await join(wake())).toBe(503);
  status = 200;
  published = Date.now();
  expect((await (await joined(wake())).holds()).taken).toBe(published);
  expect(alarm).not.toBeNull();
});

test("the tax is checked every 10 minutes, and survives the object being put to sleep", async () => {
  perk = "QUAD TAXES!!!";
  const page = await joined(wake());
  publish();
  await nextRound();
  expect((await page.holds()).taxTimes).toBe(4);
  expect(asked.filter((name) => name === "election")).toHaveLength(1);
  perk = "Marauder";
  published += 11 * 60_000;
  vi.setSystemTime(published);
  await nextRound();
  expect((await page.holds()).taxTimes).toBe(1);
});

test("a page that comes back gets only what it missed, or everything after too long", async () => {
  const stays = await joined(wake()), first = await stays.holds();
  const back = (since: number) => joined(wake(), since, "198.51.100.1").then((page) => (page.close(1001), page));
  expect(await (await back(first.taken)).prices).toEqual([]);
  for (let book = 0; book < 3; book++) (publish(), await nextRound());
  const [caughtUp] = await (await back(first.taken)).prices;
  expect("steps" in caughtUp! && caughtUp.steps.length).toBe(3);
  expect(patch(first, caughtUp as Changes)).toEqual(await stays.holds());
  for (let book = 0; book < 7; book++) (publish(), await nextRound());
  expect(await (await back(first.taken)).holds()).toEqual(await stays.holds());
  expect(await (await back(START + 999_000)).holds()).toEqual(await stays.holds());
});

test("a page that joins while a new book arrives is sent it once", async () => {
  await join(wake());
  publish();
  vi.setSystemTime(alarm!);
  alarm = null;
  const prices = wake();
  await settle(Promise.all([prices.alarm(), prices.fetch(request(undefined, "198.51.100.1")), prices.fetch(request(START, "198.51.100.2"))]));
  expect(pages).toHaveLength(3);
  for (const page of pages.slice(1)) expect(await page.prices).toHaveLength(1);
});

test("one visitor can't hold more than a few connections, and others still get in", async () => {
  const prices = wake();
  const same = [1, 2, 3, 4].map((end) => `2001:db8:1:2:${end}::1`);
  const answers = [];
  for (const visitor of same) answers.push(await join(prices, undefined, visitor));
  expect(answers.map((answer) => answer instanceof Page)).toEqual([true, true, true, false]);
  expect(answers[3]).toBe(429);
  expect(await join(prices, undefined, "2001:db8:1:3::1")).toBeInstanceOf(Page);
  pages[0]!.close(1001);
  expect(await join(prices, undefined, same[3])).toBeInstanceOf(Page);
});

test("a page that sends anything is cut off", async () => {
  const page = await joined(wake());
  wake().webSocketMessage(page as never);
  expect(page.closed).toBe(1008);
});

test("only connections from our own page get through", async () => {
  const reached = vi.fn(async () => new Response("prices")), env = { PRICES: { idFromName: () => "only", get: () => ({ fetch: reached }) } };
  const ask = async (path: string, headers: Record<string, string> = {}) => {
    const asking = { method: "GET", url: `https://planner.test${path}`, headers: new Headers({ upgrade: "websocket", origin: "https://planner.test", ...headers }) };
    return (await worker.fetch!(asking as never, env as never, {} as never)).status;
  };
  expect(await Promise.all([ask("/live?item=COAL"), ask("/live?since=COAL"), ask("/live?since=1&item=COAL"), ask("/other"), ask("/live", { upgrade: "" }), ask("/live", { origin: "https://elsewhere.test" }), ask("/live", { origin: "" })])).toEqual([404, 404, 404, 404, 404, 404, 404]);
  expect(reached).not.toHaveBeenCalled();
  expect(await Promise.all([ask("/live"), ask("/live?since=1800000000000")])).toEqual([200, 200]);
});

test("prices stored by a version with other columns don't get in the way", async () => {
  const page = await joined(wake());
  const kept = stored.get("prices") as { feed: string }, { bids: _, ...older } = JSON.parse(kept.feed);
  stored.set("prices", { ...kept, feed: JSON.stringify(older) });
  publish();
  await nextRound();
  expect((await page.holds()).taken).toBe(published);
});
