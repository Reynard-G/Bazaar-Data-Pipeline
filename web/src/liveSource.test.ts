import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { checksum, diff } from "./delta";
import { asSent } from "./example";
import { toMarket, trim, type Book, type Daily } from "./feed";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { findItems, makePlan, taxed, type Market } from "./planner";
import "./testPage";

const example = { ...frozen, fills, taxTimes: 1 } as unknown as Market, { book, daily } = asSent(example);
const SECOND = 1000, MINUTE = 60 * SECOND, START = book.lastUpdated + 3 * SECOND, SERVER_AHEAD = 7 * MINUTE;
let up = { live: true, daily: true, hypixel: true }, published = book.lastUpdated, asked: string[] = [], hidden = false, onVisible = () => {};
/** The server's books by when they were published, the ones `live` was asked for, and whether its changes are spoiled. */
let books = new Map<number, Book>(), since: number[] = [], isSpoiled = false, isRolledBack = false;
const bookAt = (time: number): Book => books.get(time) ?? { ...book, lastUpdated: time };
function live(from: number) {
  since.push(from);
  const feed = trim(bookAt(published), 1);
  if (!from) return feed;
  const step = from === published ? null : diff(trim(bookAt(from), 1), feed)!;
  return { steps: step ? [step] : [], checksum: checksum(JSON.stringify(feed)) + (isSpoiled ? 1 : 0) };
}
const count = (name: string) => asked.filter((path) => path === name).length;

beforeEach(() => {
  vi.resetModules();
  [up, published, asked, hidden] = [{ live: true, daily: true, hypixel: true }, book.lastUpdated, [], false];
  [books, since, isSpoiled, isRolledBack] = [new Map(), [], false, false];
  // This computer's clock is behind the server's.
  vi.useFakeTimers({ now: START - SERVER_AHEAD });
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("document", { createElement: () => ({}), get hidden() { return hidden; }, addEventListener: (_: string, run: () => void) => (onVisible = run) });
  vi.stubGlobal("fetch", async (url: string) => {
    const [path, query] = url.split("/").at(-1)!.split("?"), name = path!.replace(".json", "");
    asked.push(name);
    if (name === "live" && query && isRolledBack) return new Response("Not found", { status: 404 });
    if (name === "live") return up.live ? Response.json(live(Number(query?.replace("since=", "") ?? 0)), { headers: { "x-now": String(Date.now() + SERVER_AHEAD) } }) : new Response("error code: 1027", { status: 429 });
    if (name === "daily") return up.daily ? Response.json(daily satisfies Daily) : new Response("", { status: 404 });
    if (!up.hypixel) throw new TypeError("Failed to fetch");
    return name === "election" ? Response.json({ mayor: { perks: [{ name: "QUAD TAXES!!!" }] } }) : Response.json({ ...book, lastUpdated: published });
  });
});
afterEach(() => void vi.useRealTimers());
async function open() {
  const planner = await import("./usePlanner"), { fetchPrices } = await import("./live");
  await planner.load(fetchPrices);
  return { ...planner, ...planner.usePlanner(), fetchPrices };
}
const pass = (time: number) => vi.advanceTimersByTimeAsync(time);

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
  expect([page.status.value, page.age.value, asked.sort()]).toEqual(["ready", "just now", ["daily", "live"]]);
});

test("shows each new book soon after Hypixel publishes it", async () => {
  const page = await open();
  published += 20 * SECOND;
  await pass(20 * SECOND);
  expect([page.quotes.value.taken, count("live")]).toEqual([published, 2]);
});

test("checks less often while Hypixel publishes nothing, and says nothing is wrong", async () => {
  const page = await open();
  await pass(10 * MINUTE);
  expect(count("live")).toBeLessThan(16);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([false, 0]);
});

test("a hidden page stops checking, and checks at once when looked at again", async () => {
  await open();
  hidden = true;
  onVisible();
  await pass(30 * MINUTE);
  expect(count("live")).toBe(1);
  hidden = false;
  onVisible();
  await pass(0);
  expect(count("live")).toBe(2);
});

test("reads Hypixel itself while the server can't answer, but not for long unasked", async () => {
  up.live = false;
  const page = await open();
  expect([page.status.value, page.market.value.taxTimes, page.market.value.flips.length > 100]).toEqual(["ready", 4, true]);
  await pass(9 * MINUTE);
  expect(count("bazaar")).toBeGreaterThan(8);
  expect(count("bazaar")).toBeLessThan(16);
  await pass(20 * MINUTE);
  const paused = count("bazaar");
  await pass(30 * MINUTE);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([true, paused]);

  page.checks.value.retry();
  await pass(0);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([false, paused + 1]);
  up.live = true;
  await pass(MINUTE);
  const after = count("bazaar");
  await pass(5 * MINUTE);
  expect([page.checks.value.failed, count("bazaar")]).toEqual([false, after]);
});

test("keeps the last prices when nothing answers, and can be tried again from the start", async () => {
  const page = await open(), loaded = page.quotes.value;
  up = { live: false, daily: false, hypixel: false };
  await pass(30 * SECOND);
  expect([page.checks.value.failed, page.quotes.value, page.status.value]).toEqual([true, loaded, "ready"]);

  vi.resetModules();
  const fresh = await open();
  expect(fresh.status.value).toBe("failed");
  up = { live: true, daily: true, hypixel: true };
  await fresh.load(fresh.fetchPrices);
  expect(fresh.status.value).toBe("ready");
});

test("without past prices it shows current ones, suggests nothing, and picks them up later", async () => {
  up.daily = false;
  const page = await open();
  expect([page.status.value, page.market.value.dates.length, page.shown.value.chosen.length]).toEqual(["ready", 0, 0]);
  up.daily = true;
  published += 20 * SECOND;
  await pass(25 * SECOND);
  expect(page.shown.value.chosen.length).toBeGreaterThan(5);
});

/** The next book, with the top buy order of one item 0.1 higher. */
function outbid(id: string) {
  const [top, ...rest] = book.products[id]!.sell_summary;
  published += 20 * SECOND;
  books.set(published, { lastUpdated: published, products: { ...book.products, [id]: { ...book.products[id]!, sell_summary: [{ pricePerUnit: top!.pricePerUnit + 0.1, amount: 7 }, top!, ...rest] } } });
}

test("applies changes to the prices it holds, and matches what everything would give", async () => {
  const page = await open(), id = page.shown.value.chosen[0]!.id;
  outbid(id);
  await pass(20 * SECOND);
  expect(since).toEqual([0, book.lastUpdated]);
  expect(page.quotes.value).toEqual(toMarket(trim(bookAt(published), 1), daily, fills as never));
});

test("reads everything again when changes don't add up, without using the backup", async () => {
  const page = await open();
  isSpoiled = true;
  outbid(page.shown.value.chosen[0]!.id);
  await pass(20 * SECOND);
  expect([since, page.quotes.value.taken, count("bazaar")]).toEqual([[0, book.lastUpdated, 0], published, 0]);
});

test("asks for everything again after a failed check, and takes no changes against the backup's prices", async () => {
  const page = await open();
  up.live = false;
  published += 20 * SECOND;
  await pass(20 * SECOND);
  expect([count("bazaar"), page.quotes.value.taken]).toEqual([1, published]);
  up.live = true;
  published += 20 * SECOND;
  await pass(40 * SECOND);
  expect(since).toEqual([0, 0]);
  expect(page.quotes.value.taken).toBe(published);
});

test("a server rolled back to an older version still sends prices, without using the backup", async () => {
  const page = await open();
  isRolledBack = true;
  for (let book = 0; book < 3; book++) {
    published += 20 * SECOND;
    await pass(20 * SECOND);
  }
  expect([page.quotes.value.taken, count("bazaar"), count("live?since")]).toEqual([published, 0, 0]);
  expect(asked.filter((name) => name === "live")).toHaveLength(5);
});
