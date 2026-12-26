import { beforeEach, expect, test, vi } from "vitest";
import { patch, type Changes } from "../src/delta";
import type { Feed } from "../src/feed";

vi.mock("cloudflare:workers", () => ({ DurableObject: class { constructor(readonly ctx: unknown, readonly env: unknown) {} } }));
const { default: worker, Prices } = await import("./index");

const START = 1.8e12, stored = new Map<string, unknown>();
let published = START, status = 200, perk = "Marauder", asked: string[] = [];
const level = [{ pricePerUnit: 100, amount: 5 }];
beforeEach(() => {
  [published, status, perk, asked] = [START, 200, "Marauder", []];
  stored.clear();
  vi.useFakeTimers({ now: START + 2000 });
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("fetch", async (url: string) => {
    asked.push(url.split("/").at(-1)!);
    await new Promise((done) => setTimeout(done, 100));
    if (url.endsWith("election")) return Response.json({ mayor: { perks: [{ name: perk }] } }, { status });
    return Response.json({ lastUpdated: published, products: { COAL: { sell_summary: level, buy_summary: level, quick_status: { sellMovingWeek: 168, buyMovingWeek: 168 } } } }, { status });
  });
});
const wake = () => new Prices({ storage: { get: async (key: string) => stored.get(key), put: async (key: string, value: unknown) => void stored.set(key, value) } } as never, {} as never);
const request = (since?: number) => new Request(`https://planner.test/live${since === undefined ? "" : `?since=${since}`}`);
async function visit(prices: InstanceType<typeof Prices>, since?: number) {
  const answer = prices.fetch(request(since));
  await vi.advanceTimersByTimeAsync(200);
  return answer;
}
const read = async <Reply = Feed>(answer: Response): Promise<Reply> => JSON.parse(await new Response(answer.body!.pipeThrough(new DecompressionStream("gzip"))).text());
const books = () => asked.filter((name) => name === "bazaar").length;

test("a crowd shares one request, and later visits reuse it until Hypixel publishes again", async () => {
  const prices = wake(), waiting = Array.from({ length: 200 }, () => prices.fetch(request()));
  await vi.advanceTimersByTimeAsync(200);
  const crowd = await Promise.all(waiting);
  expect(crowd.every((answer) => answer.status === 200)).toBe(true);
  expect((await read(crowd[0]!)).taken).toBe(START);
  await visit(prices);
  expect(books()).toBe(1);
  vi.setSystemTime(START + 22_000);
  published = START + 20_000;
  expect((await read(await visit(prices))).taken).toBe(published);
  expect(books()).toBe(2);
});

test("someone who arrives late in the cycle still gets the next prices on time", async () => {
  vi.setSystemTime(START + 18_500);
  const prices = wake();
  await visit(prices);
  vi.setSystemTime(START + 21_500);
  published = START + 20_000;
  expect((await read(await visit(prices))).taken).toBe(published);
});

test("while Hypixel has nothing newer, it is asked every 5 seconds at most and the last prices stay", async () => {
  const prices = wake();
  await visit(prices);
  vi.setSystemTime(START + 100_000);
  for (let n = 0; n < 40; n++) expect((await visit(prices)).status).toBe(200);
  expect(books()).toBe(3);
});

test("sends the page to its backup once prices are a minute old because Hypixel can't be reached", async () => {
  const prices = wake();
  await visit(prices);
  status = 403;
  vi.setSystemTime(START + 30_000);
  expect((await visit(prices)).status).toBe(200);
  vi.setSystemTime(START + 70_000);
  expect((await visit(prices)).status).toBe(503);
  expect((await visit(wake())).status).toBe(503);
  status = 200;
  published = START + 60_000;
  vi.setSystemTime(START + 80_000);
  expect((await visit(prices)).status).toBe(200);
});

test("the tax is checked every 10 minutes, and survives the object being put to sleep", async () => {
  perk = "QUAD TAXES!!!";
  await visit(wake());
  expect((await read(await visit(wake()))).taxTimes).toBe(4);
  expect(asked.filter((name) => name === "election")).toHaveLength(1);
  perk = "Marauder";
  published = START + 11 * 60_000;
  vi.setSystemTime(START + 11 * 60_000);
  expect((await read(await visit(wake()))).taxTimes).toBe(1);
});

/** Wakes a new object, as after 10 idle seconds, once Hypixel has published `books` times since the start. */
async function later(books: number, since?: number) {
  published = START + books * 20_000;
  vi.setSystemTime(published + 2000);
  return visit(wake(), since);
}

test("a page that says which prices it has gets only the changes, even from a restarted object", async () => {
  const first = await read(await visit(wake()));
  const changes = await read<Changes>(await later(1, first.taken));
  expect(changes.steps.map((step) => [step.from, step.taken])).toEqual([[START, START + 20_000]]);
  const second = patch(first, changes);
  expect(second).toEqual(await read(await later(1)));
  expect(await read(await later(1, second.taken))).toMatchObject({ steps: [] });
});

test("a missed check is caught up, and a page too far behind or ahead gets everything", async () => {
  const first = await read(await visit(wake()));
  for (let book = 1; book <= 3; book++) await later(book);
  const changes = await read<Changes>(await later(3, first.taken));
  expect([changes.steps.length, patch(first, changes).taken]).toEqual([3, START + 60_000]);
  for (let book = 4; book <= 10; book++) await later(book);
  expect((await read(await later(10, first.taken))).ids).toEqual(["COAL"]);
  expect((await read(await later(10, START + 999_000))).ids).toEqual(["COAL"]);
});

test("changes are refused by prices of another moment", async () => {
  const first = await read(await visit(wake()));
  await later(1);
  const changes = await read<Changes>(await later(2, START + 20_000));
  expect(() => patch(first, changes)).toThrow("don't follow");
});

test("only plain requests for the prices get through", async () => {
  const reached = vi.fn(async () => new Response("prices")), env = { PRICES: { idFromName: () => "only", get: () => ({ fetch: reached }) } };
  const ask = async (path: string, method = "GET") => (await worker.fetch!(new Request(`https://planner.test${path}`, { method }) as never, env as never, {} as never)).status;
  expect(await Promise.all([ask("/live?item=COAL"), ask("/live?since=COAL"), ask("/live?since=1&item=COAL"), ask("/other"), ask("/live", "POST")])).toEqual([404, 404, 404, 404, 404]);
  expect(reached).not.toHaveBeenCalled();
  expect(await Promise.all([ask("/live"), ask("/live?since=1800000000000")])).toEqual([200, 200]);
});

test("prices stored by a version with other columns don't get in the way", async () => {
  await visit(wake());
  const kept = stored.get("prices") as { feed: string }, { bids: _, ...older } = JSON.parse(kept.feed);
  stored.set("prices", { ...kept, feed: JSON.stringify(older) });
  expect((await read(await later(1, START))).taken).toBe(START + 20_000);
});
