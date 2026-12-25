import { expect, test, vi } from "vitest";
import { nextTick } from "vue";
import { changeSave, open, type Page, nextUnplaced } from "./testPage";

const HOUR = 36e5;
function placeNamed(page: Page, name: string) {
  const flip = page.shown.value.chosen.find((other) => other.name === name)!;
  page.place(flip);
  return page.placed.get(flip.id)!;
}
/** Buys and collects one flip, and returns the key it is sold under. */
function hold(page: Page, name: string, units?: number) {
  const { id } = placeNamed(page, name);
  page.collect(id, units);
  return [...page.holdings.keys()].at(-1)!;
}
/** What a new sell offer would ask, one step under the lowest. */
const stepUnder = (page: Page, id: string) => Math.round(page.market.value.book[id]![1][0]![0] * 10 - 1) / 10;
const lowest = (page: Page, key: string) => page.market.value.book[page.holdings.get(key)!.order.id]![1][0]![0];

test("collected units wait to be sold, holding their coins and the slot a sell offer needs", async () => {
  const page = await open();
  page.trip.slots = 3;
  const order = placeNamed(page, "Enchanted Mycelium"), got = Math.floor(order.units / 2);
  page.collect(order.id, got);
  expect(page.placed.size).toBe(0);
  expect([...page.holdings.values()]).toMatchObject([{ units: got, way: "offer", listedAt: null, order: { id: order.id, buy: order.buy } }]);
  expect(page.shown.value.chosen).toHaveLength(2);
  expect(page.held.value).toEqual({ slots: 1, coins: got * order.buy, npcSales: 0, offers: got * stepUnder(page, order.id) });
});

test("an order that got nothing frees everything", async () => {
  const page = await open(), order = placeNamed(page, "Enchanted Mycelium");
  page.collect(order.id, 0);
  expect([page.placed.size, page.holdings.size]).toEqual([0, 0]);
  expect(page.held.value).toEqual({ slots: 0, coins: 0, npcSales: 0, offers: 0 });
});

test("collecting moves through the placed orders, then on to selling", async () => {
  const page = await open();
  for (let order = 0; order < 3; order++) page.place(nextUnplaced(page));
  const [first, second, third] = [...page.placed.keys()];
  page.collect(first!);
  expect(page.pickedId.value).toBe(second);
  page.collect(second!);
  page.collect(third!);
  expect(page.pickedId.value).toBeNull();
  expect(page.view.value).toBe("sell");
  expect(page.holding.value!.order.id).toBe(first);
});

test("units waiting for an NPC count against the next plan's limit, and sold ones don't", async () => {
  const page = await open(), key = hold(page, "Enchanted Ancient Claw"), { order, units } = page.holdings.get(key)!;
  expect(page.held.value).toEqual({ slots: 0, coins: units * order.buy, npcSales: units * order.sell, offers: 0 });
  page.sell(key);
  expect(page.held.value).toEqual({ slots: 0, coins: 0, npcSales: 0, offers: 0 });
});

test("today's NPC sales limit what else an NPC takes until midnight UTC", async () => {
  const page = await open(), sold = hold(page, "Enchanted Ancient Claw"), waiting = hold(page, "Compacted Moonflower"), { units } = page.holdings.get(waiting)!;
  page.sell(sold);
  await nextTick();
  const taken = async (change: (sale: any) => void) => {
    changeSave((saved) => change(saved.sales[0]));
    const again = await open();
    return again.routeOf(again.holdings.get(waiting)!)!.units;
  };
  expect(await taken((sale) => (sale.units *= 2))).toBe(0);
  expect(await taken((sale) => (sale.soldAt -= 24 * HOUR))).toBe(units);
});

test("a listed offer warns when undercut, and can move back in front", async () => {
  const page = await open(), key = hold(page, "Enchanted Mycelium"), first = page.routes.value.find((route) => route.way === "offer")!.price;
  page.list(key, first);
  expect(page.holdings.get(key)).toMatchObject({ asking: first, listedAt: page.market.value.taken + 1e4 });
  expect(page.isUndercut(page.holdings.get(key)!)).toBe(false);
  expect(page.holdings.get(key)!.startedLowest).toBe(true);
  page.list(key, lowest(page, key) + 5);
  expect(page.holdings.get(key)!.startedLowest).toBe(false);
  expect(page.isUndercut(page.holdings.get(key)!)).toBe(true);
  page.list(key, lowest(page, key) - 0.1);
  expect(page.isUndercut(page.holdings.get(key)!)).toBe(false);
});

test("listing goes to the next item, and leaves the plan alone", async () => {
  const page = await open(), first = hold(page, "Enchanted Mycelium"), second = hold(page, "Nether Star");
  const plan = page.shown.value.chosen.map((flip) => [flip.id, flip.units]);
  page.view.value = "sell";
  page.pickedKey.value = first;
  page.list(first, 200000);
  expect(page.holding.value!.key).toBe(second);
  expect(page.shown.value.chosen.map((flip) => [flip.id, flip.units])).toEqual(plan);
});

test("selling part of an offer keeps the rest listed, and undoing puts it back", async () => {
  const page = await open(), key = hold(page, "Enchanted Mycelium"), { units, order } = page.holdings.get(key)!;
  page.list(key, 200000);
  page.sell(key, 100);
  expect(page.holdings.get(key)).toMatchObject({ units: units - 100, asking: 200000 });
  expect(page.made.value).toBeCloseTo(100 * (200000 * 0.98875 - order.buy), 3);
  page.sell(key);
  expect(page.holdings.size).toBe(0);
  expect(page.held.value.slots).toBe(0);
  page.undoSale(page.sales.value[0]!);
  page.undoSale(page.sales.value[0]!);
  expect(page.holdings.get(key)).toMatchObject({ units, asking: 200000 });
  expect(page.made.value).toBe(0);
});

test("the same item can be held twice at different prices", async () => {
  const page = await open(), first = hold(page, "Enchanted Mycelium");
  page.checkPrice(page.shown.value.chosen.find((flip) => flip.name === "Enchanted Mycelium")!, 159000);
  const second = hold(page, "Enchanted Mycelium");
  expect(second).not.toBe(first);
  expect(page.holdings.get(second)!.order.buy).toBe(159000);
  expect(page.holdings.size).toBe(2);
});

test("undoing a collection brings the order back, unless the item was ordered again", async () => {
  const page = await open(), order = placeNamed(page, "Enchanted Mycelium");
  page.collect(order.id, 5);
  const key = [...page.holdings.keys()][0]!;
  page.undoCollected(key);
  expect(page.placed.get(order.id)).toEqual(order);
  expect(page.holdings.size).toBe(0);
  page.collect(order.id, 5);
  placeNamed(page, "Enchanted Mycelium");
  expect(page.canUndoCollected([...page.holdings.values()][0]!)).toBe(false);
});

test("a reload keeps unsold items and sales, and an older save still loads", async () => {
  const page = await open(), kept = hold(page, "Enchanted Mycelium"), sold = hold(page, "Enchanted Ancient Claw");
  page.list(kept, 200000);
  page.sell(sold);
  await nextTick();
  const again = await open();
  expect([...again.holdings.values()]).toEqual([...page.holdings.values()]);
  expect(again.sales.value).toEqual(page.sales.value);
  expect(again.made.value).toBe(page.made.value);
  expect(again.held.value).toEqual(page.held.value);
  expect(again.shown.value.chosen).toEqual(page.shown.value.chosen);

  changeSave((saved) => { for (const added of ["holdings", "sales"]) delete saved[added]; });
  const older = await open();
  expect([older.holdings.size, older.sales.value.length, older.made.value]).toEqual([0, 0, 0]);
});

test("sales are forgotten after seven days, but unsold items never are", async () => {
  const page = await open();
  hold(page, "Enchanted Mycelium");
  page.sell(hold(page, "Enchanted Ancient Claw"));
  await nextTick();
  changeSave((saved) => {
    saved.sales[0].soldAt -= 8 * 24 * HOUR;
    saved.holdings[0].order.placedAt -= 30 * 24 * HOUR;
  });
  const again = await open();
  expect([again.sales.value.length, again.holdings.size]).toEqual([0, 1]);
});

test("a new trip keeps unsold items and today's NPC sales, and restarts the profit count", async () => {
  const page = await open(), key = hold(page, "Enchanted Mycelium");
  page.sell(hold(page, "Enchanted Ancient Claw"));
  const { made, held } = { made: page.made.value, held: page.held.value };
  page.startNewTrip();
  expect(page.made.value).toBe(0);
  expect(page.holdings.has(key)).toBe(true);
  expect(page.held.value).toEqual(held);
  page.undoNewTrip();
  expect(page.made.value).toBe(made);
});

test("a tax change reaches placed orders and unsold items, and the level is remembered", async () => {
  const page = await open(), key = hold(page, "Enchanted Mycelium"), order = placeNamed(page, "Nether Star");
  const shown = () => page.shown.value.chosen.find((flip) => flip.id === order.id)!, offer = () => page.routeOf(page.holdings.get(key)!)!;
  const before = offer().each;
  page.flipperLevel.value = 2;
  expect(offer().each).toBeGreaterThan(before);
  expect(shown().expected!).toBeGreaterThan(order.expected!);
  page.moment.value = "derpy";
  await vi.waitUntil(() => page.market.value.taxTimes === 4);
  expect(shown().net).toBeCloseTo(order.sell * 0.96, 6);
  expect(shown().buy).toBe(order.buy);
  await nextTick();
  expect((await open()).flipperLevel.value).toBe(2);
});

test("an ordered item without a current price says so, and is not called outbid", async () => {
  const page = await open(), order = placeNamed(page, "Enchanted Mycelium");
  expect(page.hasPrice(order.id)).toBe(true);
  const { [order.id]: _, ...book } = page.quotes.value.book;
  page.quotes.value = { ...page.quotes.value, book, flips: page.quotes.value.flips.filter((quote) => quote.id !== order.id) };
  expect(page.hasPrice(order.id)).toBe(false);
  expect(page.isOutbid(order)).toBe(false);
  expect(page.shown.value.chosen.some((flip) => flip.id === order.id)).toBe(true);
});
