import { expect, test } from "vitest";
import { taxTimesOf, toMarket, trim, type Book, type Daily } from "./feed";
import { taxed, waysToSell, type Holding, type Market } from "./planner";

const orders = (top: number, step: number, count: number, amount = 100) => Array.from({ length: count }, (_, n) => ({ pricePerUnit: Math.round((top + n * step) * 10) / 10, amount: amount + n }));
const product = (bid: number, ask: number, week: number, rows = 30) => ({ sell_summary: orders(bid, -0.1, rows), buy_summary: orders(ask, 0.1, rows), quick_status: { sellMovingWeek: week, buyMovingWeek: week } });
const book = (products: Book["products"]): Book => ({ lastUpdated: 1.8e12, products });
const products: Book["products"] = {
  WIDE: product(100, 112, 168_000), NARROW: product(100, 101, 168_000), SLOW: product(100, 112, 1680), NPC_ONLY: product(100, 101, 168_000),
  EMPTY: { sell_summary: [], buy_summary: [], quick_status: {} }, NO_OFFERS: { ...product(100, 112, 168_000), buy_summary: [] }, CROSSED: product(100, 90, 168_000),
  ENCHANTMENT_X_1: product(100, 112, 168_000), EXOTIC: product(100, 112, 168_000),
};
const average = { nothing: [0.1], everything: [0.7], share: [0.8] };
const fills = { first_day: "2026-09-19", last_day: "2026-12-19", hours: [24], averages: { buy: average, sell: average, npc: average }, items: {} };
const daily: Daily = { names: { WIDE: "Wide Thing" }, npc: { NPC_ONLY: 110, WIDE: 500 }, unstackable: ["EXOTIC"], dates: [], history: {}, asks: {}, fills };
const market = toMarket(trim(book(products), 1), daily, fills);

test("lists the flips the fill estimates cover, with the prices a new order needs", () => {
  expect(market.flips.map(({ id, exit, buy, sell }) => [id, exit, buy, sell])).toEqual([
    ["ENCHANTMENT_X_1", "offer", 100.1, 111.9], ["EXOTIC", "offer", 100.1, 111.9], ["NPC_ONLY", "npc", 100.1, 110], ["WIDE", "offer", 100.1, 111.9],
  ]);
  expect(Object.fromEntries(market.flips.map(({ id, cap }) => [id, cap]))).toEqual({ ENCHANTMENT_X_1: 256, EXOTIC: 256, NPC_ONLY: 71680, WIDE: 71680 });
  expect(market.flips.find(({ id }) => id === "WIDE")).toMatchObject({ name: "Wide Thing", sells: 1000, buys: 1000 });
});

test("keeps a price for every item, and never a price of 0", () => {
  expect(Object.keys(market.book)).toEqual(Object.keys(products).sort());
  expect([market.book.EMPTY, market.book.NO_OFFERS![1], market.book.SLOW![0][0]]).toEqual([[[], []], [], [100, 100]]);
  expect(market.book.SLOW!.map((side) => side.length)).toEqual([3, 3]);
});

test("the levels sent match Hypixel's, and cover selling a full order at once", () => {
  const [bids, asks] = market.book.WIDE!, wanted = products.WIDE!;
  expect(bids).toEqual(wanted.sell_summary.slice(0, bids.length).map((level) => [level.pricePerUnit, level.amount]));
  expect(asks).toEqual(wanted.buy_summary.slice(0, 8).map((level) => [level.pricePerUnit, level.amount]));
  // 5% of a day at 1,000 trades an hour.
  const fullOrder = 1200, holding = { order: { id: "WIDE", buy: 100.1, exits: [] }, units: fullOrder, asking: null, listedAt: null } as unknown as Holding;
  const whole: Market = { ...market, book: { WIDE: [wanted.sell_summary.map((level) => [level.pricePerUnit, level.amount]), asks] } };
  const now = (from: Market) => waysToSell(taxed(from, 1), holding, 5e8).find((route) => route.way === "now");
  expect(now(market)).toEqual(now(whole));
  expect(now(market)!.units).toBe(fullOrder);
});

test("counts the units near the top price from every level, not just those sent", () => {
  // 1% of 105 reaches the 11th order, at 104.
  expect(trim(book({ EDGE: product(105, 120, 168_000) }), 1).bidsNear[0]).toEqual([11 * 100 + 55, 0]);
  const deep = trim(book({ DEEP: { ...products.WIDE!, sell_summary: orders(1000, -0.1, 30) } }), 1);
  expect(deep.bidsNear[0]).toEqual([30 * 100 + 435, 1]);
});

test("refuses the blank totals Hypixel sends after a restart", () => {
  const blank = Object.fromEntries(Object.entries(products).map(([id, item]) => [id, { ...item, quick_status: { sellMovingWeek: 0, buyMovingWeek: 0 } }]));
  expect(() => trim(book(blank), 1)).toThrow("No trades");
});

test("reads the sale tax from the perks in force, not the mayor's name", () => {
  const perks = (...names: string[]) => names.map((name) => ({ name }));
  expect(taxTimesOf({ mayor: { perks: perks("QUAD TAXES!!!", "MOAR SKILLZ!!!") } })).toBe(4);
  expect(taxTimesOf({ mayor: { perks: perks("Marauder"), minister: { perk: { name: "Mythological Ritual" } } } })).toBe(1);
  expect(taxTimesOf({ mayor: { perks: perks("Marauder"), minister: { perk: { name: "Economy Restoration" } } } })).toBe(2);
  expect(taxTimesOf({})).toBe(1);
});

test("still shows prices without the daily file", () => {
  const bare = toMarket(trim(book(products), 4), null, fills);
  expect(bare.flips.map((flip) => flip.name)).toEqual(["Enchantment x 1", "Exotic", "Wide"]);
  expect([bare.taxTimes, bare.dates]).toEqual([4, []]);
});
