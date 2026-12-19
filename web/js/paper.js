// Shared display and live account context for the paper trade and journal pages.
(function () {
  "use strict";

  const api = window.BroApi;
  const $ = (id) => document.getElementById(id);
  const POLL_MS = 5000;
  const STALE_MS = 20000;
  const amount = (value, currency = "USD") => value == null ? "—" : `${value} ${currency}`;
  const time = (value) => value ? new Date(value).toLocaleString() : "—";
  const label = (value) => value ? value.replace(/_/g, " ") : "—";

  function node(tag, text) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function list(id, values) {
    $(id).replaceChildren(...values.map((value) => node("li", value)));
  }

  function trailLabel(terms) {
    if (terms.trail_percent != null) return `${terms.trail_percent}%`;
    return amount(terms.trail_amount);
  }

  function renderReviewMetrics(id, review) {
    const { request, terms, estimate, risk } = review;
    const prices = terms || request;
    const trailing = terms?.stop_type === "trailing_stop" || request.exit_type === "trailing";
    const values = [
      ["Buy limit (DAY)", amount(prices.entry_price)],
      [trailing ? "Initial sell trailing stop (GTC)" : "Sell stop (GTC)", amount(prices.stop_price)],
      ...(trailing ? [["Trail distance", trailLabel(prices)]] : [["Sell target (GTC)", amount(prices.target_price)]]),
      ["Reviewed shares", terms?.quantity ?? estimate?.quantity ?? request.quantity],
      ["Maximum shares at review", review.maximum_quantity],
      ["Entry value", amount(estimate?.entry_value_usd)],
      ["Estimated entry commission", amount(estimate?.entry_commission_usd)],
      ["Estimated stop commission", amount(estimate?.stop_commission_usd)],
      ["Estimated loss at stop", amount(estimate?.loss_at_stop_usd)],
      ...(trailing ? [] : [
        ["Estimated target commission", amount(estimate?.target_commission_usd)],
        ["Estimated net reward", amount(estimate?.net_reward_usd)],
        ["Net reward/risk", estimate?.net_reward_to_risk != null ?
          `${Number(estimate.net_reward_to_risk).toFixed(2)} R` : null],
      ]),
      ["Available virtual budget", amount(risk?.available_budget_usd)],
    ];
    $(id).replaceChildren(...values.map(([name, value]) => {
      const box = node("div");
      box.append(node("dt", name), node("dd", value ?? "—"));
      return box;
    }));
  }

  function banner(id, message, kind = "") {
    const element = $(id);
    if (element.textContent !== message) element.textContent = message;
    element.className = `banner ${kind}`;
    element.hidden = !message;
  }

  function errorText(error) {
    return [error.message, ...(error.problems || [])].join(" ");
  }

  function table(id, rows, columns, empty) {
    const contents = rows.map((values) => {
      const tr = node("tr");
      for (const value of values) {
        if (value instanceof Node) {
          const cell = node("td");
          cell.append(value);
          tr.append(cell);
        } else {
          tr.append(node("td", value ?? "—"));
        }
      }
      return tr;
    });
    if (!contents.length) {
      const row = node("tr");
      const cell = node("td", empty);
      cell.colSpan = columns;
      row.append(cell);
      contents.push(row);
    }
    $(id).replaceChildren(...contents);
  }

  function journalHref(account, proposal, offset = 0) {
    const query = new URLSearchParams();
    if (account) query.set("account", account);
    if (proposal) query.set("proposal", proposal);
    if (offset) query.set("offset", offset);
    return query.size ? `journal.html?${query}` : "journal.html";
  }

  function accountBlock(context, requestedAccount) {
    const view = context.view;
    const connection = view?.connection;
    if (!context.accountAvailable) return "Waiting for a current account snapshot.";
    if (connection?.state !== "connected" || connection?.account_type !== "paper" || !connection.account_id) {
      return "Connect to the IBKR paper account from the Account page.";
    }
    if (requestedAccount && connection.account_id !== requestedAccount) {
      return "The connected paper account does not own this proposal.";
    }
    const age = Date.now() - Date.parse(view.broker_updated_at);
    if (view.stale || view.account?.account_id !== connection.account_id || !Number.isFinite(age) || age > STALE_MS) {
      return view.stale_reason || "Waiting for a fresh IBKR account snapshot.";
    }
    return "";
  }

  function renderContext(context) {
    const view = context.view;
    $("paper-version").textContent = `Version: ${context.status?.version ?? "—"}`;
    $("paper-broker").textContent = `IBKR: ${label(view?.connection?.state)}`;
    $("paper-backend").textContent = context.live ? "Backend: live" :
      context.status || context.accountAvailable ? "Backend: reachable" : "Backend: waiting";
    const reason = accountBlock(context);
    banner("paper-stale", reason, "stale");
    const session = context.session;
    const hours = session?.opens_at ? ` · ${time(session.opens_at)} to ${time(session.closes_at)} (local)` : "";
    $("paper-session").textContent = session ?
      `${session.trading_date} US session: ${session.block_reason || "Open"}${hours}` :
      "US session status unavailable.";
    const values = [...new Set([
      ...(context.status?.warnings ?? []).map((warning) => warning.message),
      ...(view?.warnings ?? []),
    ])];
    list("paper-warnings-list", values);
    $("paper-warnings").hidden = !values.length;
  }

  function watchAccount(update) {
    const context = {
      view: null, accountAvailable: false, live: false, status: null, session: null, settings: null,
    };
    let polling = false;
    let sequence = 0;
    let lastFrame = 0;
    let socket;

    function publish() {
      renderContext(context);
      update(context);
    }

    async function poll() {
      if (polling) return;
      polling = true;
      if (context.live && Date.now() - lastFrame > STALE_MS) socket.close();
      const started = sequence;
      try {
        const [status, session, settings, account] = await Promise.allSettled([
          api.status(), api.usSession(), api.settings(), context.live ? null : api.account(),
        ]);
        context.status = status.status === "fulfilled" ? status.value : null;
        context.session = session.status === "fulfilled" ? session.value : null;
        context.settings = settings.status === "fulfilled" ? settings.value.settings : null;
        if (started === sequence && !context.live) {
          context.accountAvailable = account.status === "fulfilled" && Boolean(account.value);
          if (context.accountAvailable) context.view = account.value;
        }
        publish();
      } finally {
        polling = false;
      }
    }

    function connect() {
      socket = api.accountStream();
      const deadline = setTimeout(() => socket.close(), STALE_MS);
      socket.onmessage = (event) => {
        const frame = JSON.parse(event.data);
        if (frame.type !== "snapshot") return;
        clearTimeout(deadline);
        sequence += 1;
        lastFrame = Date.now();
        context.view = frame.data;
        context.accountAvailable = context.live = true;
        publish();
      };
      socket.onclose = () => {
        clearTimeout(deadline);
        sequence += 1;
        context.accountAvailable = context.live = false;
        publish();
        void poll();
        setTimeout(connect, 2000);
      };
    }

    if (!["http:", "https:"].includes(location.protocol)) {
      banner("paper-stale", "Open this page through the web server: python web\\serve.py.", "error");
      return;
    }
    publish();
    connect();
    void poll();
    setInterval(poll, POLL_MS);
  }

  window.PaperPage = {
    $, accountBlock, amount, banner, errorText, journalHref, label, list, node,
    renderReviewMetrics, table, time, trailLabel, watchAccount,
  };
})();
