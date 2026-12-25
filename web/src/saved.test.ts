import { expect, test, vi } from "vitest";
import { nextTick } from "vue";
import { changeSave, open, SAVE, store, UNREAD, type Page, nextUnplaced } from "./testPage";

const picks = (page: Page) => page.shown.value.chosen.map((flip) => [flip.id, flip.units, flip.buy]);
async function placeThree() {
  const page = await open();
  for (let order = 0; order < 3; order++) page.place(nextUnplaced(page));
  await nextTick();
  return page;
}

test("a reload brings back orders, settings and the same plan", async () => {
  const page = await open();
  page.trip.coins = 900;
  page.usualOnly.value = false;
  page.approach.value = "profit";
  page.toggleSkipped(page.shown.value.chosen[4]!.id);
  for (let order = 0; order < 3; order++) page.place(nextUnplaced(page));
  page.checkPrice(nextUnplaced(page), nextUnplaced(page).buy + 0.5);
  await nextTick();

  const again = await open();
  expect([...again.placed.values()]).toEqual([...page.placed.values()]);
  expect([...again.skipped]).toEqual([...page.skipped]);
  expect([again.trip.coins, again.usualOnly.value, again.approach.value]).toEqual([900, false, "profit"]);
  expect(picks(again)).toEqual(picks(page));
});

test("a save from before the usual margins filter was on by default turns it on once", async () => {
  await placeThree();
  changeSave((saved) => Object.assign(saved, { usualOnly: false, trip: { ...saved.trip, hours: 10 } }));
  const page = await open();
  expect([page.usualOnly.value, page.placed.size]).toEqual([true, 3]);
  page.usualOnly.value = false;
  await nextTick();
  expect((await open()).usualOnly.value).toBe(false);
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

test.each(["skipped", "pinned", "checkedPrices", "checkedUnits", "trip", "taken"])("a save without its %s keeps every order", async (part) => {
  const orders = [...(await placeThree()).placed.values()];
  changeSave((saved) => delete saved[part]);
  const page = await open();
  expect(page.status.value).toBe("ready");
  expect([...page.placed.values()]).toEqual(orders);
  for (const order of orders) expect(page.shown.value.chosen).toContainEqual(order);
  expect(page.ordersMissing.value).toBe(false);
  await nextTick();
  expect(JSON.parse(store.get(SAVE)!).placed).toEqual(orders);
});

test("a save without its placed orders is kept, even after trying again", async () => {
  await placeThree();
  changeSave((saved) => delete saved.placed);
  const before = store.get(SAVE)!, page = await open();
  await page.load(page.fetchPrices);
  await nextTick();
  expect([page.status.value, page.ordersMissing.value]).toEqual(["ready", true]);
  expect(store.get(UNREAD)).toBe(before);
});

test("an order that can't be read is left out, and the save it came from is kept", async () => {
  const [damaged, ...others] = [...(await placeThree()).placed.keys()];
  changeSave((saved) => (saved.placed.find((order: { id: string }) => order.id === damaged).units = null));
  const before = store.get(SAVE)!, page = await open();
  await nextTick();
  expect([...page.placed.keys()]).toEqual(others);
  expect(page.ordersMissing.value).toBe(true);
  expect(store.get(UNREAD)).toBe(before);
});

test("items to sell that can't be read don't take the rest with them", async () => {
  const page = await placeThree(), [first, second, third] = [...page.placed.keys()] as [string, string, string];
  page.collect(first);
  page.collect(second);
  page.sell(`${second}/1`);
  await nextTick();
  changeSave((saved) => {
    delete saved.holdings[0].order;
    delete saved.sales[0].each;
  });
  const again = await open();
  expect([[...again.placed.keys()], again.holdings.size, again.sales.value.length, again.ordersMissing.value]).toEqual([[third], 0, 0, true]);
});

test.each(["not json", "null", '{"version":0,"trip":{"coins":5}}'])("a save it can't read starts fresh and is kept until the player has checked: %s", async (text) => {
  store.set(SAVE, text);
  const page = await open();
  expect([page.placed.size, page.trip.coins, page.ordersMissing.value]).toEqual([0, 1000, true]);
  await nextTick();
  expect(store.get(UNREAD)).toBe(text);

  const again = await open();
  expect(again.ordersMissing.value).toBe(true);
  again.forgetMissing();
  expect([again.ordersMissing.value, store.has(UNREAD)]).toEqual([false, false]);
  expect((await open()).ordersMissing.value).toBe(false);
});

test("a save it can't read is never overwritten without a copy", async () => {
  store.set(SAVE, "not json");
  vi.stubGlobal("localStorage", { ...localStorage, setItem: (key: string, value: string) => {
    if (key === UNREAD) throw new Error("full");
    store.set(key, value);
  } });
  const page = await open();
  await nextTick();
  expect([store.get(SAVE), page.saveFailed.value]).toEqual(["not json", true]);
});

test.each(["steady", "npc", "profit"] as const)("every order the page suggests can be read back: %s", async (approach) => {
  for (const coins of [50, 5000]) {
    store.clear();
    const page = await open();
    Object.assign(page.trip, { coins, slots: 28 });
    page.usualOnly.value = false;
    page.approach.value = approach;
    for (const flip of page.shown.value.chosen) page.place(flip);
    await nextTick();
    const again = await open();
    expect(again.placed.size).toBeGreaterThan(0);
    expect([...again.placed.values()]).toEqual([...page.placed.values()]);
    expect(again.ordersMissing.value).toBe(false);
  }
});

test("the page says when it can't save", async () => {
  const page = await open();
  page.place(nextUnplaced(page));
  await nextTick();
  expect(page.saveFailed.value).toBe(false);
  vi.stubGlobal("localStorage", { setItem: () => { throw new Error("blocked"); } });
  page.place(nextUnplaced(page));
  await nextTick();
  expect(page.saveFailed.value).toBe(true);
});

test("a new trip clears orders and skips, keeps the settings, and can be undone", async () => {
  const page = await placeThree(), placed = [...page.placed.values()];
  page.trip.coins = 600;
  const skipped = page.shown.value.chosen.at(-1)!.id;
  page.toggleSkipped(skipped);
  page.startNewTrip();
  expect([page.placed.size, page.skipped.size, page.trip.coins]).toEqual([0, 0, 600]);
  page.undoNewTrip();
  expect([...page.placed.values()]).toEqual(placed);
  expect([...page.skipped]).toEqual([skipped]);
  // Placing an order means the new trip has begun.
  page.startNewTrip();
  page.place(nextUnplaced(page));
  expect(page.cleared.value).toBeNull();
});

test("switching approach keeps placed orders in the plan", async () => {
  const page = await open(), mycelium = page.shown.value.chosen.find((flip) => flip.name === "Enchanted Mycelium")!;
  page.place(mycelium);
  page.approach.value = "npc";
  expect(page.shown.value.chosen.some((flip) => flip.id === mycelium.id)).toBe(true);
  expect(page.shown.value.chosen.length).toBeLessThanOrEqual(page.trip.slots);
});
