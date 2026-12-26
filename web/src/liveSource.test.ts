import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { checksum, diff } from "./delta";
import { asSent, zipped } from "./example";
import { toMarket, trim, type Book, type Daily } from "./feed";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { findItems, makePlan, taxed, type Market } from "./planner";
import "./testPage";

const example = { ...frozen, fills, taxTimes: 1 } as unknown as Market, { book, daily } = asSent(example);
const SECOND = 1000, MINUTE = 60 * SECOND, START = book.lastUpdated + 3 * SECOND, SERVER_AHEAD = 7 * MINUTE;
let up = { live: true, past: true, daily: true, hypixel: true }, published = book.lastUpdated, asked: string[] = [], hidden = false, onVisible = () => {};
/** The server's books by when they were published, the ones pages connected with, and whether its changes are spoiled. */
let books = new Map<number, Book>(), since: number[] = [], isSpoiled = false;
const bookAt = (time: number): Book => books.get(time) ?? { ...book, lastUpdated: time };
const feedAt = (time: number) => trim(bookAt(time), 1);
function changes(from: number) {
  const feed = feedAt(published);
  return { steps: [diff(feedAt(from), feed)!], checksum: checksum(JSON.stringify(feed)) + (isSpoiled ? 1 : 0) };
}
/** Stands in for the browser's connection, with our server at the other end. */
class Socket {
  static all: Socket[] = [];
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: (() => void) | null = null;
  isOpen = false;
  constructor(readonly url: URL) {
    Socket.all.push(this);
    const from = Number(url.searchParams.get("since"));
    since.push(from);
    setTimeout(() => {
      if (!up.live) return this.drop();
      this.isOpen = true;
      this.tell();
      if (from !== published) this.send(from ? changes(from) : feedAt(published));
    });
  }
  tell() {
    this.onmessage?.({ data: String(Date.now() + SERVER_AHEAD) });
  }
  async send(reply: object) {
    const data = await zipped(reply);
    this.onmessage?.({ data });
  }
  drop() {
    this.isOpen = false;
    this.onclose?.();
  }
  close() {
    this.isOpen = false;
  }
}
const connected = () => Socket.all.filter((socket) => socket.isOpen);
/** Hypixel publishes, and the server passes it on to open pages. */
async function publish(change: Partial<Book> = {}) {
  const before = published;
  published += 20 * SECOND;
  books.set(published, { ...book, ...change, lastUpdated: published });
  for (const socket of connected()) (socket.send(changes(before)), socket.tell());
  await pass(0);
}
const count = (name: string) => asked.filter((path) => path === name).length;

beforeEach(() => {
  vi.resetModules();
  [up, published, asked, hidden] = [{ live: true, past: true, daily: true, hypixel: true }, book.lastUpdated, [], false];
  [books, since, isSpoiled, Socket.all] = [new Map(), [], false, []];
  // This computer's clock is behind the server's.
  vi.useFakeTimers({ now: START - SERVER_AHEAD });
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("location", { href: "https://planner.test/" });
  vi.stubGlobal("WebSocket", Socket);
  vi.stubGlobal("document", { createElement: () => ({}), get hidden() { return hidden; }, addEventListener: (_: string, run: () => void) => (onVisible = run) });
  vi.stubGlobal("fetch", async (url: string) => {
    const name = url.split("/").at(-1)!.replace(".json", "");
    asked.push(name);
    if (name === "past") return up.past ? Response.json(daily satisfies Daily) : new Response("", { status: 404 });
    if (name === "daily") return up.daily ? Response.json(daily satisfies Daily) : new Response("", { status: 404 });
    if (!up.hypixel) throw new TypeError("Failed to fetch");
    return name === "election" ? Response.json({ mayor: { perks: [{ name: "QUAD TAXES!!!" }] } }) : Response.json({ ...book, lastUpdated: published });
  });
});
afterEach(() => void vi.useRealTimers());
async function open() {
  const planner = await import("./usePlanner"), { fetchPrices } = await import("./live");
  await Promise.all([planner.load(fetchPrices), pass(0)]);
  return { ...planner, ...planner.usePlanner(), fetchPrices };
}
const realTimeout = setTimeout;
/** Unpacking what the server sent takes real time, which the pretend clock doesn't cover. */
async function pass(time: number) {
  await vi.advanceTimersByTimeAsync(time);
  await new Promise((done) => realTimeout(done, 40));
  await vi.advanceTimersByTimeAsync(0);
}

test("live prices give the same plans as the example they came from", async () => {
  const page = await open(), trip = { coins: 1000, slots: 21 };
  const plans = (market: Market) => (["steady", "npc", "profit"] as const).map((approach) => {
    const plan = makePlan(approach, findItems(taxed(market, 1), trip), trip);
    return { chosen: plan.chosen.map(({ id, exit, buy, sell }) => [id, exit, buy, sell]), expected: Math.round(plan.expected / 1e5) };
  });
  // Rates are sent with three digits, so the example is rounded the same way.
  const round = (rate: number) => Number(rate.toPrecision(3));
  const rounded = { ...example, flips: example.flips.map((flip) => ({ ...flip, sells: round(flip.sells), buys: round(flip.buys) })) };
  expect(plans(page.quotes.value)).toEqual(plans(rounded));
  expect([page.status.value, page.age.value, asked.sort()]).toEqual(["ready", "just now", ["past"]]);
});

test("shows each new book as it arrives, over one connection", async () => {
  const page = await open();
  for (let n = 0; n < 5; n++) {
    await pass(20 * SECOND);
    await publish();
    expect(page.quotes.value.taken).toBe(published);
  }
  expect([since, String(Socket.all[0]!.url), count("bazaar")]).toEqual([[0], "wss://planner.test/live", 0]);
});

test("stays connected while Hypixel publishes nothing, but not to a server that went silent", async () => {
  const page = await open();
  for (let n = 0; n < 20; n++) {
    await pass(MINUTE);
    connected()[0]!.tell();
  }
  expect(since).toHaveLength(1);
  await pass(80 * SECOND);
  expect([since, connected().length, page.checks.value.failed, count("bazaar")]).toEqual([[0, book.lastUpdated], 1, false, 0]);
});

test("a dropped connection picks up what it missed, without the backup", async () => {
  const page = await open();
  await pass(MINUTE);
  connected()[0]!.drop();
  published += 20 * SECOND;
  await pass(4 * SECOND);
  expect([since, page.quotes.value.taken, count("bazaar")]).toEqual([[0, book.lastUpdated], published, 0]);
});

test("a server that keeps dropping connections isn't asked again and again", async () => {
  await open();
  for (let second = 0; second < 600; second += 5) {
    connected()[0]?.drop();
    await vi.advanceTimersByTimeAsync(5 * SECOND);
  }
  expect(since.length).toBeLessThan(30);
});

test("a hidden page leaves after a minute, and catches up at once when looked at again", async () => {
  const page = await open(), hide = (value: boolean) => ((hidden = value), onVisible());
  hide(true);
  await pass(30 * SECOND);
  hide(false);
  connected()[0]!.tell();
  await pass(MINUTE);
  connected()[0]!.tell();
  expect([since.length, connected().length]).toEqual([1, 1]);
  hide(true);
  await pass(61 * SECOND);
  expect(connected()).toHaveLength(0);
  published += 20 * SECOND;
  await pass(30 * MINUTE);
  expect([since.length, count("bazaar")]).toEqual([1, 0]);
  hide(false);
  await pass(0);
  expect([since.length, page.quotes.value.taken]).toEqual([2, published]);
});

test("reads Hypixel itself while the server can't answer, but not for long unasked", async () => {
  up.live = false;
  const page = await open();
  expect([page.status.value, page.market.value.taxTimes, page.market.value.flips.length > 100]).toEqual(["ready", 4, true]);
  const wait = async (minutes: number) => { for (let n = 0; n < minutes * 6; n++) await vi.advanceTimersByTimeAsync(10 * SECOND); };
  await wait(9);
  expect(count("bazaar")).toBeGreaterThan(8);
  expect(count("bazaar")).toBeLessThan(24);
  await wait(5);
  const paused = count("bazaar"), tries = since.length;
  await wait(30);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([true, paused]);
  expect(since.length - tries).toBeLessThan(12);

  page.checks.value.retry();
  await pass(0);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([false, paused + 1]);
  up.live = true;
  await pass(MINUTE);
  expect([page.checks.value.failed, count("bazaar"), connected().length]).toEqual([false, paused + 1, 1]);
});

test("keeps the last prices when nothing answers, and can be tried again from the start", async () => {
  const page = await open(), loaded = page.quotes.value;
  up = { live: false, past: false, daily: false, hypixel: false };
  connected()[0]!.drop();
  await pass(10 * SECOND);
  expect([page.checks.value.failed, page.quotes.value, page.status.value]).toEqual([true, loaded, "ready"]);

  vi.resetModules();
  const fresh = await open();
  expect(fresh.status.value).toBe("failed");
  up = { live: true, past: true, daily: true, hypixel: true };
  await Promise.all([fresh.load(fresh.fetchPrices), pass(0)]);
  expect(fresh.status.value).toBe("ready");
});

test("uses the past prices it came with when the newest can't be read", async () => {
  up.past = false;
  const page = await open();
  expect([asked, page.shown.value.chosen.length > 5]).toEqual([["past", "daily"], true]);
});

test("without past prices it shows current ones, suggests nothing, and picks them up later", async () => {
  up.past = up.daily = false;
  const page = await open();
  expect([page.status.value, page.market.value.dates.length, page.shown.value.chosen.length]).toEqual(["ready", 0, 0]);
  up.daily = true;
  await publish();
  expect(page.shown.value.chosen.length).toBeGreaterThan(5);
});

/** Publishes a book with the top buy order of one item 0.1 higher. */
function outbid(id: string) {
  const [top, ...rest] = book.products[id]!.sell_summary;
  return publish({ products: { ...book.products, [id]: { ...book.products[id]!, sell_summary: [{ pricePerUnit: top!.pricePerUnit + 0.1, amount: 7 }, top!, ...rest] } } });
}

test("applies changes to the prices it holds, and matches what everything would give", async () => {
  const page = await open();
  await outbid(page.shown.value.chosen[0]!.id);
  expect(since).toEqual([0]);
  expect(page.quotes.value).toEqual(toMarket(feedAt(published), daily, fills as never));
});

test("reads everything again when changes don't add up, without using the backup", async () => {
  const page = await open();
  isSpoiled = true;
  await outbid(page.shown.value.chosen[0]!.id);
  await pass(4 * SECOND);
  expect([since, page.quotes.value.taken, count("bazaar")]).toEqual([[0, 0], published, 0]);
});

test("after the backup, takes changes against the server's last prices and not the backup's", async () => {
  const page = await open();
  up.live = false;
  connected()[0]!.drop();
  published += 20 * SECOND;
  await pass(4 * SECOND);
  expect([count("bazaar"), page.quotes.value.taken]).toEqual([1, published]);
  up.live = true;
  published += 20 * SECOND;
  await pass(MINUTE);
  expect(since.at(-1)).toBe(book.lastUpdated);
  expect(page.quotes.value).toEqual(toMarket(feedAt(published), daily, fills as never));
});
