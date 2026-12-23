import { expect, look, neverSays, says, test, type Planner } from "./planner";

const sellList = (planner: Planner) => planner.page.locator(".sell-list");
async function collectKraken(planner: Planner) {
  await planner.place("Shard Kraken");
  await planner.collect("Shard Kraken", 180);
}
async function listKraken(planner: Planner) {
  await collectKraken(planner);
  await planner.open("Shard Kraken", "Sell");
  await planner.press("I listed this");
}

test("the sell list explains itself while empty", look, async ({ planner }) => {
  await planner.view("Sell");
  await says(planner.page.locator(".upper"), "Nothing to sell yet");
  await planner.expectGoodLook();
});

test("collecting part, all or none of an order", look, async ({ planner }) => {
  await planner.place("Shard Kraken", "Enchanted Ancient Claw", "Essence Undead");
  await planner.open("Shard Kraken");
  await expect(planner.page.getByLabel("Units you got", { exact: true })).toHaveValue("304");
  await planner.enter("Units you got", 180);
  await says(planner.order, "Cancel the rest in game");
  await planner.expectGoodLook();
  await planner.press("Collected 180");
  await planner.back();
  await expect(planner.page.getByRole("tab", { name: "Sell (1)" })).toBeVisible();

  await planner.collect("Essence Undead", 0);
  await planner.collect("Enchanted Ancient Claw");
  // Nothing is left to collect, so the page moves on to selling.
  await expect(planner.page.getByRole("tab", { name: "Sell (2)" })).toHaveAttribute("aria-selected", "true");
  await neverSays(sellList(planner), "Essence Undead");
  await expect(sellList(planner)).toContainText("About 120 of 180 likely to sell");
  await planner.expectGoodLook();
});

test("a sell offer shows its chances, and typed prices change the advice", look, async ({ planner }) => {
  await collectKraken(planner);
  await planner.open("Shard Kraken", "Sell");
  await says(planner.order, "New sell offer +4.1M", "Buy orders, right now −321.8K", "about 120 (67%)", "21% nothing", "62% all", "You paid 158,927.4", "You get after tax 34.9M", "+6.3M");
  await neverSays(planner.order, "NPC");
  await planner.expectGoodLook();
  await planner.enter("Your price", 196500);
  await says(planner.order, "New sell offer No estimate", "waits behind others");
  await planner.enter("Your price", 150000);
  await says(planner.order, "Selling now would lose money");
  await planner.expectGoodLook();
});

test("selling to buy orders right away", look, async ({ planner }) => {
  await collectKraken(planner);
  await planner.open("Shard Kraken", "Sell");
  await planner.page.getByRole("radio", { name: /Buy orders, right now/ }).click();
  await says(planner.order, "Average price 158,9");
  await expect(planner.page.getByRole("button", { name: "Sold 180" })).toBeVisible();
  await planner.expectGoodLook();
  await planner.page.getByRole("radio", { name: /New sell offer/ }).press("Space");
  await expect(planner.page.getByRole("button", { name: "I listed this" })).toBeVisible();
});

test("selling to an NPC in parts, with undo", look, async ({ planner }) => {
  await planner.place("Shard Kraken", "Enchanted Ancient Claw");
  await planner.collect("Shard Kraken", 180);
  await planner.collect("Enchanted Ancient Claw");
  await planner.open("Enchanted Ancient Claw", "Sell");
  await says(planner.order, "NPC +15.1M", "New sell offer");
  await neverSays(planner.order, "Likely to sell");
  await planner.expectGoodLook();
  await planner.enter("Units sold", 5000);
  await says(planner.order, "other 650 stay here");
  await planner.press("Sold 5,000");
  await planner.open("Enchanted Ancient Claw", "Sell");
  await planner.press("Sold 650");
  await planner.back();
  await says(planner.status, "1 to sell, made +15.1M");
  await says(sellList(planner), "Sold 2 You made +15.1M");
  await planner.page.getByRole("button", { name: "Undo selling Enchanted Ancient Claw" }).first().click();
  await says(planner.status, "2 to sell");
});

test("a listed item keeps an order slot from the next plan", look, async ({ planner }) => {
  await listKraken(planner);
  await planner.view("Buy");
  await says(planner.page.locator(".grid"), "1 of your 21 slots is kept for sell offers");
  await planner.expectGoodLook();
});

test("an undercut offer can be moved, and part of it sold", look, async ({ planner }) => {
  await listKraken(planner);
  await planner.back();
  await planner.updatePrices();
  await planner.view("Sell");
  await expect(sellList(planner)).toContainText("Undercut, lowest offer is");
  await planner.open("Shard Kraken", "Sell");
  await says(planner.order, "Listed at 196,068.0", "You’ve been undercut");
  await planner.expectGoodLook();
  await planner.press(/^I moved it to/);
  await neverSays(planner.order, "undercut");
  await planner.enter("Units sold", 100);
  await planner.press("Sold 100");
  await planner.back();
  await says(sellList(planner), "Listed 1");
  await expect(planner.row("Shard Kraken").locator(".units")).toHaveText("80");
});

test("a reload and a new trip keep what is still to sell", async ({ planner }) => {
  await listKraken(planner);
  await planner.enter("Units sold", 100);
  await planner.press("Sold 100");
  await planner.back();
  const list = await sellList(planner).innerText();
  await planner.reload();
  await planner.view("Sell");
  expect(await sellList(planner).innerText()).toBe(list);
  await says(planner.status, "1 to sell, made +");
  await planner.press("Start new trip");
  await neverSays(planner.status, "made");
  await says(planner.status, "1 to sell");
  await planner.press("Undo new trip");
  await says(planner.status, "made +");
});

test("help and keyboard work in the sell list", async ({ planner }) => {
  await listKraken(planner);
  await planner.enter("Units sold", 100);
  await planner.press("Sold 100");
  await planner.back();
  await planner.expectHelp(sellList(planner), "Expected profit");
  await planner.expectHelp(sellList(planner), "What you made");
  await sellList(planner).getByRole("button", { name: "Shard Kraken", exact: true }).press("Enter");
  await expect(planner.page.getByRole("heading", { level: 1 })).toHaveText("Shard Kraken");
});
