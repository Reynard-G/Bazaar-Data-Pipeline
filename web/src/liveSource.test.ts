import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { asSent } from "./example";
import { trim, type Daily } from "./feed";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { findItems, makePlan, taxed, type Market } from "./planner";
import "./testPage";

const example = { ...frozen, fills, taxTimes: 1 } as unknown as Market, { book, daily } = asSent(example);
const SECOND = 1000, MINUTE = 60 * SECOND, START = book.lastUpdated + 3 * SECOND, SERVER_AHEAD = 7 * MINUTE;
let up = { live: true, daily: true, hypixel: true }, published = book.lastUpdated, asked: string[] = [], hidden = false, onVisible = () => {};
const count = (name: string) => asked.filter((path) => path === name).length;

beforeEach(() => {
  vi.resetModules();
  [up, published, asked, hidden] = [{ live: true, daily: true, hypixel: true }, book.lastUpdated, [], false];
  // This computer's clock is behind the server's.
  vi.useFakeTimers({ now: START - SERVER_AHEAD });
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("document", { createElement: () => ({}), get hidden() { return hidden; }, addEventListener: (_: string, run: () => void) => (onVisible = run) });
  vi.stubGlobal("fetch", async (url: string) => {
    const name = url.split("/").at(-1)!.replace(".json", "");
    asked.push(name);
    if (name === "live") return up.live ? Response.json(trim({ ...book, lastUpdated: published }, 1), { headers: { "x-now": String(Date.now() + SERVER_AHEAD) } }) : new Response("error code: 1027", { status: 429 });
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

test("offers each new book soon after Hypixel publishes it, without changing the plan", async () => {
  const page = await open(), before = page.shown.value;
  published += 20 * SECOND;
  await pass(20 * SECOND);
  expect([page.canUpdate.value, count("live")]).toEqual([true, 2]);
  expect(page.shown.value).toEqual(before);
  page.updatePrices();
  expect(page.quotes.value.taken).toBe(published);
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
  page.updatePrices();
  expect(page.shown.value.chosen.length).toBeGreaterThan(5);
});
