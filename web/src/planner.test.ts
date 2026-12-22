import { expect, test } from "vitest";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { atPrice, findItems, highestBuy, makePlan, movedMarket, NPC_LIMIT, type Approach, type Market } from "./planner";
import moves from "./preview-moves.json";

const market = { ...frozen, fills } as unknown as Market;
const approaches: Approach[] = ["steady", "npc", "profit"];
const trips = [
  { coins: 1000, slots: 21, hours: 10 },
  { coins: 300, slots: 14, hours: 8 },
  { coins: 5, slots: 3, hours: 1 },
  { coins: 1, slots: 1, hours: 0.5 },
  { coins: 1000, slots: 7, hours: 4 },
  { coins: 100000, slots: 28, hours: 48 },
];

/** A market of made-up items bought at 100, so results can be checked by hand. Each trades 1,000 an hour. */
interface Example { exit?: "npc" | "offer"; sell: number; bought?: number; sold?: number; past?: number; pastSell?: number }
function exampleMarket(items: Record<string, Example>): Market {
  const dates = Array.from({ length: 70 }, (_, day) => new Date(Date.UTC(2026, 9, 1 + day)).toISOString().slice(0, 10));
  const always = (share: number) => ({ nothing: [0.1, 0.1], everything: [0.6, 0.6], share: [share, share] });
  const each = <Value>(value: (item: Example) => Value) => Object.fromEntries(Object.entries(items).map(([id, item]) => [id, value(item)]));
  return {
    taken: Date.UTC(2026, 9, 71), dates, tiers: {},
    flips: Object.entries(items).map(([id, { exit = "offer", sell }]) => {
      const net = exit === "npc" ? sell : sell * 0.98875;
      return { id, name: id, buy: 100, sells: 1000, buys: 1000, cap: 71680, exit, sell, net, margin: net / 100 - 1 };
    }),
    history: each(({ past = 100 }) => dates.map(() => past)),
    asks: each(({ sell, pastSell = sell }) => dates.map(() => pastSell)),
    book: each(({ sell }) => [[[99.9, 500]], [[sell + 0.1, 500]]]),
    fills: { hours: [0.5, 48], averages: { buy: always(0.7), sell: always(0.6), npc: always(0.8) }, items: each(({ bought = 0.8, sold = 0.5 }) => ({ buy: always(bought), sell: always(sold), npc: always(bought) })) },
  };
}
const find = (approach: Approach, from: Market, trip: (typeof trips)[number], id: string) => {
  const plan = makePlan(approach, findItems(from, trip), trip);
  return [...plan.chosen, ...plan.rest].find((flip) => flip.id === id || flip.name === id)!;
};
const small = { coins: 1000, slots: 21, hours: 10 };

test.each(trips)("every plan respects coins, slots and the NPC limit: %o", (trip) => {
  const items = findItems(market, trip);
  for (const approach of approaches) {
    const plan = makePlan(approach, items, trip);
    expect(plan.cost).toBeLessThanOrEqual(trip.coins * 1e6);
    expect(plan.chosen.length).toBeLessThanOrEqual(trip.slots);
    expect(plan.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
    expect(plan.chosen.length + plan.rest.length).toBe(items.length);
    // One row per item, even when it could sell both ways.
    expect(new Set([...plan.chosen, ...plan.rest].map((flip) => flip.id)).size).toBe(items.length);
    expect(plan.chosen.some((flip) => flip.exit === "offer" && flip.move && flip.move.by > 0)).toBe(false);
    expect(plan.chosen.every((flip) => flip.expected! > 0)).toBe(true);
    if (approach !== "profit") expect(plan.chosen.every((flip) => flip.low! > 0)).toBe(true);
    if (approach === "npc") expect(plan.chosen.every((flip) => flip.exit === "npc")).toBe(true);
  }
});

test("totals for 1B coins, 21 slots and 10 hours", () => {
  const trip = trips[0]!;
  const totals = approaches.map((approach) => {
    const plan = makePlan(approach, findItems(market, trip), trip);
    return [plan.chosen.length, plan.cost, plan.expected, plan.low, plan.profit].map((value) => (value > 1000 ? Math.round(value / 1e5) / 10 : value));
  });
  // Orders, cost, expected profit, if prices drop, if it all sells. Without fill estimates the last two were 62 and 79.4, 41.9 and 41.9, 35.9 and 100.
  expect(totals).toEqual([[21, 674.6, 50, 63.4, 82.8], [12, 458.1, 28.8, 41.9, 41.9], [21, 748.7, 61.5, 47.6, 105.1]]);
});

test("expected profit counts what fills, what sells, and leftovers going to the top buy order", () => {
  const items = findItems(exampleMarket({ offer: { sell: 120 }, npc: { exit: "npc", sell: 110, bought: 0.9 } }), small);
  const [offer, npc] = items.map((item) => item.exits[0]!);
  // 500 units ordered, 400 bought, 200 sold at 118.65 after tax, 200 sold back at 99.9 less tax.
  expect(offer).toMatchObject({ units: 500, likely: 400 });
  expect(offer!.expected).toBeCloseTo(200 * 118.65 + 200 * 99.9 * 0.98875 - 400 * 100, 6);
  // An NPC takes everything that was bought.
  expect(npc).toMatchObject({ units: 500, likely: 450, sold: 1 });
  expect(npc!.expected).toBeCloseTo(450 * 10, 6);
});

test("fill estimates follow the trip length, with a straight line between listed hours", () => {
  const kraken = fills.items.SHARD_KRAKEN, at = (hours: number) => findItems(market, { ...trips[0]!, hours }).find((item) => item.name === "Shard Kraken")!.exits[0]!;
  const ten = fills.hours.indexOf(10), four = fills.hours.indexOf(4);
  expect(at(10)).toMatchObject({ bought: kraken.buy.share[ten], nothing: kraken.buy.nothing[ten], everything: kraken.buy.everything[ten], sold: kraken.sell.share[ten] });
  expect(at(5).bought).toBeCloseTo((kraken.buy.share[four]! + kraken.buy.share[four + 1]!) / 2, 10);
  expect(at(0.5).bought).toBe(kraken.buy.share[0]);
  expect(at(48).bought).toBe(kraken.buy.share.at(-1));
});

test("an item without its own estimate gets the average", () => {
  const example = exampleMarket({ known: { sell: 120 }, unknown: { sell: 120 } });
  delete example.fills.items.unknown;
  expect(findItems(example, small).find((item) => item.id === "unknown")!.exits[0]).toMatchObject({ bought: 0.7, sold: 0.6 });
});

test("Highest profit prefers orders that fill over bigger ones that rarely do", () => {
  const example = exampleMarket({ rarelyFills: { sell: 125, bought: 0.3 }, fills: { sell: 115, bought: 0.9 } });
  const plan = makePlan("profit", findItems(example, small), { ...small, slots: 1 });
  expect(plan.chosen.map((flip) => flip.id)).toEqual(["fills"]);
  expect(plan.rest[0]!.profit).toBeGreaterThan(plan.chosen[0]!.profit);
});

test("sell offers need 3%, or 5% for trips over 24 hours, and NPC sales 2%", () => {
  const example = exampleMarket({ thin: { sell: 103.7 }, middling: { sell: 105.2 }, npc: { exit: "npc", sell: 102.5 } });
  const why = (hours: number, id: string) => find("profit", example, { ...small, hours }, id).why;
  expect(why(10, "thin")).toBe("Margin under 3%");
  expect([find("profit", example, small, "middling").group, find("profit", example, { ...small, hours: 24 }, "middling").group]).toEqual(["buy", "buy"]);
  expect(why(24.5, "middling")).toBe("Margin under 5%");
  expect([10, 48].map((hours) => find("profit", example, { ...small, hours }, "npc").group)).toEqual(["buy", "buy"]);
});

test("a flip that is expected to lose on leftovers is never picked, and limits the price", () => {
  // 3.3% margin, but only 15% sells, and selling the rest back costs 1.2% in tax and spread.
  const example = exampleMarket({ slow: { sell: 104.5, sold: 0.15 }, slowButWide: { sell: 115, sold: 0.15 } });
  for (const approach of ["steady", "profit"] as const) {
    expect(find(approach, example, small, "slow")).toMatchObject({ group: "next", why: "Too few would sell" });
    const flip = find(approach, example, small, "slowButWide"), limit = highestBuy(flip, approach);
    expect(flip.group).toBe("buy");
    expect(atPrice(flip, limit).expected).toBeGreaterThanOrEqual(0);
    expect(atPrice(flip, limit + 0.2).expected).toBeLessThan(0);
    expect(atPrice(flip, limit + 0.2).margin).toBeGreaterThan(0.03);
  }
});

test("a recent rise rules out a sell offer, but not a fall or an NPC sale", () => {
  const example = exampleMarket({ rose: { sell: 120, past: 70 }, fell: { sell: 120, past: 140 }, npc: { exit: "npc", sell: 120, past: 70 } });
  expect(find("profit", example, small, "rose")).toMatchObject({ group: "avoid", why: "Up 43% in two weeks" });
  expect(find("profit", example, small, "fell").group).toBe("buy");
  expect(find("profit", example, small, "npc").group).toBe("buy");
});

test("usual margins only leaves out sell offers well above their typical margin", () => {
  // Bought at 100: 120 is 18.7% after tax, 115 is 13.7% and 108 is 6.8%.
  const example = exampleMarket({ usual: { sell: 120 }, bitHigh: { sell: 120, pastSell: 115 }, spike: { sell: 120, pastSell: 108 }, npcSpike: { exit: "npc", sell: 120, past: 118 } });
  const groups = (usualOnly: boolean) => {
    const { chosen, rest } = makePlan("profit", findItems(example, small), small, { usualOnly });
    return Object.fromEntries([...chosen, ...rest].map((flip) => [flip.id, flip.group === "buy" ? "buy" : flip.why]));
  };
  expect(groups(false)).toEqual({ usual: "buy", bitHigh: "buy", spike: "buy", npcSpike: "buy" });
  expect(groups(true)).toEqual({ usual: "buy", bitHigh: "buy", spike: "Unusually high margin", npcSpike: "buy" });
});

test("usual margins only falls back to an item's NPC sale", () => {
  const example = exampleMarket({ spike: { sell: 120, pastSell: 108 } });
  example.flips.push({ ...example.flips[0]!, exit: "npc", sell: 105, net: 105, margin: 0.05 });
  const exit = (usualOnly: boolean) => makePlan("profit", findItems(example, small), small, { usualOnly }).chosen.map((flip) => flip.exit);
  expect([exit(false), exit(true)]).toEqual([["offer"], ["npc"]]);
});

test("totals with usual margins only", () => {
  const totals = approaches.map((approach) => {
    const plan = makePlan(approach, findItems(market, trips[0]!), trips[0]!, { usualOnly: true });
    return [plan.chosen.length, Math.round(plan.expected / 1e5) / 10];
  });
  expect(totals).toEqual([[17, 39.1], [12, 28.8], [21, 54.2]]);
});

test("Chimera I is held back by its margin, not its one-month fall", () => {
  const flip = find("profit", market, trips[0]!, "Chimera I");
  expect(flip.move!.by).toBeLessThan(-0.2);
  expect(flip).toMatchObject({ group: "next", why: "Margin under 3%" });
});

test("a skipped item leaves the plan and says so", () => {
  const trip = trips[0]!, items = findItems(market, trip);
  const first = makePlan("steady", items, trip).chosen[0]!.id;
  const plan = makePlan("steady", items, trip, { skipped: new Set([first]) });
  expect(plan.chosen.some((flip) => flip.id === first)).toBe(false);
  expect(plan.rest.find((flip) => flip.id === first)?.why).toBe("You skipped this");
});

test("orders are listed by expected profit", () => {
  for (const approach of approaches) {
    const { chosen, rest } = makePlan(approach, findItems(market, trips[0]!), trips[0]!);
    for (const list of [chosen, rest]) {
      const expected = list.map((flip) => Number(flip.expected));
      expect(expected[0]).toBeGreaterThan(0);
      expect(expected).toEqual([...expected].sort((a, b) => b - a));
    }
  }
});

test("a price below the listed one has no estimate, because it starts behind the top buy order", () => {
  const flip = find("steady", market, trips[0]!, "Shard Kraken");
  expect(atPrice(flip, flip.buy)).toEqual(flip);
  const lower = atPrice(flip, flip.buy - 0.1), higher = atPrice(flip, flip.buy + 100);
  expect([lower.likely, lower.expected]).toEqual([null, null]);
  expect(lower.profit).toBeGreaterThan(flip.profit);
  expect(higher.likely).toBe(flip.likely);
  expect(higher.expected).toBeLessThan(flip.expected!);
  expect(atPrice(lower, flip.buy)).toEqual(flip);
});

test.each([0.5, 10, 24, 48])("the price limit is where the planner stops picking a flip: %d hours", (hours) => {
  const trip = { ...trips[0]!, hours };
  for (const approach of approaches)
    for (const flip of makePlan(approach, findItems(market, trip), trip).chosen) {
      const limit = highestBuy(flip, approach), at = atPrice(flip, limit), over = atPrice(flip, limit + 0.2);
      const least = flip.exit === "npc" ? 0.02 : hours > 24 ? 0.05 : 0.03;
      expect(limit).toBeGreaterThanOrEqual(flip.buy);
      expect(at.margin).toBeGreaterThanOrEqual(least);
      expect(at.expected).toBeGreaterThan(0);
      if (approach !== "profit") expect(at.low).toBeGreaterThanOrEqual(0);
      expect(over.margin < least || (approach !== "profit" && over.low! < 0)).toBe(true);
    }
});

test("a placed order keeps its price, units and room when prices and settings change", () => {
  const trip = trips[0]!, order = { ...makePlan("steady", findItems(market, trip), trip).chosen[0]!, placedAt: market.taken };
  const placed = new Map([[order.id, order]]), later = movedMarket(market, moves, 20);
  for (const next of [trip, { coins: 1000, slots: 5, hours: 2 }])
    for (const approach of approaches) {
      const plan = makePlan(approach, findItems(later, next), next, { placed });
      expect(plan.chosen.find((flip) => flip.id === order.id)).toEqual(order);
      expect(plan.rest.some((flip) => flip.id === order.id)).toBe(false);
      expect(plan.chosen.length).toBeLessThanOrEqual(next.slots);
      expect(plan.cost).toBeLessThanOrEqual(next.coins * 1e6);
      expect(plan.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
    }
});
