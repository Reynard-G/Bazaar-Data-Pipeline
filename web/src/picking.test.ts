import { expect, test, vi } from "vitest";
import { nextTick } from "vue";
import { NPC_LIMIT, NPC_LIMIT_USED } from "./planner";
import { open, type Page } from "./testPage";

const ids = (page: Page) => page.shown.value.chosen.map((flip) => flip.id);
const inList = (page: Page) => [...page.shown.value.chosen, ...page.shown.value.rest];
const outside = (page: Page) => page.shown.value.rest.find((flip) => flip.why === NPC_LIMIT_USED)!;

test("placing an order from the plan stays on it and leaves the others alone", async () => {
  const page = await open(), plan = ids(page), third = page.shown.value.chosen[2]!;
  page.pickedId.value = third.id;
  page.place(third);
  expect(page.current.value!.id).toBe(third.id);
  expect(ids(page)).toEqual(plan);
});

test("placing an item outside the plan remakes the rest to fit around it", async () => {
  const page = await open(), pick = outside(page);
  page.place(pick);
  expect(page.current.value).toMatchObject({ id: pick.id, group: "buy" });
  expect(page.shown.value.chosen.map((flip) => flip.id)).toContain(pick.id);
  expect(page.shown.value.cost).toBeLessThanOrEqual(page.trip.coins * 1e6);
  expect(page.shown.value.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
  await nextTick();
  const again = await open();
  expect(ids(again)).toEqual(ids(page));
  expect([...again.placed.keys()]).toEqual([pick.id]);
});

test("undoing it brings the first plan back", async () => {
  const page = await open(), plan = ids(page), pick = outside(page);
  page.place(pick);
  expect(ids(page)).not.toEqual(plan);
  page.undoPlaced(pick.id);
  expect(ids(page)).toEqual(plan);
});

test("items outside the plan shrink to what placed orders leave, until none fit", async () => {
  const page = await open(), pick = outside(page), full = pick.units;
  expect(page.fits(pick)).toBe(true);
  page.place(page.shown.value.chosen.find((flip) => flip.name === "Enchanted Ancient Claw")!);
  const left = outside(page);
  expect(page.shown.value.rest.find((flip) => flip.id === pick.id)!.units).toBeLessThan(full);
  page.place(left);
  const more = page.shown.value.rest.filter((flip) => flip.exit === "npc" && !page.fits(flip));
  expect(more.length).toBeGreaterThan(0);
});

test("a skipped or left-alone item can still be placed", async () => {
  const page = await open(), first = page.shown.value.chosen[0]!;
  page.toggleSkipped(first.id);
  page.place(page.shown.value.rest.find((flip) => flip.id === first.id)!);
  expect(page.skipped.has(first.id)).toBe(false);
  page.place(page.shown.value.rest.find((flip) => flip.name === "Chimera I")!);
  expect(page.placed.size).toBe(2);
});

test("a price typed for an item outside the plan is the one it is placed at", async () => {
  const page = await open(), { id, buy } = outside(page);
  page.checkPrice(outside(page), buy + 5);
  page.place(page.shown.value.rest.find((flip) => flip.id === id)!);
  expect(page.placed.get(id)!.buy).toBeCloseTo(buy + 5, 5);
});

test("only placed and unsold orders use coins, and only today's sales use the NPC limit", async () => {
  const page = await open(), order = page.shown.value.chosen.find((flip) => flip.exit === "npc")!;
  const used = () => [page.usedCoins.value, page.npcSoldToday.value];
  expect(used()).toEqual([0, 0]);
  page.place(order);
  expect(used()).toEqual([order.cost, 0]);
  page.collect(order.id);
  expect(used()).toEqual([order.cost, 0]);
  page.sell([...page.holdings.keys()][0]!);
  expect(used()).toEqual([0, order.units * order.sell]);
});

test("skipping an item stays on it", async () => {
  const page = await open(), { id } = page.shown.value.chosen[2]!;
  page.toggleSkipped(id);
  expect(page.current.value!.id).toBe(id);
});

test("typing fewer units changes that order only, and it is placed at that size", async () => {
  const page = await open(), order = page.shown.value.chosen[0]!, others = () => page.shown.value.chosen.slice(1).map((flip) => [flip.id, flip.units]), before = others();
  const now = () => page.shown.value.chosen.find((flip) => flip.id === order.id)!;
  page.checkUnits(order, 1000);
  expect(now()).toMatchObject({ units: 1000, cost: 1000 * order.buy });
  expect(now().expected).toBeCloseTo((order.expected! * 1000) / order.units, 3);
  expect(page.suggestedUnits(now())).toBe(order.units);
  await nextTick();
  expect((await open()).shown.value.chosen.find((flip) => flip.id === order.id)!.units).toBe(1000);
  page.place(now());
  expect(page.placed.get(order.id)!.units).toBe(1000);
  expect(page.usedCoins.value).toBeCloseTo(1000 * order.buy, 3);
  expect(others()).toEqual(before);
  page.undoPlaced(order.id);
  expect(now().units).toBe(order.units);
});

test("units stay within a day's order size and what is left", async () => {
  const page = await open(), order = page.shown.value.chosen[0]!, now = () => inList(page).find((flip) => flip.id === order.id)!;
  page.checkUnits(order, 1e9);
  expect(now().units).toBe(page.mostUnits(order));
  expect(now().cost).toBeLessThanOrEqual(page.trip.coins * 1e6);
  page.place(now());
  // It took more than the plan gave it, so the others make way.
  expect(page.shown.value.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
  expect(page.shown.value.cost).toBeLessThanOrEqual(page.trip.coins * 1e6);
});

test("typed units also work outside the plan, and outlast a price update", async () => {
  const page = await open(), { id } = outside(page), now = () => inList(page).find((flip) => flip.id === id)!;
  page.checkUnits(now(), 50);
  page.checkPrice(now(), now().buy + 1);
  const before = page.quotes.value.taken;
  page.moment.value = "later";
  await vi.waitUntil(() => page.quotes.value.taken > before);
  expect(now().units).toBe(50);
  page.place(now());
  expect(page.placed.get(id)!.units).toBe(50);
});
