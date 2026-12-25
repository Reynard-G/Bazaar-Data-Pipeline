import { expect, look, neverSays, says, test, type Planner } from "./planner";

const sellList = (planner: Planner) => planner.page.locator(".sell-list");
async function collectMycelium(planner: Planner) {
  await planner.place("Enchanted Mycelium");
  await planner.collect("Enchanted Mycelium", 20000);
}
async function listMycelium(planner: Planner) {
  await collectMycelium(planner);
  await planner.open("Enchanted Mycelium", "Sell");
  await planner.press("I listed this");
}

test("the sell list explains itself while empty", look, async ({ planner }) => {
  await planner.view("Sell");
  await says(planner.page.locator(".upper"), "Nothing to sell yet");
  await planner.expectGoodLook();
});

test("collecting part, all or none of an order", look, async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Enchanted Ancient Claw", "Nether Star");
  await planner.open("Enchanted Mycelium");
  await expect(planner.page.getByLabel("Units you got", { exact: true })).toHaveValue("32,791");
  await planner.enter("Units you got", 20000);
  await says(planner.order, "Cancel the rest in game");
  await planner.expectGoodLook();
  await planner.press("Collected 20,000");
  await planner.back();
  await expect(planner.page.getByRole("tab", { name: "Sell (1)" })).toBeVisible();

  await planner.collect("Nether Star", 0);
  await planner.collect("Enchanted Ancient Claw");
  // Nothing is left to collect, so the page moves on to selling.
  await expect(planner.page.getByRole("tab", { name: "Sell (2)" })).toHaveAttribute("aria-selected", "true");
  await neverSays(sellList(planner), "Nether Star");
  await expect(sellList(planner)).toContainText("About 15,000 of 20,000 likely to sell");
  await planner.expectGoodLook();
});

test("a sell offer shows its chances, and typed prices change the advice", look, async ({ planner }) => {
  await collectMycelium(planner);
  await planner.open("Enchanted Mycelium", "Sell");
  await says(planner.order, "New sell offer +3.6M", "Buy orders, right now −348.0K", "about 15,000 (77%)", "5% nothing", "69% all", "You paid 1,538.0", "You get after tax 35.6M", "+4.8M");
  await neverSays(planner.order, "NPC");
  await planner.expectGoodLook();
  await planner.enter("Your price", 1810);
  await says(planner.order, "New sell offer No estimate", "waits behind others");
  await planner.enter("Your price", 1400);
  await says(planner.order, "Selling now would lose money");
  await planner.expectGoodLook();
});

test("selling to buy orders right away", look, async ({ planner }) => {
  await collectMycelium(planner);
  await planner.open("Enchanted Mycelium", "Sell");
  await planner.page.getByRole("radio", { name: /Buy orders, right now/ }).click();
  await says(planner.order, "Average price 1,537.9");
  await expect(planner.page.getByRole("button", { name: "Sold 20,000" })).toBeVisible();
  await planner.expectGoodLook();
  await planner.page.getByRole("radio", { name: /New sell offer/ }).press("Space");
  await expect(planner.page.getByRole("button", { name: "I listed this" })).toBeVisible();
});

test("selling to an NPC in parts, with undo", look, async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Enchanted Ancient Claw");
  await planner.collect("Enchanted Mycelium", 20000);
  await planner.collect("Enchanted Ancient Claw");
  await planner.open("Enchanted Ancient Claw", "Sell");
  await says(planner.order, "NPC +30.3M", "New sell offer");
  await neverSays(planner.order, "Likely to sell");
  await planner.expectGoodLook();
  await planner.enter("Units sold", 5000);
  await says(planner.order, "other 6,297 stay here");
  await planner.press("Sold 5,000");
  await planner.open("Enchanted Ancient Claw", "Sell");
  await planner.press("Sold 6,297");
  await planner.back();
  await says(planner.status, "1 to sell, made +30.3M", "30.8M of 1.00B used");
  if (!planner.isPhone) await says(planner.status, "Sold to NPCs today 361.5M of 500.0M");
  await says(sellList(planner), "Sold 2 You made +30.3M");
  await planner.page.getByRole("button", { name: "Undo selling Enchanted Ancient Claw" }).first().click();
  await says(planner.status, "2 to sell");
});

test("a listed item keeps an order slot from the next plan", look, async ({ planner }) => {
  await listMycelium(planner);
  await planner.view("Buy");
  await says(planner.page.locator(".grid"), "1 of your 21 slots is kept for sell offers");
  await planner.expectGoodLook();
});

test("an undercut offer can be moved, and part of it sold", look, async ({ planner }) => {
  await planner.place("Nether Star");
  await planner.collect("Nether Star", 2000);
  await planner.open("Nether Star", "Sell");
  await planner.press("I listed this");
  await planner.back();
  await planner.updatePrices();
  await planner.view("Sell");
  await expect(sellList(planner)).toContainText("Undercut, lowest offer is");
  await planner.open("Nether Star", "Sell");
  await says(planner.order, "Listed at 13,567.4", "You’ve been undercut");
  await planner.expectGoodLook();
  await planner.press(/^I moved it to/);
  await neverSays(planner.order, "undercut");
  await planner.enter("Units sold", 500);
  await planner.press("Sold 500");
  await planner.back();
  await says(sellList(planner), "Listed 1");
  await expect(planner.row("Nether Star").locator(".units")).toHaveText("1,500");
});

test("a reload and a new trip keep what is still to sell", async ({ planner }) => {
  await listMycelium(planner);
  await planner.enter("Units sold", 5000);
  await planner.press("Sold 5,000");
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
  await listMycelium(planner);
  await planner.enter("Units sold", 5000);
  await planner.press("Sold 5,000");
  await planner.back();
  await planner.expectHelp(sellList(planner), "Expected profit");
  await planner.expectHelp(sellList(planner), "What you made");
  await sellList(planner).getByRole("button", { name: "Enchanted Mycelium", exact: true }).press("Enter");
  await expect(planner.page.getByRole("heading", { level: 1 })).toHaveText("Enchanted Mycelium");
});
