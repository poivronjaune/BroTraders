(function () {
  "use strict";

  const get = (id) => document.getElementById(`replay-${id}`);
  const filters = get("filters");
  const { exchange, ticker, day } = filters.elements;
  const speedForm = get("speed-form");
  const speed = speedForm.elements.speed;
  const actions = ["play", "pause", "step", "restart"];
  const eastern = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const marketTime = (value) => eastern.format(new Date(value));
  const selected = new URLSearchParams(location.search);

  let groups = [];
  let state = null;
  let socket;
  let online = false;
  let pending = false;
  let sequence = -1;
  let retry = 1000;

  function showError(message) {
    get("error").textContent = message;
    get("error").hidden = !message;
  }

  function tickerOptions() {
    const choices = groups.find((group) => group.exchange === exchange.value)?.tickers || [];
    get("tickers").replaceChildren(...choices.map((symbol) => new Option(symbol, symbol)));
  }

  function controls() {
    for (const field of [exchange, ticker, day]) field.disabled = !groups.length;
    filters.querySelector("button").disabled = !online || pending || !groups.length;
    const disabled = !online || pending || !state;
    const status = state?.status;
    get("play").disabled = disabled || status !== "paused";
    get("step").disabled = disabled || status !== "paused";
    get("pause").disabled = disabled || status !== "playing";
    get("restart").disabled = disabled;
    speed.disabled = disabled;
    speedForm.querySelector("button").disabled = disabled;
  }

  function cell(text) {
    const item = document.createElement("td");
    item.textContent = text;
    return item;
  }

  function renderBars(bars) {
    const rows = bars.slice(-12).reverse().map((bar) => {
      const line = document.createElement("tr");
      line.append(...[marketTime(bar.timestamp), bar.open, bar.high, bar.low, bar.close, bar.volume].map(cell));
      return line;
    });
    if (!rows.length) {
      const line = document.createElement("tr");
      const empty = cell("No completed bars yet.");
      empty.colSpan = 6;
      line.append(empty);
      rows.push(line);
    }
    get("bars").replaceChildren(...rows);
  }

  function update(next, version) {
    if (version <= sequence) return;
    sequence = version;
    if (!next || next.session_id !== state?.session_id || next.speed !== state?.speed) {
      speed.value = next?.speed ?? 1;
    }
    state = next;
    const elapsed = next ? (Date.parse(next.time) - Date.parse(next.opens_at)) / 60000 : 0;
    const captions = { paused: "Paused", playing: "Playing", finished: "Finished" };
    const values = next ? {
      series: `${next.exchange} · ${next.ticker} · ${next.day}`,
      source: next.source,
      status: `${captions[next.status]} · ${next.speed}×`,
      time: marketTime(next.time),
      hours: `${marketTime(next.opens_at)}–${marketTime(next.closes_at)}`,
      coverage: `${next.available_bars} / ${next.expected_minutes} minutes`,
      elapsed: `${elapsed} / ${next.expected_minutes}`,
      missing: elapsed - next.bars.length,
    } : { status: "No session" };
    for (const key of ["series", "source", "status", "time", "hours", "coverage", "elapsed", "missing"]) {
      get(key).textContent = values[key] ?? "—";
    }
    get("minute").textContent = !next ? "Open a session to begin." :
      next.last_minute_had_bar === null ? "At session open. No minutes have completed." :
        `Minute ending ${marketTime(next.time)} ET: ${next.last_minute_had_bar ? "bar available." : "gap — no bar."}`;
    renderBars(next?.bars || []);
    controls();
  }

  function connect() {
    get("connection").textContent = "Connecting to the replay stream…";
    const current = BroApi.replayStream();
    socket = current;
    current.onmessage = (event) => {
      if (socket !== current) return;
      const message = JSON.parse(event.data);
      if (message.type !== "snapshot") return;
      if (!online) {
        sequence = -1;
        online = true;
        retry = 1000;
        get("connection").textContent = "Connected to the simulated backend.";
      }
      update(message.data, message.sequence);
    };
    current.onclose = () => {
      if (socket !== current) return;
      online = false;
      get("connection").textContent = "Replay stream disconnected; reconnecting…";
      controls();
      window.setTimeout(connect, retry);
      retry = Math.min(retry * 2, 8000);
    };
  }

  async function send(command) {
    if (!online || pending) return;
    pending = true;
    const current = socket;
    showError("");
    controls();
    try {
      const next = await command();
      if (socket === current && online) update(next, next.sequence);
    } catch (error) {
      if (socket === current) showError(error.message);
    } finally {
      pending = false;
      controls();
    }
  }

  exchange.addEventListener("change", tickerOptions);
  filters.addEventListener("submit", (event) => {
    event.preventDefault();
    send(() => BroApi.openReplay({ exchange: exchange.value, ticker: ticker.value.trim(), day: day.value }));
  });
  for (const action of actions) {
    get(action).addEventListener("click", () => send(() => BroApi.replayControl(state.session_id, { action })));
  }
  speedForm.addEventListener("submit", (event) => {
    event.preventDefault();
    send(() => BroApi.replayControl(state.session_id, { action: "speed", speed: speed.valueAsNumber }));
  });

  async function init() {
    try {
      const mode = await BroApi.status();
      if (mode.account_mode !== "simulated") {
        get("connection").textContent = "Start the backend with --simulated to use replay.";
        return;
      }
      connect();
      const catalog = await BroApi.historicalCatalog();
      groups = catalog.groups.filter((group) => group.calendar);
      if (!groups.length) {
        showError("No imported series have a supported replay calendar.");
        return;
      }
      exchange.replaceChildren(...groups.map((group) => new Option(group.exchange, group.exchange)));
      if (groups.some((group) => group.exchange === selected.get("exchange"))) {
        exchange.value = selected.get("exchange");
      }
      tickerOptions();
      ticker.value = selected.get("ticker") || "";
      day.value = selected.get("day") || catalog.last_day;
      controls();
    } catch (error) {
      showError(error.message);
    }
  }
  init();
})();
