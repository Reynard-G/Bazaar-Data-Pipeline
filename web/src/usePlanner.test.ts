import { expect, test, vi } from "vitest";
import { atPrice } from "./planner";
import { fetchPrices, moment } from "./preview";
import { load, quotes, trip, usePlanner } from "./usePlanner";

await load(fetchPrices);

const { shown, plans, best, placed, checkedPrices, isOutbid, topBuy, oldPrice, checkPrice, place, replace, undoPlaced } = usePlanner();
const picks = () => shown.value.chosen.map((flip) => [flip.id, flip.units]);

test("a typed price never switches the recommended approach", () => {
  const mycelium = shown.value.chosen.find((flip) => flip.name === "Enchanted Mycelium")!, others = picks();
  expect(best.value.approach).toBe("steady");
  // Over half as much again, this order loses enough to drop Balanced below NPC only.
  checkPrice(mycelium, mycelium.buy * 1.5);
  expect(shown.value.low).toBeLessThan(plans.value.find((plan) => plan.approach === "npc")!.low);
  expect(best.value.approach).toBe("steady");
  expect(shown.value.approach).toBe("steady");
  expect(picks()).toEqual(others);
  checkedPrices.clear();
});

test("the total leaves out an order typed below the listed price", () => {
  const mycelium = shown.value.chosen.find((flip) => flip.name === "Enchanted Mycelium")!, before = shown.value.expected;
  checkPrice(mycelium, mycelium.buy * 0.99);
  expect(shown.value.chosen.find((flip) => flip.id === mycelium.id)!.expected).toBeNull();
  expect(shown.value.expected).toBeCloseTo(before - mycelium.expected!, 0);
  checkedPrices.clear();
});

test("a session of placing, updating and moving orders", async () => {
  const start = picks(), totals = plans.value.map((plan) => plan.low);

  // Working through the plan as suggested changes nothing else, including the approach comparison.
  for (let order = 0; order < 5; order++) {
    place(shown.value.chosen.find((flip) => !placed.has(flip.id))!);
    expect(picks()).toEqual(start);
    expect(shown.value.low).toBeCloseTo(Math.max(...totals), 0);
  }
  expect([...placed.keys()]).toEqual(start.slice(0, 5).map(([id]) => id));

  // A price from the game changes that order only.
  const next = shown.value.chosen.find((flip) => !placed.has(flip.id))!;
  checkPrice(next, next.buy * 1.01);
  expect(shown.value.chosen.find((flip) => flip.id === next.id)!.profit).toBeLessThan(next.profit);
  expect(picks()).toEqual(start);

  // New prices replace typed ones whose listed price moved, but never the price already paid.
  const paid = [...placed.values()].map((order) => order.buy), listed = topBuy(next.id), before = quotes.value.taken;
  moment.value = "later";
  await vi.waitUntil(() => quotes.value.taken > before);
  expect(checkedPrices.has(next.id)).toBe(topBuy(next.id) === listed);
  checkedPrices.clear();
  for (const order of placed.values()) expect(shown.value.chosen).toContainEqual(order);
  expect([...placed.values()].map((order) => order.buy)).toEqual(paid);
  expect(shown.value.chosen.some((flip) => oldPrice(flip))).toBe(true);

  // Moving an outbid order puts it back in first place, so its estimate applies again at the new price.
  const outbid = [...placed.values()].find(isOutbid)!;
  replace(outbid);
  expect(placed.get(outbid.id)!.buy).toBeCloseTo(topBuy(outbid.id) + 0.1, 5);
  expect(placed.get(outbid.id)!.likely).toBe(outbid.likely);
  expect(placed.get(outbid.id)!.expected).toBeLessThan(outbid.expected!);
  expect(atPrice(placed.get(outbid.id)!, outbid.buy).expected).toBeNull();
  expect(isOutbid(placed.get(outbid.id)!)).toBe(false);

  // Changing the trip keeps placed orders. Undoing one hands it back to the market price.
  trip.coins = 500;
  for (const id of placed.keys()) expect(shown.value.chosen.some((flip) => flip.id === id)).toBe(true);
  undoPlaced(outbid.id);
  expect(placed.has(outbid.id)).toBe(false);
  expect(shown.value.chosen.find((flip) => flip.id === outbid.id)?.buy).not.toBe(outbid.buy);
});
