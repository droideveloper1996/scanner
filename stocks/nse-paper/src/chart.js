const symbolField = document.querySelector("#chart-symbol");
const canvas = document.querySelector("#market-chart");
const context = canvas.getContext("2d");
const statusLine = document.querySelector("#chart-status");
const candleReadout = document.querySelector("#candle-readout");
const readTitle = document.querySelector("#read-title");
const readLevels = document.querySelector("#read-levels");
const timeLabel = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const dateLabel = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", day: "numeric", month: "short",
});
const price = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const volume = new Intl.NumberFormat("en-IN");
const colours = { buy: "#cde7a8", sell: "#ffafaa", mixed: "#9caca3" };
const pressureLabel = { buy: "Buy pressure", sell: "Sell pressure", mixed: "Mixed pressure" };
let view;
let pickedTime;
let request;
let coordinates;

function stamp(value) {
  const parsed = new Date(value);
  return `${dateLabel.format(parsed)} ${timeLabel.format(parsed)} IST`;
}

function visibleBars() {
  // Keep candles wide enough to inspect on a phone.
  return view?.bars.slice(-Math.max(16, Math.min(50, Math.floor((canvas.clientWidth - 72) / 10)))) ?? [];
}

function updateReadout(bar) {
  if (!bar) return;
  const rvol = bar.rvol === null ? "" : ` · RVOL ${bar.rvol.toFixed(2)}×`;
  candleReadout.textContent = `${stamp(bar.time)} · ${bar.closed ? "Closed" : "Forming"} · ${pressureLabel[bar.pressure]}`
    + ` | O ${price.format(bar.open)}  H ${price.format(bar.high)}  L ${price.format(bar.low)}  C ${price.format(bar.close)}`
    + ` | Volume ${volume.format(bar.volume)} shares${rvol}`;
}

function paint() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
  context.clearRect(0, 0, width, height);
  const bars = visibleBars();
  coordinates = undefined;
  if (!bars.length || width < 120) return;

  const left = 10, right = width - 64, top = 14;
  const priceEnd = height * 0.66, volumeTop = priceEnd + 22, bottom = height - 29;
  const low = Math.min(...bars.map(bar => bar.low));
  const high = Math.max(...bars.map(bar => bar.high));
  const padding = Math.max((high - low) * 0.07, 0.05);
  const range = high - low + 2 * padding;
  const maxVolume = Math.max(1, ...bars.map(bar => bar.volume));
  const step = (right - left) / bars.length;
  const body = Math.max(2, Math.min(12, step * 0.65));
  const y = value => top + (high + padding - value) / range * (priceEnd - top);
  const picked = bars.find(bar => bar.time === pickedTime) ?? bars.at(-1);
  const selectedIndex = bars.indexOf(picked);
  coordinates = { left, right, step, bars };
  updateReadout(picked);

  const line = (x1, y1, x2, y2) => {
    context.beginPath();
    context.moveTo(x1, y1);
    context.lineTo(x2, y2);
    context.stroke();
  };
  context.font = "11px ui-monospace, monospace";
  context.textBaseline = "middle";
  context.fillStyle = colours.mixed;
  context.strokeStyle = "#35453b";
  for (let i = 0; i < 5; i++) {
    const level = high + padding - range * i / 4;
    line(left, y(level), right, y(level));
    context.fillText(price.format(level), right + 6, y(level), 56);
  }
  line(left, volumeTop, right, volumeTop);
  line(left, bottom, right, bottom);
  context.fillText(new Intl.NumberFormat("en-IN", { notation: "compact" }).format(maxVolume),
    right + 6, volumeTop, 54);
  context.fillText("0", right + 6, bottom);

  context.fillStyle = "#27352d";
  context.fillRect(left + step * selectedIndex, top, step, bottom - top);
  bars.forEach((bar, index) => {
    const x = left + step * (index + 0.5);
    const candleColour = bar.close > bar.open ? colours.buy : bar.close < bar.open ? colours.sell : colours.mixed;
    const bodyStart = Math.min(y(bar.open), y(bar.close));
    const bodyHeight = Math.max(1, Math.abs(y(bar.open) - y(bar.close)));
    context.globalAlpha = bar.closed ? 1 : 0.55;
    context.strokeStyle = candleColour;
    context.fillStyle = candleColour;
    line(x, y(bar.high), x, y(bar.low));
    if (bar.closed) context.fillRect(x - body / 2, bodyStart, body, bodyHeight);
    else context.strokeRect(x - body / 2, bodyStart, body, bodyHeight);
    context.fillStyle = colours[bar.pressure];
    const volumeHeight = bar.volume / maxVolume * (bottom - volumeTop);
    context.fillRect(x - body / 2, bottom - volumeHeight, body, volumeHeight);
  });
  context.globalAlpha = 1;
  context.fillStyle = colours.mixed;
  const labelStep = Math.max(1, Math.ceil(100 / step));
  for (let index = 0; index < bars.length; index += labelStep) {
    const date = new Date(bars[index].time);
    context.fillText(`${dateLabel.format(date)} ${timeLabel.format(date)}`, left + step * index, bottom + 14, 94);
  }
}

function showSnapshot(result) {
  view = result;
  const latest = view.bars.at(-1);
  const read = view.verdict;
  const feed = view.lagging ? "No fresh candle during regular hours" :
    view.current_session && view.regular_hours ? "Current session" :
    view.current_session ? "Outside regular hours" : "Last available session";
  statusLine.textContent = `Yahoo Finance (may be delayed) · 30s refresh · ${feed} · Latest candle ${stamp(latest.time)}`;
  readTitle.textContent = read.title;
  readTitle.closest(".read-panel").dataset.kind = read.kind;
  document.querySelector("#read-reason").textContent = read.reason;
  document.querySelector("#read-time").textContent = read.time ? `Last closed candle · ${stamp(read.time)}` : "";
  readLevels.hidden = read.upper === undefined;
  if (!readLevels.hidden) {
    document.querySelector("#upper-label").textContent = read.kind === "sell" ? "Invalidation above" : "Strength above";
    document.querySelector("#lower-label").textContent = read.kind === "buy" ? "Invalidation below" : "Weakness below";
    document.querySelector("#read-upper").textContent = `₹${price.format(read.upper)}`;
    document.querySelector("#read-lower").textContent = `₹${price.format(read.lower)}`;
  }
  paint();
}

async function refresh() {
  if (!symbolField.value || document.hidden) return;
  request?.abort();
  const controller = new AbortController();
  request = controller;
  const symbol = symbolField.value;
  try {
    const response = await fetch(`/api/candles?symbol=${encodeURIComponent(symbol)}`, { signal: controller.signal });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error);
    if (!controller.signal.aborted) showSnapshot(payload);
  } catch (error) {
    if (controller.signal.aborted) return;
    statusLine.textContent = view
      ? `Refresh unavailable · showing cached ${view.symbol} candles from the ${stamp(view.fetched_at)} fetch`
      : "Candles unavailable. The chart will try again in 30 seconds.";
  }
}

symbolField.addEventListener("change", () => {
  const address = new URL(window.location.href);
  address.searchParams.set("symbol", symbolField.value);
  window.history.replaceState({}, "", address);
  pickedTime = undefined;
  view = undefined;
  statusLine.textContent = `Loading ${symbolField.value} candles…`;
  candleReadout.textContent = "";
  readTitle.textContent = "Waiting for data";
  readTitle.closest(".read-panel").dataset.kind = "wait";
  document.querySelector("#read-reason").textContent = "";
  document.querySelector("#read-time").textContent = "";
  readLevels.hidden = true;
  paint();
  refresh();
});
canvas.addEventListener("pointermove", event => {
  if (!coordinates) return;
  const { bars, left, right, step } = coordinates;
  const x = Math.max(left, Math.min(right - 0.1, event.offsetX));
  const time = bars[Math.floor((x - left) / step)].time;
  if (pickedTime !== time) {
    pickedTime = time;
    paint();
  }
});
canvas.addEventListener("pointerleave", () => { pickedTime = undefined; paint(); });
canvas.addEventListener("keydown", event => {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  const bars = visibleBars();
  if (!bars.length) return;
  event.preventDefault();
  const index = pickedTime ? bars.findIndex(bar => bar.time === pickedTime) : bars.length - 1;
  pickedTime = bars[Math.max(0, Math.min(bars.length - 1, index + (event.key === "ArrowLeft" ? -1 : 1)))].time;
  paint();
});
new ResizeObserver(paint).observe(canvas);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
window.setInterval(refresh, 30_000);
refresh();
