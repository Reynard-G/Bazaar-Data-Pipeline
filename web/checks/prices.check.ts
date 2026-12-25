import { expect, look, neverSays, says, test } from "./planner";

test("the sale tax follows the Flipper level", async ({ planner }) => {
  const tax = planner.page.getByLabel("Sale tax", { exact: true }), chosen = tax.locator("option:checked");
  await expect(chosen).toContainText("1.125%");
  await tax.selectOption({ index: 2 });
  await neverSays(planner.approaches, "+42.3M");
  // NPC sales pay no tax.
  await says(planner.approaches, "NPC only +29.9M");
});

test("Derpy's tax is shown and applied", look, async ({ planner }) => {
  await planner.preview("Derpy’s tax");
  const tax = planner.page.locator(".tax");
  await expect(tax).toContainText("4× normal");
  await expect(tax.locator("option:checked")).toContainText("4.5%");
  await neverSays(planner.approaches, "+42.3M");
  await planner.expectGoodLook();
  await planner.expectHelp(tax, "Sale tax");
});

test("orders for an item without a price can still be finished", look, async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Nether Star");
  await planner.collect("Nether Star");
  // Renames the saved items to ones the prices don't have.
  await planner.page.evaluate(() => {
    const saved = JSON.parse(localStorage["bazaar-flip-planner"]);
    for (const order of [...saved.placed, ...saved.pinned, ...saved.holdings.map((holding: any) => holding.order)]) order.id = `GONE_${order.id}`;
    localStorage["bazaar-flip-planner"] = JSON.stringify(saved);
  });
  await planner.reload();

  const placed = planner.page.locator(".grid tr.row", { has: planner.page.locator(".placed") });
  await expect(placed).toContainText("No current price");
  await placed.click();
  await says(planner.order, "no current price here, so check in game");
  await expect(planner.page.locator(".rivals, .history")).toHaveCount(0);
  await planner.expectGoodLook();

  await planner.open("Nether Star", "Sell");
  await says(planner.order, "no current price here. Check the lowest");
  await neverSays(planner.order, "Nobody else");
  await planner.expectGoodLook();
  await planner.enter("Your price", 13500);
  await says(planner.order, "No estimate");
  await planner.press("I listed this");
  await says(planner.order, "Listed at 13,500.0", "whether you’ve been undercut", "No estimate");
});

test("price ages ignore a wrong clock on this computer", async ({ planner }) => {
  await planner.page.addInitScript(() => {
    const now = Date.now;
    Date.now = () => now() - 3 * 365 * 864e5;
  });
  await planner.reload();
  await says(planner.page.locator(".freshness"), "just now");
});

test("a failed load keeps saved orders and can be tried again", look, async ({ planner, problems }) => {
  await planner.place("Enchanted Mycelium");
  const before = await planner.status.innerText();
  await planner.preview("Loading");
  await expect(planner.page.getByRole("status")).toHaveText("Loading prices…");
  await expect(planner.page.locator(".toolbar")).toHaveCount(0);
  await planner.expectGoodLook();
  await planner.preview("Can’t load");
  await says(planner.page.getByRole("alert"), "Prices didn’t load");
  expect(problems.splice(0)).toEqual([expect.stringContaining("Preview of a failed load")]);
  await planner.expectGoodLook();
  await planner.press("Try again");
  await planner.ready();
  await planner.back();
  expect(await planner.status.innerText()).toBe(before);
});

test("help names the days the estimates come from", async ({ planner }) => {
  if (planner.isPhone) await planner.open("Enchanted Mycelium");
  await planner.expectHelp(planner.page.locator(".desk"), "Likely to get", "September 19 to December 19");
});

test("a very large budget still fits the page", look, async ({ planner }) => {
  await planner.enter("Coins, million", 5000);
  await planner.choose("Highest profit");
  await says(planner.status, "of 5.00B used");
  await planner.expectGoodLook();
});
