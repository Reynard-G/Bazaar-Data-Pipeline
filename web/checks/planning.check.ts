import type { Locator } from "@playwright/test";
import { expect, look, neverSays, says, test } from "./planner";

test("the list compares the approaches and shows likely results", look, async ({ planner }) => {
  await says(planner.approaches, "Balanced (recommended) +47.1M", "NPC only +29.1M", "Highest profit +58.0M");
  const heads = planner.page.locator(".grid thead");
  await says(heads, "Likely to get", "Expected profit");
  await neverSays(heads, "drop", "all sells");
  await planner.expectGoodLook();
});

test("a smaller budget recommends NPC only, and says why", look, async ({ planner }) => {
  await planner.enter("Coins, million", 200);
  await says(planner.approaches, "NPC only (recommended)");
  await expect(planner.page.locator(".modes [data-state=checked]")).toContainText("NPC only");
  await planner.expectHelp(planner.page.locator(".toolbar"), "Approach", "NPC only earned the most with smaller budgets", "sell offers have earned less of theirs");
  await planner.expectGoodLook();
});

test("columns sort the list", async ({ planner }) => {
  const likely = () => planner.page.locator(".grid tbody").first().locator("tr.row .likely").allInnerTexts().then((units) => units.map((unit) => Number(unit.replaceAll(",", ""))));
  const before = await likely(), sorted = [...before].sort((a, b) => b - a);
  expect(before).not.toEqual(sorted);
  await planner.press(/^Likely to get/);
  await expect.poll(likely).toEqual(sorted);
  await planner.press(/^Likely to get/);
  await expect.poll(likely).toEqual(before);
});

/** Where each value ends, so the numbers can be checked against one right edge. */
const rightEdges = (order: Locator) =>
  order.locator("dd:not(.across)").evaluateAll((values) =>
    values.map((value) => {
      const input = value.querySelector("input");
      if (input) return input.getBoundingClientRect().right - parseFloat(getComputedStyle(input).paddingRight);
      const text = document.createRange(), last = value.lastElementChild;
      text.selectNodeContents(last?.tagName === "B" ? last : value.lastChild!);
      return text.getBoundingClientRect().right;
    }));

test("an order shows how much is likely to fill and sell", look, async ({ planner }) => {
  await planner.open("Shard Kraken");
  await says(planner.order, "about 180 (59%)", "19% nothing", "31% some", "50% all", "about 120 (67%)", "if you give it another 10 hours", "if prices hold +4.1M");
  await says(planner.order, "If every unit fills and sells", "+10.6M", "+7.1M");
  await planner.expectProfitInView();
  const edges = await rightEdges(planner.order);
  expect(Math.max(...edges) - Math.min(...edges)).toBeLessThanOrEqual(0.2);
  await planner.expectGoodLook();
});

test("help fits on screen and closes", async ({ planner }) => {
  await planner.open("Shard Kraken");
  await planner.expectHelp(planner.order, "Likely to get");
  await planner.expectHelp(planner.order, "Likely to sell");
  await planner.expectHelp(planner.order, "Expected profit", "about half of this with 1B coins, and 55–65% with 300M. NPC only earned 70–80%");
  await planner.expectHelp(planner.order, "If every unit fills and sells");
});

test("a price below the top order has no estimate and leaves the total", look, async ({ planner }) => {
  await planner.open("Shard Kraken");
  await planner.enter("Your price", 158000);
  await says(planner.order, "No estimate", "Estimates start at 158,927.4");
  await neverSays(planner.order, "nothing", "Likely to sell");
  await planner.expectGoodLook();
  await planner.back();
  await says(planner.status, "1 not in the expected profit");
  await says(planner.approaches, "+43.0M");
  await says(planner.row("Shard Kraken"), "No estimate at this price");
  await planner.open("Shard Kraken");
  await planner.enter("Your price", 158927.4);
  await says(planner.order, "about 180 (59%)");
});

test("a price over the limit warns without switching the approach", async ({ planner }) => {
  await planner.open("Shard Kraken");
  await planner.enter("Your price", 240000);
  await says(planner.order, "is too much for this flip");
  await expect(planner.page.locator(".modes [data-state=checked]")).toContainText("Balanced (recommended)");
});

test("an NPC order has no chance of selling to show", async ({ planner }) => {
  await planner.open("Enchanted Ancient Claw");
  await says(planner.order, "about 3,500 (62%)", "+9.5M");
  await neverSays(planner.order, "Likely to sell");
});

test("a placed order keeps the trip length it was placed with", async ({ planner }) => {
  await planner.place("Shard Kraken");
  await planner.enter("Hours away", 2);
  await planner.open("Shard Kraken");
  await says(planner.order, "another 10 hours");
});

test("trips over a day need a 5% margin", async ({ planner }) => {
  const list = planner.page.locator(".grid");
  await expect(list).not.toContainText("Margin under 5%");
  await planner.enter("Hours away", 30);
  await expect(list).toContainText("Margin under 5%");
});

test("notes name each risk, and items that moved 20% are left alone", look, async ({ planner }) => {
  await expect(planner.row("Sulphuric Coal")).toContainText("25% chance of nothing");
  await planner.choose("Highest profit");
  await expect(planner.row("Precursor Apparatus")).toContainText("Loses if prices drop, 21% chance of nothing");
  await planner.press(/Leave alone/);
  await says(planner.page.locator(".grid"), "moved 20% or more recently");
  await expect(planner.row("Chimera I")).toContainText("Down 34% in a month");
  await expect(planner.row("Enchanted Slimeball")).toContainText("Down 33% in a month");

  const warning = planner.page.locator(".bar .alert");
  await planner.open("Chimera I");
  await says(warning, "Down 34% in a month. Plans that allowed items like this earned the same or less.");
  await planner.expectGoodLook();
  await planner.back();
  await planner.page.locator(".grid tr.row", { hasText: /Up \d+% in/ }).first().click();
  await says(warning, "earned less after a rise");
});

test("the list still fits after updating prices", look, async ({ planner }) => {
  await planner.updatePrices();
  await planner.expectGoodLook();
});

test("the map explains each flip", look, async ({ planner }) => {
  await planner.view("Map");
  const mark = planner.page.locator(".map .mark:not(.out)").first();
  await expect(mark).toHaveAttribute("aria-label", /expected profit/);
  await mark.focus();
  await expect(planner.page.locator(".map-tip")).toContainText(/expected profit\s*Likely to get [\d,]+ of [\d,]+/);
  await planner.expectGoodLook();
});
