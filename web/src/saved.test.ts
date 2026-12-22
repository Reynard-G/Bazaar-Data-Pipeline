import { beforeEach, expect, test, vi } from "vitest";
import { nextTick } from "vue";

const KEY = "bazaar-flip-planner", store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.stubGlobal("localStorage", { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => store.set(key, value) });
});

/** Opens the page afresh, as a reload would. */
async function open() {
  vi.resetModules();
  const planner = await import("./usePlanner");
  return { ...planner, ...planner.usePlanner() };
}
type Page = Awaited<ReturnType<typeof open>>;
const picks = (page: Page) => page.shown.value.chosen.map((flip) => [flip.id, flip.units, flip.buy]);
const changeSave = (change: (saved: any) => void) => {
  const saved = JSON.parse(store.get(KEY)!);
  change(saved);
  store.set(KEY, JSON.stringify(saved));
};
async function placeThree() {
  const page = await open();
  for (let order = 0; order < 3; order++) page.place(page.current.value!);
  await nextTick();
  return page;
}

test("a reload brings back orders, settings and the same plan", async () => {
  const page = await open();
  page.trip.hours = 8;
  page.usualOnly.value = true;
  page.approach.value = "profit";
  page.toggleSkipped(page.shown.value.chosen[4]!.id);
  for (let order = 0; order < 3; order++) page.place(page.current.value!);
  page.checkPrice(page.current.value!, page.current.value!.buy + 0.5);
  await nextTick();

  const again = await open();
  expect([...again.placed.values()]).toEqual([...page.placed.values()]);
  expect([...again.skipped]).toEqual([...page.skipped]);
  expect([again.trip.hours, again.usualOnly.value, again.approach.value]).toEqual([8, true, "profit"]);
  expect(picks(again)).toEqual(picks(page));
});

test("newer prices remake the plan around the orders already placed", async () => {
  const page = await placeThree(), paid = [...page.placed.values()];
  changeSave((saved) => (saved.taken -= 1));
  const again = await open();
  for (const order of paid) expect(again.shown.value.chosen).toContainEqual(order);
  expect(again.shown.value.cost).toBeLessThanOrEqual(again.trip.coins * 1e6);
});

test("orders over seven days old are gone after a reload", async () => {
  const page = await placeThree(), [old, ...others] = [...page.placed.keys()];
  changeSave((saved) => {
    for (const list of [saved.placed, saved.pinned]) for (const order of list) if (order.id === old) order.placedAt -= 7 * 864e5 + 1;
  });
  expect([...(await open()).placed.keys()]).toEqual(others);
});

test.each(["not json", "null", '{"version":0,"trip":{"coins":5}}'])("an unusable save starts fresh: %s", async (text) => {
  store.set(KEY, text);
  const page = await open();
  expect([page.placed.size, page.trip.coins]).toEqual([0, 1000]);
});

test("the page says when it can't save", async () => {
  const page = await open();
  page.place(page.current.value!);
  await nextTick();
  expect(page.saveFailed.value).toBe(false);
  vi.stubGlobal("localStorage", { setItem: () => { throw new Error("blocked"); } });
  page.place(page.current.value!);
  await nextTick();
  expect(page.saveFailed.value).toBe(true);
});

test("collecting an order frees its slot and moves to the next placed one", async () => {
  const page = await placeThree(), [first, second, third] = [...page.placed.keys()];
  page.trip.slots = 3;
  expect(page.shown.value.chosen.map((flip) => flip.id).sort()).toEqual([first, second, third].sort());
  page.collect(first!);
  expect([...page.placed.keys()]).toEqual([second, third]);
  expect(page.pickedId.value).toBe(second);
  expect(page.shown.value.chosen).toHaveLength(3);
  page.collect(second!);
  page.collect(third!);
  expect(page.pickedId.value).toBeNull();
});

test("a new trip clears orders and skips, keeps the settings, and can be undone", async () => {
  const page = await placeThree(), placed = [...page.placed.values()];
  page.trip.hours = 6;
  const skipped = page.shown.value.chosen.at(-1)!.id;
  page.toggleSkipped(skipped);
  page.startNewTrip();
  expect([page.placed.size, page.skipped.size, page.trip.hours]).toEqual([0, 0, 6]);
  page.undoNewTrip();
  expect([...page.placed.values()]).toEqual(placed);
  expect([...page.skipped]).toEqual([skipped]);
  // Placing an order means the new trip has begun.
  page.startNewTrip();
  page.place(page.current.value!);
  expect(page.cleared.value).toBeNull();
});

test("switching approach keeps placed orders in the plan", async () => {
  const page = await open(), kraken = page.shown.value.chosen.find((flip) => flip.name === "Shard Kraken")!;
  page.place(kraken);
  page.approach.value = "npc";
  expect(page.shown.value.chosen.some((flip) => flip.id === kraken.id)).toBe(true);
  expect(page.shown.value.chosen.length).toBeLessThanOrEqual(page.trip.slots);
});
