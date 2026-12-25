import { expect, test } from "vitest";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { atPrice, findItems, highestBuy, makePlan, movedMarket, NPC_LIMIT, OFFER_LIMIT, recommend, taxed, unusualPrice, waysToSell, type Approach, type Flip, type Holding, type Market, type Way } from "./planner";
import moves from "./preview-moves.json";

const market = taxed({ ...frozen, fills, taxTimes: 1 } as unknown as Market, 1);
const approaches: Approach[] = ["steady", "npc", "profit"];
const trips = [
  { coins: 1000, slots: 21 },
  { coins: 300, slots: 14 },
  { coins: 5, slots: 3 },
  { coins: 1, slots: 1 },
  { coins: 1000, slots: 7 },
  { coins: 100000, slots: 28 },
];

/** A market of made-up items bought at 100, so results can be checked by hand. Each trades 1,000 an hour. */
interface Example { exit?: "npc" | "offer"; sell: number; trades?: number; bought?: number; sold?: number; past?: number; pastSell?: number }
function exampleMarket(items: Record<string, Example>): Market {
  const dates = Array.from({ length: 70 }, (_, day) => new Date(Date.UTC(2026, 9, 1 + day)).toISOString().slice(0, 10));
  const always = (share: number) => ({ nothing: [0.1], everything: [0.6], share: [share] });
  const each = <Value>(value: (item: Example) => Value) => Object.fromEntries(Object.entries(items).map(([id, item]) => [id, value(item)]));
  return {
    taken: Date.UTC(2026, 9, 71), dates, taxTimes: 1, kept: 0.98875,
    flips: Object.entries(items).map(([id, { exit = "offer", sell, trades = 1000 }]) => {
      const net = exit === "npc" ? sell : sell * 0.98875;
      return { id, name: id, buy: 100, sells: trades, buys: 2000, cap: 71680, exit, sell, net, margin: net / 100 - 1 };
    }),
    history: each(({ past = 100 }) => dates.map(() => past)),
    asks: each(({ sell, pastSell = sell }) => dates.map(() => pastSell)),
    book: each(({ sell }) => [[[99.9, 500]], [[sell + 0.1, 500]]]),
    fills: { first_day: dates[0]!, last_day: dates.at(-1)!, hours: [24], averages: { buy: always(0.7), sell: always(0.6), npc: always(0.8) }, items: each(({ bought = 0.8, sold = 0.5 }) => ({ buy: always(bought), sell: always(sold), npc: always(bought) })) },
  };
}
const find = (approach: Approach, from: Market, trip: (typeof trips)[number], id: string) => {
  const plan = makePlan(approach, findItems(from, trip), trip);
  return [...plan.chosen, ...plan.rest].find((flip) => flip.id === id || flip.name === id)!;
};
const small = { coins: 1000, slots: 21 };

test.each(trips)("every plan respects coins, slots and the game’s limits: %o", (trip) => {
  const items = findItems(market, trip);
  for (const approach of approaches) {
    const plan = makePlan(approach, items, trip);
    expect(plan.cost).toBeLessThanOrEqual(trip.coins * 1e6);
    expect(plan.chosen.length).toBeLessThanOrEqual(trip.slots);
    expect(plan.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
    expect(plan.chosen.reduce((total, flip) => total + (flip.exit === "offer" ? flip.units * flip.sell : 0), 0)).toBeLessThanOrEqual(OFFER_LIMIT);
    expect(plan.chosen.length + plan.rest.length).toBe(items.length);
    // One row per item, even when it could sell both ways.
    expect(new Set([...plan.chosen, ...plan.rest].map((flip) => flip.id)).size).toBe(items.length);
    expect(plan.chosen.some((flip) => flip.exit === "offer" && flip.move)).toBe(false);
    expect(plan.chosen.every((flip) => flip.expected! > 0)).toBe(true);
    if (approach !== "profit") expect(plan.chosen.every((flip) => flip.low! > 0)).toBe(true);
    if (approach === "npc") expect(plan.chosen.every((flip) => flip.exit === "npc")).toBe(true);
  }
});

test("totals for 1B coins and 21 slots", () => {
  const trip = trips[0]!;
  const totals = approaches.map((approach) => {
    const plan = makePlan(approach, findItems(market, trip), trip);
    return [plan.chosen.length, plan.cost, plan.expected, plan.low, plan.profit].map((value) => (value > 1000 ? Math.round(value / 1e5) / 10 : value));
  });
  // Orders, cost, expected profit, if prices drop, if it all sells.
  expect(totals).toEqual([[14, 978.3, 72.1, 93.4, 134.7], [9, 456.4, 29.9, 43.6, 43.6], [20, 1000, 82.4, 60.8, 147.9]]);
});

test("expected profit counts what fills, what sells, and leftovers going to the top buy order", () => {
  const items = findItems(exampleMarket({ offer: { sell: 120 }, npc: { exit: "npc", sell: 110, bought: 0.9 } }), small);
  const [offer, npc] = items.map((item) => item.exits[0]!);
  // 5% of a day's 24,000 trades: 1,200 units ordered, 960 bought, 480 sold at 118.65 after tax, 480 sold back at 99.9 less tax.
  expect(offer).toMatchObject({ units: 1200, likely: 960 });
  expect(offer!.expected).toBeCloseTo(480 * 118.65 + 480 * 99.9 * 0.98875 - 960 * 100, 6);
  // An NPC takes everything that was bought.
  expect(npc).toMatchObject({ units: 1200, likely: 1080, sold: 1 });
  expect(npc!.expected).toBeCloseTo(1080 * 10, 6);
});

test("fill estimates are for orders left up for a day", () => {
  const kraken = fills.items.SHARD_KRAKEN, day = fills.hours.indexOf(24);
  expect(findItems(market, trips[0]!).find((item) => item.name === "Shard Kraken")!.exits[0]).toMatchObject({ bought: kraken.buy.share[day], nothing: kraken.buy.nothing[day], everything: kraken.buy.everything[day], sold: kraken.sell.share[day] });
});

test("an item without its own estimate gets the average", () => {
  const example = exampleMarket({ known: { sell: 120 }, unknown: { sell: 120 } });
  delete example.fills.items.unknown;
  expect(findItems(example, small).find((item) => item.id === "unknown")!.exits[0]).toMatchObject({ bought: 0.7, sold: 0.6 });
});

test.each([["profit", "offer"], ["npc", "npc"]] as const)("%s prefers orders that fill over bigger ones that rarely do", (approach, exit) => {
  const example = exampleMarket({ rarelyFills: { exit, sell: 125, bought: 0.3 }, fills: { exit, sell: 115, bought: 0.9 } });
  const plan = makePlan(approach, findItems(example, small), { ...small, slots: 1 });
  expect(plan.chosen.map((flip) => flip.id)).toEqual(["fills"]);
  expect(plan.rest[0]!.profit).toBeGreaterThan(plan.chosen[0]!.profit);
});

const recommended = (trip: (typeof trips)[number], npcSales = 0, from = market) => {
  const items = findItems(from, trip), held = { slots: 0, coins: 0, npcSales, offers: 0 };
  return recommend(approaches.map((approach) => makePlan(approach, items, trip, { held })), trip).approach;
};
const mostCoins = (slots: number) => [50, 100, 200, 300, 400, 500, 600, 800, 1000, 1100].filter((coins) => recommended({ coins, slots }) === "npc").at(-1) ?? 0;

test("NPC only is recommended up to the budgets where it earned the most", () => {
  expect([14, 21, 28].map(mostCoins)).toEqual([100, 100, 100]);
});

test("NPC only isn't recommended when nothing sells to an NPC, or unsold items use up the limit", () => {
  const trip = { coins: 100, slots: 14 };
  expect(recommended(trip, 0, exampleMarket({ offer: { sell: 120 } }))).toBe("steady");
  expect([0, 400e6, NPC_LIMIT].map((waiting) => recommended(trip, waiting))).toEqual(["npc", "npc", "steady"]);
});

test("sell offers need 3%, and NPC sales 2%", () => {
  const example = exampleMarket({ thin: { sell: 103.7 }, middling: { sell: 105.2 }, npc: { exit: "npc", sell: 102.5 }, thinNpc: { exit: "npc", sell: 101.5 } });
  const why = (id: string) => find("profit", example, small, id).why;
  expect([why("thin"), why("thinNpc")]).toEqual(["Margin under 3%", "Margin under 2%"]);
  expect([find("profit", example, small, "middling").group, find("profit", example, small, "npc").group]).toEqual(["buy", "buy"]);
});

test("sell offers need 500 trades an hour, and NPC sales don't", () => {
  const example = exampleMarket({ busy: { sell: 120, trades: 500 }, slow: { sell: 120, trades: 499 }, slowNpc: { exit: "npc", sell: 110, trades: 499 } });
  expect([find("profit", example, small, "busy").group, find("profit", example, small, "slowNpc").group]).toEqual(["buy", "buy"]);
  expect(find("profit", example, small, "slow")).toMatchObject({ group: "next", why: "Under 500 trades an hour" });
  // A slow item can still go to an NPC.
  example.flips.push({ ...example.flips[1]!, exit: "npc", sell: 105, net: 105, margin: 0.05 });
  expect(find("steady", example, small, "slow")).toMatchObject({ group: "buy", exit: "npc" });
});

/** A flip whose price stood at 100 (to buy) and 120 (to sell) until yesterday, with today's top buy order and lowest sell offer. */
function changedToday(exit: "npc" | "offer", topBuy: number, lowestSell: number, yesterday = [100, 120]) {
  const example = exampleMarket({ item: { exit, sell: 120 } });
  example.history.item!.splice(-1, 1, yesterday[0]!);
  example.asks.item!.splice(-1, 1, yesterday[1]!);
  example.book.item = [[[topBuy, 500]], [[lowestSell, 500]]];
  return unusualPrice(example, { id: "item", exit });
}
test("a price 15% from usual gets a note, if that's new since yesterday", () => {
  expect(changedToday("offer", 100, 144)).toEqual({ side: "sell", by: expect.closeTo(0.2), warn: true });
  expect(changedToday("offer", 100, 96)).toEqual({ side: "sell", by: expect.closeTo(-0.2), warn: false });
  expect(changedToday("npc", 80, 120)).toEqual({ side: "buy", by: expect.closeTo(-0.2), warn: true });
  // Too small, already so yesterday, or a side that said nothing about profit.
  expect([changedToday("offer", 100, 137), changedToday("offer", 100, 103), changedToday("offer", 100, 144, [100, 130]), changedToday("npc", 120, 120), changedToday("npc", 100, 150), changedToday("offer", 80, 120)]).toEqual(Array(6).fill(null));
});

test("a price gets no note without yesterday's price or ten days of them", () => {
  const example = exampleMarket({ item: { sell: 120 } }), note = () => unusualPrice(example, { id: "item", exit: "offer" });
  example.book.item = [[[100, 500]], [[150, 500]]];
  expect(note()).not.toBeNull();
  const { asks, dates } = example;
  example.asks = { item: asks.item!.map((ask, day) => (day < asks.item!.length - 9 ? null : ask)) };
  expect(note()).toBeNull();
  Object.assign(example, { asks, dates: dates.map((_, day) => dates[day - 1] ?? "2026-09-30") });
  expect(note()).toBeNull();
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

test("a 20% rise or fall rules out a sell offer, but not an NPC sale", () => {
  const example = exampleMarket({ rose: { sell: 120, past: 70 }, fell: { sell: 120, past: 140 }, slipped: { sell: 120, past: 120 }, npc: { exit: "npc", sell: 120, past: 70 }, npcFell: { exit: "npc", sell: 120, past: 140 } });
  expect(find("profit", example, small, "rose")).toMatchObject({ group: "avoid", why: "Up 43% in two weeks" });
  expect(find("profit", example, small, "fell")).toMatchObject({ group: "avoid", why: "Down 29% in two weeks" });
  // 120 to 100 is a 17% fall, which is under the cutoff.
  for (const id of ["slipped", "npc", "npcFell"]) expect(find("profit", example, small, id).group).toBe("buy");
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
  expect(totals).toEqual([[8, 42.3], [9, 29.9], [16, 62.8]]);
});

test("Chimera I is left alone after its one-month fall", () => {
  expect(find("profit", market, trips[0]!, "Chimera I")).toMatchObject({ group: "avoid", why: "Down 34% in a month" });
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

test("the price limit is where the planner stops picking a flip", () => {
  const trip = trips[0]!;
  for (const approach of approaches)
    for (const flip of makePlan(approach, findItems(market, trip), trip).chosen) {
      const limit = highestBuy(flip, approach), at = atPrice(flip, limit), over = atPrice(flip, limit + 0.2);
      const least = flip.exit === "npc" ? 0.02 : 0.03;
      expect(limit).toBeGreaterThanOrEqual(flip.buy);
      expect(at.margin).toBeGreaterThanOrEqual(least);
      expect(at.expected).toBeGreaterThan(0);
      if (approach !== "profit") expect(at.low).toBeGreaterThanOrEqual(0);
      expect(over.margin < least || (approach !== "profit" && over.low! < 0)).toBe(true);
    }
});

test("a placed order keeps its price, units and room when prices and settings change", () => {
  const trip = trips[0]!, order = { ...makePlan("steady", findItems(market, trip), trip).chosen[0]!, placedAt: market.taken };
  const placed = new Map([[order.id, order]]), later = taxed(movedMarket(market, moves, 20), 1);
  for (const next of [trip, { coins: 1000, slots: 5 }])
    for (const approach of approaches) {
      const plan = makePlan(approach, findItems(later, next), next, { placed });
      expect(plan.chosen.find((flip) => flip.id === order.id)).toEqual(order);
      expect(plan.rest.some((flip) => flip.id === order.id)).toBe(false);
      expect(plan.chosen.length).toBeLessThanOrEqual(next.slots);
      expect(plan.cost).toBeLessThanOrEqual(next.coins * 1e6);
      expect(plan.npcSales).toBeLessThanOrEqual(NPC_LIMIT);
    }
});

const holdingOf = (flip: Flip, change: Partial<Holding> = {}): Holding => ({ key: "one", order: { ...flip, placedAt: market.taken }, units: flip.units, way: flip.exit, asking: null, listedAt: null, ...change });
const krakenOrder = () => makePlan("steady", findItems(market, trips[0]!), trips[0]!).chosen.find((flip) => flip.name === "Shard Kraken")!;
const route = (holding: Holding, way: Way, npcLeft = 500e6) => waysToSell(market, holding, npcLeft).find((other) => other.way === way);

test("a new sell offer starts 0.1 under the lowest one and is taxed", () => {
  const order = krakenOrder(), offer = route(holdingOf(order), "offer")!, lowest = market.book[order.id]![1][0]![0];
  expect(offer.price).toBeCloseTo(lowest - 0.1, 5);
  expect(offer.each).toBeCloseTo((lowest - 0.1) * 0.98875, 5);
  expect(offer.profit).toBeCloseTo(order.units * (offer.each - order.buy), 3);
  // Some don't sell, so the average is lower than a full sale.
  expect(offer.expected!).toBeLessThan(offer.profit);
});

test("a sell offer has an estimate if it started as the lowest, even after others undercut it", () => {
  const order = krakenOrder(), lowest = market.book[order.id]![1][0]![0];
  expect(route(holdingOf(order, { asking: lowest }), "offer")!.expected).toBeNull();
  // The replayed offers were never moved, so being undercut later is part of the average.
  expect(route(holdingOf(order, { asking: lowest + 5, listedAt: market.taken, startedLowest: true }), "offer")!.expected).not.toBeNull();
  expect(route(holdingOf(order, { asking: lowest + 5, listedAt: market.taken, startedLowest: false }), "offer")!.expected).toBeNull();
});

test("selling now works down the buy orders and stops where they end", () => {
  const order = krakenOrder(), book: Market = { ...market, book: { ...market.book, [order.id]: [[[100, 10], [90, 10]], []] } };
  const now = (units: number) => waysToSell(book, holdingOf(order, { units }), 500e6).find((other) => other.way === "now")!;
  expect(now(15).each).toBeCloseTo(((10 * 100 + 5 * 90) / 15) * 0.98875, 5);
  expect(now(50).units).toBe(20);
  // Nobody is selling, so there is no price to undercut.
  expect(waysToSell(book, holdingOf(order), 500e6).map((other) => other.way)).toEqual(["now"]);
});

test("an NPC takes no tax and no more than today's limit allows", () => {
  const order = makePlan("npc", findItems(market, trips[0]!), trips[0]!).chosen[0]!, npc = route(holdingOf(order), "npc")!;
  expect(npc.each).toBe(order.sell);
  expect(npc.expected).toBeCloseTo(order.units * (order.sell - order.buy), 3);
  expect(route(holdingOf(order), "npc", order.sell * 3.5)!.units).toBe(3);
  expect(route(holdingOf(krakenOrder()), "npc")).toBeUndefined();
});

test("a plan leaves room for unsold items", () => {
  const trip = trips[0]!, items = findItems(market, trip), held = { slots: 5, coins: 400e6, npcSales: 450e6, offers: 0 };
  const plan = makePlan("steady", items, trip, { held });
  expect(plan.chosen.length).toBeLessThanOrEqual(trip.slots - 5);
  expect(plan.cost).toBeLessThanOrEqual(600e6);
  expect(plan.npcSales).toBeLessThanOrEqual(500e6);
  expect(plan.npcSales).toBeGreaterThanOrEqual(450e6);
});

test("tax follows the Flipper level and the mayor, and never touches NPC sales", () => {
  const example = exampleMarket({ offer: { sell: 120 }, npc: { exit: "npc", sell: 110 } });
  expect([0, 1, 2].map((level) => taxed(example, level).kept)).toEqual([0.9875, 0.98875, 0.99].map((kept) => expect.closeTo(kept, 10)));
  const derpy = taxed({ ...example, taxTimes: 4 }, 1), [offer, npc] = findItems(derpy, small).map((item) => item.exits[0]!);
  expect(offer!.net).toBeCloseTo(120 * 0.955, 8);
  expect(offer!.usualMargin).toBeCloseTo(120 * 0.955 / 100 - 1, 8);
  // 960 bought, 480 sold, and 480 leftovers taxed as well.
  expect(offer!.expected).toBeCloseTo(480 * 120 * 0.955 + 480 * 99.9 * 0.955 - 960 * 100, 6);
  expect(npc!.net).toBe(110);
});

test("a flip that only works at the normal tax is dropped when the mayor raises it", () => {
  const example = exampleMarket({ thin: { sell: 106 } });
  expect(find("profit", example, small, "thin").group).toBe("buy");
  expect(find("profit", taxed({ ...example, taxTimes: 4 }, 1), small, "thin").why).toBe("Margin under 3%");
});

test("a missing noon falls back to an earlier one, and an item with neither is left alone", () => {
  const example = exampleMarket({ fell: { sell: 120, past: 140 }, npc: { exit: "npc", sell: 120, past: 140 } });
  const without = (from: number, to: number) => ({ ...example, history: Object.fromEntries(Object.entries(example.history).map(([id, noons]) => [id, noons.map((noon, day) => (day >= from && day <= to ? null : noon))])) });
  const checked = [14, 30].map((back) => example.dates.indexOf(new Date(example.taken - (back + 0.5) * 864e5).toISOString().slice(0, 10)));
  const [recent, month] = checked as [number, number];
  expect(find("profit", without(month - 2, recent), small, "fell").why).toMatch(/^Down 29%/);
  expect(find("profit", without(month - 4, recent), small, "fell")).toMatchObject({ group: "avoid", why: "Not enough price history" });
  expect(find("profit", without(month - 4, recent), small, "npc").group).toBe("buy");
});

test("an item that has left the market still sells to an NPC, or at a price the player types", () => {
  const { book: { [krakenOrder().id]: _, ...book } } = market, gone = { ...market, book };
  expect(waysToSell(gone, holdingOf(krakenOrder()), 500e6)).toEqual([]);
  expect(waysToSell(gone, holdingOf(krakenOrder(), { asking: 200000 }), 500e6)).toMatchObject([{ way: "offer", price: 200000, expected: null }]);
});

test("sell offers stop at 1B coins of items, counting those already held", () => {
  const example = exampleMarket({ first: { sell: 130 }, second: { sell: 125 } }), trip = { coins: 100000, slots: 21 };
  // 1,200 units of each list for 156,000 and 150,000 coins.
  const plan = (offers: number) => makePlan("profit", findItems(example, trip), trip, { held: { slots: 0, coins: 0, npcSales: 0, offers } });
  expect(plan(OFFER_LIMIT - 306000).chosen.map((flip) => flip.units)).toEqual([1200, 1200]);
  expect(plan(OFFER_LIMIT - 156000 - 75000).chosen.map((flip) => [flip.id, flip.units])).toEqual([["first", 1200], ["second", 600]]);
  expect(plan(OFFER_LIMIT - 156000).rest).toMatchObject([{ id: "second", why: "1B sell offer limit used up" }]);
});
