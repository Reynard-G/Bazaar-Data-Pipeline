// Live prices: from our own server, or straight from Hypixel while the server can't answer.
import averages from "./averages.json";
import { patch, type Changes } from "./delta";
import { HYPIXEL, taxTimesOf, toMarket, trim, type Book, type Daily, type Election, type Feed } from "./feed";
import { checks, receive, type Answer } from "./usePlanner";

const SECOND = 1000, MINUTE = 60 * SECOND;
/** New prices are ready about 2 seconds after Hypixel's 20-second mark. */
const NEXT_BOOK = 22 * SECOND, SLOWEST = MINUTE, BACKUP_WAIT = 40 * SECOND, BACKUP_FOR = 10 * MINUTE, DAILY_FOR = 6 * 60 * MINUTE;

let serverAhead = 0;
const serverNow = () => Date.now() + serverAhead;

async function ask(url: string, options?: RequestInit) {
  const answer = await fetch(url, { signal: AbortSignal.timeout(15 * SECOND), ...options });
  if (!answer.ok) throw new Error(`${url} answered ${answer.status}`);
  return answer;
}
const hypixel = async <Reply>(path: string): Promise<Reply> => (await ask(HYPIXEL + path, { cache: "no-store", credentials: "omit" })).json();

let daily: Daily | null = null, dailyRead = -Infinity;
/** Keeps the last good copy when a newer one can't be read. */
async function readDaily() {
  if (Date.now() - dailyRead < DAILY_FOR && daily) return;
  try {
    const answer = await ask("daily.json", { cache: "no-cache" });
    daily = await answer.json();
    dailyRead = Date.now();
  } catch (error) {
    console.warn("Couldn’t read past prices.", error);
  }
}

/** The last prices our server sent, which it can send changes against. Prices from the backup never go here. */
let held: Feed | null = null, canPatch = true;
async function fromServer(): Promise<Feed> {
  // Changes are applied to the prices they were asked against, even if another check finishes first.
  const base = canPatch ? held : null;
  const answer = await fetch(base ? `live?since=${base.taken}` : "live", { cache: "no-store", signal: AbortSignal.timeout(15 * SECOND) });
  if (answer.status === 404 && base) {
    // An older version of the server, after a rollback, only sends everything.
    canPatch = false;
    held = null;
    return fromServer();
  }
  if (!answer.ok) throw new Error(`live answered ${answer.status}`);
  const sent = Number(answer.headers.get("x-now"));
  const reply: Feed | Changes = await answer.json();
  if (sent) serverAhead = sent - Date.now();
  if (!("steps" in reply)) return (held = reply);
  try {
    return (held = patch(base!, reply));
  } catch (error) {
    console.warn("Couldn’t apply the changes, so reading everything.", error);
    held = null;
    return fromServer();
  }
}
let taxTimes = 1;
async function fromHypixel(): Promise<Feed> {
  const mayor = hypixel<Election>("resources/skyblock/election").then((election) => (taxTimes = taxTimesOf(election))).catch(() => taxTimes);
  const [book, times] = await Promise.all([hypixel<Book>("skyblock/bazaar"), mayor]);
  return trim(book, times);
}

/** When the server stopped answering. The backup downloads far more, so it doesn't run for long unasked. */
let backupSince: number | null = null;
async function newest(): Promise<Feed> {
  try {
    const feed = await fromServer();
    backupSince = null;
    return feed;
  } catch (error) {
    // Asks for everything next time, so that a server that can't send changes, such as a rolled back one, still works.
    held = null;
    backupSince ??= Date.now();
    if (Date.now() - backupSince > BACKUP_FOR) throw error;
    return fromHypixel();
  }
}

let taken = 0, unchanged = 0, timer: ReturnType<typeof setTimeout> | undefined;
async function read(): Promise<Answer> {
  const [feed] = await Promise.all([newest(), readDaily()]);
  unchanged = feed.taken > taken ? 0 : unchanged + 1;
  taken = Math.max(taken, feed.taken);
  return { market: toMarket(feed, daily, averages), now: serverNow() };
}
function wait() {
  if (checks.value.failed) return SLOWEST;
  if (backupSince !== null) return BACKUP_WAIT;
  // Slows down when Hypixel stops publishing, so a stuck book doesn't use up the server's daily limit.
  return unchanged ? Math.min(SLOWEST, 5 * SECOND * 2 ** (unchanged - 1)) : Math.max(2 * SECOND, taken + NEXT_BOOK - serverNow());
}
function checkLater() {
  clearTimeout(timer);
  // A hidden page checks as soon as it is looked at again.
  timer = document.hidden ? undefined : setTimeout(check, wait());
}
let checking = false;
async function check() {
  if (checking) return;
  checking = true;
  try {
    receive(await read());
    setFailed(false);
  } catch (error) {
    console.warn("Couldn’t check for newer prices.", error);
    setFailed(true);
  }
  checking = false;
  checkLater();
}
/** The player asked, so the backup may run again. */
function checkNow() {
  if (backupSince !== null) backupSince = Date.now();
  void check();
}
const setFailed = (failed: boolean) => (checks.value = { failed, retry: checkNow });

let isWatching = false;
/** The first prices. Later ones are offered to the player as they arrive. */
export async function fetchPrices(): Promise<Answer> {
  if (backupSince !== null) backupSince = Date.now();
  const answer = await read();
  setFailed(false);
  if (!isWatching) document.addEventListener("visibilitychange", () => (document.hidden ? clearTimeout(timer) : void check()));
  isWatching = true;
  checkLater();
  return answer;
}
