// Live prices: from our own server, or straight from Hypixel while the server can't answer.
import averages from "./averages.json";
import { patch, type Changes } from "./delta";
import { HYPIXEL, taxTimesOf, toMarket, trim, type Book, type Daily, type Election, type Feed } from "./feed";
import { checks, receive, type Answer } from "./usePlanner";

const SECOND = 1000, MINUTE = 60 * SECOND;
/** The server is heard from at least once a minute, even when prices stay the same. */
const FIRST_WORD = 15 * SECOND, SILENCE = 75 * SECOND;
const BACKUP_WAIT = 40 * SECOND, BACKUP_FOR = 10 * MINUTE, SLOWEST = 5 * MINUTE, DAILY_FOR = 6 * 60 * MINUTE;

let serverAhead = 0;
const serverNow = () => Date.now() + serverAhead;

async function ask(url: string, options: RequestInit) {
  const answer = await fetch(url, { signal: AbortSignal.timeout(15 * SECOND), ...options });
  if (!answer.ok) throw new Error(`${url} answered ${answer.status}`);
  return answer;
}
const hypixel = async <Reply>(path: string): Promise<Reply> => (await ask(HYPIXEL + path, { cache: "no-store", credentials: "omit" })).json();

let daily: Daily | null = null, dailyRead = -Infinity, readingDaily: Promise<void> | null = null;
/** Keeps the last good copy when a newer one can't be read. */
function readDaily() {
  if (Date.now() - dailyRead < DAILY_FOR && daily) return;
  return (readingDaily ??= fetchDaily().finally(() => (readingDaily = null)));
}
async function fetchDaily() {
  try {
    // The nightly build's newest, or else the ones this version of the page came with.
    const answer = await ask("past", { cache: "no-cache" }).catch(() => ask("daily.json", { cache: "no-cache" }));
    daily = await answer.json();
    dailyRead = Date.now();
  } catch (error) {
    console.warn("Couldn’t read past prices.", error);
  }
}

let taxTimes = 1;
async function fromHypixel(): Promise<Feed> {
  const mayor = hypixel<Election>("resources/skyblock/election").then((election) => (taxTimes = taxTimesOf(election))).catch(() => taxTimes);
  const [book, times] = await Promise.all([hypixel<Book>("skyblock/bazaar"), mayor]);
  return trim(book, times);
}

/** Whoever waits for the first prices. Later ones go straight to the page. */
let first: PromiseWithResolvers<Answer> | null = null;
async function show(feed: Feed) {
  await readDaily();
  const answer: Answer = { market: toMarket(feed, daily, averages), now: serverNow() };
  if (first) first.resolve(answer);
  else receive(answer);
  first = null;
}

/** The last prices our server sent, which it can send changes against. Prices from the backup never go here. */
let held: Feed | null = null;
/** The server sends its time as text, and prices as compressed JSON: everything, or what changed. */
async function take(message: string | ArrayBuffer) {
  if (typeof message === "string") return void (serverAhead = Number(message) - Date.now());
  const reply: Feed | Changes = await new Response(new Response(message).body!.pipeThrough(new DecompressionStream("gzip"))).json();
  held = "steps" in reply ? patch(held!, reply) : reply;
  await show(held);
}

let leave: (() => void) | null = null, retry: ReturnType<typeof setTimeout> | undefined;
/** Connections lost in a row, not counting ones that lasted a minute. */
let losses = 0;
/** When the server stopped answering. The backup downloads far more, so it doesn't run for long unasked. */
let backupSince: number | null = null;

function connect() {
  clearTimeout(retry);
  if (leave) return;
  const url = new URL(held ? `live?since=${held.taken}` : "live", location.href);
  url.protocol = url.protocol.replace("http", "ws");
  const socket = new WebSocket(url), started = Date.now();
  socket.binaryType = "arraybuffer";
  let isHeard = false, taking = Promise.resolve(), silence = setTimeout(() => lose(), FIRST_WORD);
  const end = () => {
    clearTimeout(silence);
    socket.onmessage = socket.onclose = null;
    socket.close();
    leave = null;
  };
  function lose() {
    end();
    losses = Date.now() - started > MINUTE ? 1 : losses + 1;
    void recover(isHeard && losses === 1);
  }
  leave = end;
  socket.onclose = lose;
  socket.onmessage = ({ data }) => {
    clearTimeout(silence);
    silence = setTimeout(lose, SILENCE);
    isHeard = true;
    taking = taking.then(() => take(data)).then(() => {
      backupSince = null;
      if (checks.value.failed) setFailed(false);
    }).catch((error) => {
      console.warn("Couldn’t use what the server sent, so reading everything.", error);
      held = null;
      if (leave === end) lose();
    });
  };
}
/** Connects again soon after a one-off loss. After more, shows Hypixel's own prices meanwhile. */
async function recover(isOneOff: boolean) {
  let wait = 2.5 * SECOND;
  if (!isOneOff) {
    wait = BACKUP_WAIT;
    backupSince ??= Date.now();
    try {
      if (Date.now() - backupSince > BACKUP_FOR) throw new Error("The server hasn’t answered for a while");
      await show(await fromHypixel());
      setFailed(false);
    } catch (error) {
      console.warn("Couldn’t check for newer prices.", error);
      // The page then offers to start over.
      if (first) return first.reject(error);
      setFailed(true);
      wait = Math.min(SLOWEST, MINUTE * 2 ** Math.max(0, losses - 2));
    }
  }
  if (leave || document.hidden) return;
  clearTimeout(retry);
  // Spread out, so pages that lost the server together don't all return at once.
  retry = setTimeout(connect, wait * (0.6 + 0.8 * Math.random()));
}
/** The player asked, so the backup may run again. */
function checkNow() {
  if (backupSince !== null) backupSince = Date.now();
  losses = 0;
  connect();
}
const setFailed = (failed: boolean) => (checks.value = { failed, retry: checkNow });

let isWatching = false, leaving: ReturnType<typeof setTimeout> | undefined;
/** A page left hidden lets go of its connection, and picks up where it was when looked at again. */
function onVisibility() {
  clearTimeout(leaving);
  if (!document.hidden) return connect();
  leaving = setTimeout(() => {
    clearTimeout(retry);
    leave?.();
  }, MINUTE);
}
/** The first prices. Later ones go on the page as they arrive. */
export function fetchPrices(): Promise<Answer> {
  first = Promise.withResolvers<Answer>();
  const { promise } = first;
  held = null;
  if (!isWatching) document.addEventListener("visibilitychange", onVisibility);
  isWatching = true;
  void readDaily();
  setFailed(false);
  checkNow();
  return promise;
}
