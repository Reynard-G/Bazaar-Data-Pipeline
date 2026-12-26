import { afterEach, expect, test, vi } from "vitest";
import { nextTick } from "vue";
import { helpFor } from "./help";
import type { Market } from "./planner";
import { open, SAVE, store, nextUnplaced } from "./testPage";

const MINUTE = 6e4, HOUR = 60 * MINUTE;
afterEach(() => void vi.useRealTimers());

test("ages, order times and expiry follow the server's time, not this computer's", async () => {
  // This computer's clock is years behind.
  vi.useFakeTimers({ now: Date.UTC(2020, 0, 1) });
  const page = await open(), { taken } = page.market.value;
  page.place(nextUnplaced(page));
  expect([...page.placed.values()][0]!.placedAt).toBe(taken + 1e4);
  expect([page.age.value, page.pricesAreOld.value]).toEqual(["just now", false]);
  await vi.advanceTimersByTimeAsync(MINUTE);
  expect(page.age.value).toBe("1 minute ago");
  await vi.advanceTimersByTimeAsync(5 * MINUTE);
  expect([page.age.value, page.pricesAreOld.value]).toEqual(["6 minutes ago", true]);
  // Example prices are from 01:21 UTC, so the NPC day ends within 23 hours.
  const reset = page.npcReset.value;
  await vi.advanceTimersByTimeAsync(23 * HOUR);
  expect(page.npcReset.value).toBe(reset + 24 * HOUR);
});

test("passing time never changes the plan", async () => {
  vi.useFakeTimers();
  const page = await open(), before = page.shown.value;
  await vi.advanceTimersByTimeAsync(23 * HOUR);
  expect(page.shown.value).toEqual(before);
});

test("newer prices show as they arrive, and older or repeated ones are ignored", async () => {
  const page = await open(), loaded = page.quotes.value, at = (minutes: number): Market => ({ ...loaded, taken: loaded.taken + minutes * MINUTE });
  page.receive({ market: at(0), now: loaded.taken + 7 * MINUTE });
  expect([page.quotes.value, page.age.value]).toEqual([loaded, "7 minutes ago"]);
  page.receive({ market: at(2), now: loaded.taken + 3 * MINUTE });
  page.receive({ market: at(1), now: loaded.taken + 3 * MINUTE });
  expect(page.quotes.value.taken).toBe(at(2).taken);
});

test("a typed price stays until the listed price of its item moves", async () => {
  const page = await open(), loaded = page.quotes.value, [first, second] = page.shown.value.chosen;
  page.checkPrice(first!, first!.buy + 1);
  page.checkPrice(second!, second!.buy + 1);
  const [bids, asks] = loaded.book[second!.id]!;
  page.receive({ market: { ...loaded, taken: loaded.taken + 1, book: { ...loaded.book, [second!.id]: [[[bids[0]![0] + 1, 5], ...bids], asks] } }, now: loaded.taken + 1 });
  expect([...page.checkedPrices.keys()]).toEqual([first!.id]);
});

test("the open item stays open through new prices, with the price typed for it, until the player moves on", async () => {
  const page = await open(), loaded = page.quotes.value, [top, other] = page.shown.value.chosen;
  const after = (minutes: number, without: string): Market => ({ ...loaded, taken: loaded.taken + minutes * MINUTE, flips: loaded.flips.filter((quote) => quote.id !== without), book: { ...loaded.book, [without]: [[[1, 1]], []] } });
  page.checkPrice(top!, top!.buy + 1);
  page.receive({ market: after(1, top!.id), now: loaded.taken + MINUTE });
  expect([page.pickedId.value, page.current.value!.id, page.current.value!.buy, page.isListed(page.current.value!)]).toEqual([null, top!.id, top!.buy + 1, false]);
  page.pickedId.value = other!.id;
  page.receive({ market: after(2, other!.id), now: loaded.taken + 2 * MINUTE });
  expect([page.picked.value!.id, page.isListed(page.picked.value!)]).toEqual([other!.id, false]);
  page.pickedId.value = null;
  expect(page.current.value!.id).toBe(page.shown.value.chosen[0]!.id);
});

test("newer prices alone don't rewrite the save, which would make other tabs drop what was typed there", async () => {
  const page = await open(), loaded = page.quotes.value;
  const later = async (minutes: number) => {
    page.receive({ market: { ...loaded, taken: loaded.taken + minutes * MINUTE }, now: loaded.taken + minutes * MINUTE });
    await nextTick();
  };
  page.place(page.current.value!);
  // The first book after an order is placed also pins it to the plan, which is a real change.
  await later(1);
  const saved = store.get(SAVE);
  await later(2);
  expect([page.quotes.value.taken, store.get(SAVE)]).toEqual([loaded.taken + 2 * MINUTE, saved]);
});

test("a failed load can be tried again without losing saved orders", async () => {
  const before = await open();
  before.place(before.current.value!);
  await nextTick();
  const saved = store.get(SAVE);

  vi.resetModules();
  const page = await import("./usePlanner"), { fetchPrices } = await import("./preview");
  expect(page.status.value).toBe("loading");
  await page.load(async () => { throw new Error("offline"); });
  expect(page.status.value).toBe("failed");
  const answer = await fetchPrices();
  await page.load(async () => ({ ...answer, market: { ...answer.market, flips: [] } }));
  expect(page.status.value).toBe("failed");
  expect(store.get(SAVE)).toBe(saved);

  const again = page.load(fetchPrices);
  expect(page.status.value).toBe("loading");
  await again;
  expect(page.status.value).toBe("ready");
  expect(page.usePlanner().placed.size).toBe(1);
});

test("help text takes its dates from the estimates", () => {
  const text = (first_day: string, last_day: string) => helpFor("likely", { first_day, last_day }).text.join(" ");
  expect(text("2026-09-19", "2026-12-19")).toContain("for September 19 to December 19,");
  expect(text("2026-10-10", "2027-01-08")).toContain("for October 10 to January 8,");
  expect(helpFor("likelyOffer", { first_day: "2026-10-10", last_day: "2027-01-08" }).text.join(" ")).toContain("October 10 to January 8");
});
