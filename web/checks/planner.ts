import { expect, test as base, type Locator, type Page } from "@playwright/test";
import axe from "axe-core";

/** The page as a player uses it, at any screen size. */
export class Planner {
  readonly isPhone: boolean;
  readonly approaches: Locator;
  readonly order: Locator;
  readonly status: Locator;
  readonly help: Locator;

  constructor(readonly page: Page) {
    this.isPhone = page.viewportSize()!.width <= 900;
    this.approaches = page.locator(".modes");
    this.order = page.locator("section.order");
    this.status = page.locator(".status");
    this.help = page.locator(".help-text");
  }

  /** Waits for the list, which is what a player sees first. */
  async ready() {
    await expect(this.page.locator(".grid tr.row, .sell-list, .empty").first()).toBeVisible();
  }
  async reload() {
    await this.page.reload();
    await this.ready();
  }
  /** On phones an open item covers the list. */
  async back() {
    const back = this.page.getByRole("button", { name: "Back to list" });
    if (this.isPhone && (await back.isVisible())) await back.click();
  }
  async view(name: "Buy" | "Sell" | "Map") {
    await this.back();
    await this.page.getByRole("tab", { name: new RegExp(`^${name}`) }).click();
  }
  row(item: string) {
    return this.page.locator(".grid tr.row", { hasText: item }).first();
  }
  async open(item: string, view: "Buy" | "Sell" = "Buy") {
    await this.view(view);
    await this.row(item).click();
    await expect(this.page.getByRole("heading", { level: 1 })).toHaveText(item);
  }
  press(name: string | RegExp) {
    return this.page.getByRole("button", { name, exact: true }).click();
  }
  async enter(label: string, value: number) {
    const box = this.page.getByLabel(label, { exact: true });
    await box.fill(String(value));
    await box.press("Enter");
  }
  async place(...items: string[]) {
    for (const item of items) {
      await this.open(item);
      await this.press("I placed this");
    }
    await this.back();
  }
  async collect(item: string, units?: number) {
    await this.open(item);
    if (units !== undefined) await this.enter("Units you got", units);
    await this.press(units === 0 ? "Got nothing" : /^Collected/);
    await this.back();
  }
  async choose(approach: "Balanced" | "NPC only" | "Highest profit") {
    await this.page.getByRole("radio", { name: new RegExp(`^${approach}`) }).click();
  }
  async preview(moment: string) {
    await this.page.getByLabel(moment, { exact: true }).check();
  }
  async updatePrices() {
    await this.preview("20 minutes later");
    await this.press("Update prices");
  }

  /** Opens a help text, checks all of it is on screen, and closes it. */
  async expectHelp(within: Locator, title: string, ...texts: string[]) {
    const { width, height } = this.page.viewportSize()!;
    await within.getByRole("button", { name: `Explain ${title}`, exact: true }).first().click();
    await expect(this.help).toBeVisible();
    await says(this.help, ...texts);
    const box = (await this.help.boundingBox())!;
    expect(box.x, `${title} starts on screen`).toBeGreaterThanOrEqual(0);
    expect(box.y, `${title} starts on screen`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `${title} ends on screen`).toBeLessThanOrEqual(width);
    expect(box.y + box.height, `${title} ends on screen`).toBeLessThanOrEqual(height + 1);
    await this.page.keyboard.press("Escape");
    await expect(this.help).toHaveCount(0);
  }
  /** Expected profit decides whether to place an order, so desktop players shouldn't have to scroll to it. */
  async expectProfitInView() {
    if (this.isPhone) return;
    const profit = (await this.order.locator("dt", { hasText: "Expected profit" }).boundingBox())!, status = (await this.status.boundingBox())!;
    expect(profit.y + profit.height).toBeLessThanOrEqual(status.y + 1);
  }
  /** Accessible, nothing cut off or scrolling sideways, and buttons on one line. */
  async expectGoodLook() {
    await this.page.evaluate(() => document.querySelector(".lower")?.scrollTo(0, 0));
    await this.page.evaluate(axe.source);
    const problems = await this.page.evaluate(async () => {
      const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"], resultTypes: ["violations"] });
      return violations.flatMap(({ id, nodes }) => nodes.map((node) => `${id}: ${node.target} ${node.any[0]?.message ?? ""}`));
    });
    expect(problems).toEqual([]);

    const tooWide = await this.page.evaluate(() =>
      ["html", "section.order", ".fill-chances", ".toolbar", ".status", ".bar", ".acts", ".scroll"].filter((selector) =>
        [...document.querySelectorAll<HTMLElement>(selector)].some((part) => part.scrollWidth - part.clientWidth > 1)));
    expect(tooWide).toEqual([]);

    const buttonHeights = await this.page.locator(".acts .press:visible").evaluateAll((buttons) => buttons.map((button) => button.getBoundingClientRect().height));
    expect(Math.max(0, ...buttonHeights), "buttons stay on one line").toBeLessThan(this.isPhone ? 42 : 34);
  }
}

/** Marks a test that looks at the page, so it runs in dark colors too. */
export const look = { tag: "@look" };

/** Checks text as the player reads it, whatever the spacing or line breaks. */
export async function says(part: Locator, ...texts: string[]) {
  for (const text of texts) await expect(part).toContainText(text, { useInnerText: true });
}
export async function neverSays(part: Locator, ...texts: string[]) {
  for (const text of texts) await expect(part).not.toContainText(text, { useInnerText: true });
}

export const test = base.extend<{ planner: Planner; problems: string[] }>({
  /** Errors and warnings from any tab. A test that expects one takes it out of the list. */
  problems: [async ({ context }, use) => {
    const problems: string[] = [];
    context.on("weberror", (error) => void problems.push(error.error().message));
    context.on("console", (message) => void (["error", "warning"].includes(message.type()) && problems.push(message.text())));
    await use(problems);
    expect(problems).toEqual([]);
  }, { auto: true }],
  planner: async ({ page }, use) => {
    const planner = new Planner(page);
    await page.goto("/");
    await planner.ready();
    await use(planner);
  },
});
export { expect };
