import { expect, look, Planner, says, test } from "./planner";

test("usual margins only leaves out unusually high ones", look, async ({ planner }) => {
  const filter = planner.page.getByRole("checkbox", { name: "Usual margins only" });
  await filter.check();
  await says(planner.approaches, "+39.1M", "+28.8M", "+53.1M");
  await expect(planner.row("Shard Kraken")).toContainText("Unusually high margin");
  await planner.expectGoodLook();
  await filter.press("Space");
  await expect(filter).not.toBeChecked();
  await says(planner.approaches, "+47.1M");
});

test("a reload brings back placed orders and the same list", look, async ({ planner }) => {
  const rows = planner.page.locator(".grid tr.row"), list = async () => ({ rows: await rows.allTextContents(), placed: await rows.locator(".placed").count() });
  const nameEdge = async () => (await rows.first().locator(".name").boundingBox())!.x, edge = await nameEdge();
  await planner.place("Shard Kraken", "Enchanted Raw Cod", "Essence Undead");
  await says(planner.status, "3 of 21 placed");
  expect(await nameEdge(), "the table stays put").toBe(edge);
  await planner.expectGoodLook();

  const before = await list();
  expect(before.placed).toBe(3);
  await planner.reload();
  expect(await list()).toEqual(before);
  await says(planner.status, "3 of 21 placed");
});

test("switching the approach or updating prices keeps placed orders", async ({ planner }) => {
  await planner.place("Shard Kraken", "Enchanted Raw Cod");
  await planner.choose("NPC only");
  await expect(planner.page.locator(".grid .placed")).toHaveCount(2);
  await planner.choose("Balanced");
  await planner.updatePrices();
  await planner.reload();
  await expect(planner.status).toContainText(/2 of \d+ placed/);
});

test("collecting an order opens the next placed one", look, async ({ planner }) => {
  await planner.place("Shard Kraken", "Enchanted Raw Cod", "Essence Undead");
  await planner.open("Enchanted Raw Cod");
  // The narrower desktop layout stacks the order's parts, so its last lines start below the fold.
  if (planner.page.viewportSize()!.width >= 1200) await planner.expectProfitInView();
  await planner.expectGoodLook();
  await planner.press(/^Collected/);
  await expect(planner.page.getByRole("heading", { level: 1 })).toHaveText(/Essence Undead|Shard Kraken/);
  await planner.back();
  await expect(planner.status).toContainText(/2 of \d+ placed/);
});

test("a new trip clears placed orders and can be undone", async ({ planner }) => {
  await planner.place("Shard Kraken", "Essence Undead");
  await planner.press("Start new trip");
  await expect(planner.status).toContainText(/0 of \d+ placed/);
  await planner.press("Undo new trip");
  await expect(planner.status).toContainText(/2 of \d+ placed/);
  await planner.expectHelp(planner.status, "Placed orders");
});

test("two tabs keep each other's orders", async ({ planner, context }) => {
  await planner.place("Shard Kraken");
  const other = new Planner(await context.newPage());
  await other.page.goto("/");
  await other.ready();
  await says(other.status, "1 of 21 placed");
  await other.place("Enchanted Cactus Green");
  await says(planner.status, "2 of 21 placed");
  await planner.place("Enchanted Mycelium");
  await says(planner.status, "3 of 21 placed");
  await says(other.status, "3 of 21 placed");
});

test("the page says when the browser blocks saving", look, async ({ planner, problems }) => {
  await planner.page.addInitScript(() => Object.defineProperty(window, "localStorage", { get() { throw new DOMException("blocked", "SecurityError"); } }));
  await planner.reload();
  await planner.place("Shard Kraken");
  await says(planner.status, "Not saved");
  // Reka UI logs this when it can't save the pane sizes.
  expect(problems.splice(0)).toEqual([expect.stringContaining("SecurityError: blocked")]);
  await planner.expectGoodLook();
});
