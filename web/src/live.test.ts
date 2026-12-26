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

test("newer prices wait for the player, and older or repeated ones are ignored", async () => {
  const page = await open(), loaded = page.quotes.value, at = (minutes: number): Market => ({ ...loaded, taken: loaded.taken + minutes * MINUTE });
  page.receive({ market: at(0), now: loaded.taken + 7 * MINUTE });
  expect([page.canUpdate.value, page.age.value]).toEqual([false, "7 minutes ago"]);
  page.receive({ market: at(2), now: loaded.taken + 3 * MINUTE });
  page.receive({ market: at(1), now: loaded.taken + 3 * MINUTE });
  expect([page.canUpdate.value, page.quotes.value]).toEqual([true, loaded]);
  page.updatePrices();
  expect([page.canUpdate.value, page.quotes.value.taken]).toEqual([false, at(2).taken]);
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
