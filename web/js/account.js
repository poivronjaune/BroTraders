// The account page reads complete snapshots through BroApi.
(function () {
  "use strict";

  const api = window.BroApi;
  const RETRY_MS = 2000;
  const POLL_MS = 5000;
  const STALE_MS = 20000;
  const dash = "—";
  const dollar = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const rateFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
  const $ = (id) => document.getElementById(id);
  const state = {
    view: null, live: false, reachable: false, busy: false,
    received: 0, polling: false, version: null, waitingForConnection: false,
  };

  function money(value, currency) {
    return value == null ? dash : `${dollar.format(value)} ${currency}`;
  }

  function label(value) {
    return value ? value.replace(/_/g, " ") : dash;
  }

  function cell(text, className) {
    const node = document.createElement("td");
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function table(id, rows, columns, empty) {
    const body = $(id);
    const contents = rows.map((cells) => {
      const row = document.createElement("tr");
      row.append(...cells);
      return row;
    });
    if (!contents.length) {
      const row = document.createElement("tr");
      const message = cell(empty);
      message.colSpan = columns;
      row.append(message);
      contents.push(row);
    }
    body.replaceChildren(...contents);
  }

  function renderConnection() {
    const view = state.view;
    const summary = view?.account;
    const connection = view?.connection;
    const updated = view?.broker_updated_at;
    const time = $("last-update");
    if (updated) time.dateTime = updated;
    else time.removeAttribute("datetime");
    time.textContent = updated ? new Date(updated).toLocaleString() : dash;

    $("chip-version").textContent = `Version: ${state.version ?? dash}`;
    const broker = $("chip-broker");
    broker.textContent = `IBKR: ${label(connection?.state)}`;
    broker.classList.toggle("ok", connection?.state === "connected" && !view.stale);
    if (state.waitingForConnection && connection?.state === "connected" && !connection.message) {
      message("Connected to IBKR.", "success");
    }
    $("chip-backend").textContent = state.live ? "Backend: live" :
      state.reachable ? "Backend: reachable" : "Backend: waiting";
    $("chip-backend").classList.toggle("ok", state.live);
    $("account-detail").textContent = summary ?
      `${summary.account_id} · Base currency ${summary.base_currency}` : "No broker snapshot yet.";

    let reason = view?.stale ? view.stale_reason || "No recent broker update." : null;
    if (!state.reachable) reason = "Backend not reachable. Start it with python -m brotools.api.";
    else if (!state.live) reason = "Live stream unavailable. Retrying; showing the last available snapshot.";
    else if (!view) reason = "Waiting for live account data.";
    else if (!reason && updated && Date.now() - Date.parse(updated) > STALE_MS) {
      reason = "No recent broker update.";
    }
    const stale = $("stale");
    const staleText = reason ? `Account data may be stale. ${reason}` : "";
    if (stale.textContent !== staleText) stale.textContent = staleText;
    stale.classList.toggle("stale", Boolean(view));
    stale.hidden = !reason;

    for (const id of ["connect", "disconnect", "apply-adjustment", "reset-budget"]) {
      $(id).disabled = state.busy || !state.reachable;
    }
    if (connection?.state === "connected" && !connection.message && !view.stale) {
      $("connect").disabled = true;
    }
  }

  function renderBalances(summary) {
    const balances = summary?.balances ?? [];
    const rates = new Map(balances.map((balance) => [balance.currency, Number(balance.rate_to_base)]));
    if (summary) rates.set(summary.base_currency, 1);
    const cad = rates.get("CAD");
    const usd = rates.get("USD");
    const cadPerUsd = cad > 0 && usd > 0 ? usd / cad : null;
    const asOf = summary?.as_of ? ` · ${new Date(summary.as_of).toLocaleString()}` : "";
    $("exchange-rate").textContent = cadPerUsd ?
      `1 USD = ${rateFormat.format(cadPerUsd)} CAD · 1 CAD = ${rateFormat.format(1 / cadPerUsd)} USD${asOf}` :
      "CAD/USD rate unavailable.";
    table("balances", balances.map((balance) => {
      const other = balance.currency === "CAD" ? "USD" : "CAD";
      const targetRate = rates.get(other);
      const projected = targetRate > 0 ? Number(balance.cash) * rates.get(balance.currency) / targetRate : null;
      return [
        cell(balance.currency), cell(money(balance.cash, balance.currency)),
        cell(`1 ${balance.currency} = ${rateFormat.format(balance.rate_to_base)} ${summary.base_currency}`),
        cell(money(projected, other)),
      ];
    }), 4, summary ? "No currency balances reported." : "No broker snapshot yet.");
  }

  function renderPortfolio(view) {
    const { account, budget, risk } = view;
    const known = Boolean(account);
    $("net-liquidation").textContent = money(account?.net_liquidation, account?.base_currency);
    $("total-cash").textContent = money(account?.total_cash, account?.base_currency);
    $("buying-power").textContent = money(account?.buying_power, account?.base_currency);
    $("daily-pnl").textContent = money(account?.daily_pnl, account?.base_currency);
    $("budget-total").textContent = money(budget.budget_usd, "USD");
    $("budget-used").textContent = known ? money(budget.used_usd, "USD") : dash;
    $("budget-available").textContent = known ? money(budget.available_usd, "USD") : dash;
    $("budget-available").classList.toggle("warning", known && budget.negative_available);
    $("net-realized").textContent = money(budget.realized_pnl_usd, "USD");
    $("budget-detail").textContent = [
      `Start ${money(budget.starting_usd, "USD")}`,
      `Adjustments ${money(budget.adjustments_usd, "USD")}`,
      ...(known ? [
        `Position cost ${money(budget.open_position_cost_usd, "USD")}`,
        `Entry orders ${money(budget.open_order_reserve_usd, "USD")}`,
      ] : []),
    ].join(" · ");
    $("commissions").textContent = Object.entries(budget.commissions)
      .map(([currency, amount]) => money(amount, currency)).join(" · ") || "None recorded";

    $("open-risk").textContent = known ? money(risk.total_open_risk_usd, "USD") : dash;
    $("loss-limit").textContent = money(risk.daily_loss_limit_usd, "USD");
    const loss = $("loss-status");
    if (risk.daily_pnl_usd == null) loss.textContent = "Daily loss status unavailable.";
    else {
      const status = risk.daily_loss_limit_exceeded ? "Daily loss limit reached" : "Current P&L within threshold";
      loss.textContent = `${status} · Today's P&L: ${money(risk.daily_pnl_usd, "USD")}`;
    }
    loss.classList.toggle("warning", risk.daily_loss_limit_exceeded);
    $("no-stop").textContent = risk.positions_without_stop ?
      `Positions without a usable priced stop: ${risk.positions_without_stop}` : "";

    $("warning-list").replaceChildren(...view.warnings.map((warning) => {
      const item = document.createElement("li");
      item.textContent = warning;
      return item;
    }));
    $("account-warnings").hidden = !view.warnings.length;
    renderBalances(account);

    const risks = new Map(risk.positions.map((row) => [instrumentKey(row.instrument), row]));
    table("positions", view.positions.map((position) => {
      const { currency, symbol } = position.instrument;
      const row = risks.get(instrumentKey(position.instrument));
      const stop = row?.risk_kind === "no_stop_whole_value" ? "No usable stop" : money(row?.stop_price, currency);
      const estimate = money(row?.risk_usd, "USD");
      return [
        cell(symbol), cell(position.quantity), cell(money(position.average_cost, currency)),
        cell(money(position.market_price, currency)), cell(money(position.market_value, currency)),
        cell(money(position.unrealized_pnl, currency)), cell(stop, row?.flagged ? "warning" : ""),
        cell(row?.message ? `${estimate} · ${row.message}` : estimate, row?.flagged ? "warning" : ""),
      ];
    }), 8, known ? "No open positions." : "No broker snapshot yet.");

    table("orders", view.orders.map((order) => {
      const { currency, symbol } = order.instrument;
      return [
        cell(symbol), cell(label(order.side)), cell(label(order.order_type)),
        cell(order.quantity), cell(order.filled_quantity), cell(money(order.limit_price, currency)),
        cell(money(order.stop_price, currency)), cell(label(order.status)), cell(label(order.time_in_force)),
      ];
    }), 9, known ? "No working orders." : "No broker snapshot yet.");
  }

  function instrumentKey(instrument) {
    return instrument.broker_id ?? JSON.stringify([instrument.symbol, instrument.currency, instrument.exchange]);
  }

  function showSnapshot(view) {
    state.view = view;
    state.reachable = true;
    renderPortfolio(view);
    renderConnection();
  }

  async function readVersion() {
    try {
      const status = await api.status();
      if (status.account_mode === "simulated") {
        location.replace("replay.html");
        return;
      }
      state.version = status.version;
      renderConnection();
    } catch {
      // Transport and account errors are handled by the stream and REST fallback.
    }
  }

  async function poll() {
    if (state.live || state.polling || state.busy) return;
    state.polling = true;
    const received = state.received;
    try {
      const view = await api.account();
      if (received === state.received && !state.busy) showSnapshot(view);
      if (!state.version) void readVersion();
    } catch (error) {
      if (received === state.received) state.reachable = error.kind !== "unreachable";
      if (error.status === 404 && !state.version) void readVersion();
      renderConnection();
    } finally {
      state.polling = false;
    }
  }

  function openStream() {
    const socket = api.accountStream();
    const deadline = setTimeout(() => socket.close(), STALE_MS);
    socket.onmessage = (event) => {
      const frame = JSON.parse(event.data);
      if (frame.type !== "snapshot") return;
      if (!state.live) void readVersion();
      clearTimeout(deadline);
      state.received += 1;
      state.live = true;
      showSnapshot(frame.data);
    };
    socket.onclose = () => {
      clearTimeout(deadline);
      state.live = false;
      renderConnection();
      void poll();
      setTimeout(openStream, RETRY_MS);
    };
  }

  function message(text, kind, waitingForConnection = false) {
    const banner = $("action-message");
    $("action-message-text").textContent = text;
    banner.className = `banner account-notice ${kind}`;
    banner.hidden = !text;
    state.waitingForConnection = waitingForConnection;
  }

  async function perform(request, success, waitingForConnection = false) {
    if (state.busy) return;
    state.busy = true;
    state.received += 1;  // Ignore any fallback request that was already in flight.
    const received = state.received;
    message("", "");
    renderConnection();
    try {
      const reply = await request();
      if (reply.budget && received === state.received) showSnapshot(reply);
      message(success, "success", waitingForConnection);
      return true;
    } catch (error) {
      message([error.message, ...(error.problems ?? [])].join(" "), "error");
      return false;
    } finally {
      state.busy = false;
      renderConnection();
      void poll();
    }
  }

  if (!["http:", "https:"].includes(location.protocol)) {
    $("stale").textContent = "Open this page through the web server: python web\\serve.py.";
    return;
  }

  $("close-action-message").addEventListener("click", () => message("", ""));
  $("connect").addEventListener("click", () => perform(api.connect, "Connection requested.", true));
  $("disconnect").addEventListener("click", () => perform(api.disconnect, "Disconnected. Automatic retries paused."));
  $("reset-budget").addEventListener("click", async () => {
    if (!window.confirm("Reset the budget to the amount in Setup? Open positions will still count as used.")) return;
    if (await perform(() => api.resetBudget($("budget-note").value.trim()), "Budget reset.")) {
      $("budget-note").value = "";
    }
  });
  $("budget-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const amount = $("adjustment").value.trim();
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(amount) || Number(amount) === 0) {
      message("Enter a nonzero USD amount with a dot for decimals, for example -25.50.", "error");
      $("adjustment").focus();
      return;
    }
    if (await perform(() => api.adjustBudget(amount, $("budget-note").value.trim()), "Adjustment recorded.")) {
      $("adjustment").value = "";
      $("budget-note").value = "";
    }
  });

  openStream();
  void poll();
  setInterval(() => {
    renderConnection();
    void poll();
  }, POLL_MS);
})();
