(function () {
  "use strict";

  const api = window.BroApi;
  const { $, accountBlock, amount, banner, errorText, journalHref, label, list, node, table, time,
    watchAccount } = window.PaperPage;
  const PAGE_SIZE = 25;
  const REFRESH_MS = 3000;
  const paperId = /^D[A-Za-z0-9]{1,31}$/;
  const params = new URLSearchParams(location.search);
  const requested = params.get("account");
  let account = paperId.test(requested) ? requested : null;
  const selected = account && /^[a-f0-9]{32}$/.test(params.get("proposal")) ? params.get("proposal") : null;
  const requestedOffset = Number(params.get("offset"));
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? requestedOffset : 0;
  let context;
  let overview = null;
  let detail = null;
  let historyAvailable = false;
  let detailAvailable = false;
  let checkingApproval = false;
  let approving = false;
  let writing = false;
  let generation = 0;
  let inFlight = false;
  let requestedAt = 0;

  function stateLabel(state) {
    return {
      proposed: "Awaiting approval",
      claimed: "Approved · waiting for IBKR",
      uncertain: "Submission unconfirmed",
      reconciled: "Reconciled",
    }[state] ?? label(state);
  }

  function fillRows(fills) {
    return fills.map((fill) => [
      time(fill.time), fill.instrument.symbol, label(fill.side), fill.quantity,
      amount(fill.price, fill.currency),
      fill.commission_amount == null ? "Pending" : amount(fill.commission_amount, fill.commission_currency),
      amount(fill.realized_pnl_usd),
    ]);
  }

  function renderOverview(data) {
    const lockout = $("journal-lockout");
    lockout.hidden = !data.daily_loss_lockout;
    const loss = data.daily_loss_lockout;
    lockout.textContent = loss ?
      `Entries locked for the ${loss.trading_date} US trading day · recorded ${time(loss.triggered_at)}` : "";
    list("journal-alerts", data.alerts);
    $("journal-status").textContent = data.reconciled_at ?
      `Account ${account} · IBKR last reconciled ${time(data.reconciled_at)}.` :
      `Account ${account} · No complete broker snapshot has been recorded yet.`;
    table("proposals", data.proposals.map((proposal) => {
      const trade = node("a", `${proposal.instrument.symbol} · ${proposal.instrument.exchange}`);
      trade.href = journalHref(account, proposal.proposal_id, offset);
      return [trade, time(proposal.created_at), stateLabel(proposal.state)];
    }), 3, "No saved proposals on this page.");
    table("external-orders", data.external_orders.map((order) => [
      time(order.updated_at), order.instrument.symbol, label(order.side), label(order.status), order.quantity,
      order.filled_quantity_known ? order.filled_quantity : "Not reported",
      order.durable_order_id || order.broker_order_id,
    ]), 7, "No external orders on this page.");
    table("external-fills", fillRows(data.external_fills), 7, "No external fills on this page.");
    $("journal-history").hidden = Boolean(selected);
    $("journal-newer").hidden = offset === 0;
    $("journal-newer").href = journalHref(account, null, Math.max(0, offset - PAGE_SIZE));
    $("journal-older").hidden = ![data.proposals, data.external_orders, data.external_fills]
      .some((items) => items.length === PAGE_SIZE);
    $("journal-older").href = journalHref(account, null, offset + PAGE_SIZE);
  }

  function renderProtection() {
    if (!detail || !context) return;
    const output = $("protection-status");
    if (accountBlock(context, account)) {
      output.textContent = "Live stop coverage is unavailable for this account.";
      return;
    }
    const id = detail.proposal.review.instrument.broker_id;
    const risk = context.view.risk.positions.find((item) => item.instrument.broker_id === id);
    if (!risk) {
      output.textContent = "No current IBKR position for this contract.";
      return;
    }
    const stop = risk.stop_price == null ? "No usable priced stop reported" :
      `Working stop ${amount(risk.stop_price, risk.instrument.currency)}`;
    output.textContent = `${stop} · ${risk.quantity} shares held${risk.message ? ` · ${risk.message}` : ""}.`;
  }

  function controls() {
    const proposal = detail?.proposal;
    $("save-note").disabled = !detailAvailable || writing;
    $("approval-panel").hidden = !proposal || Boolean(proposal.approval);
    let reason = "";
    if (!detailAvailable || !historyAvailable || checkingApproval) reason = "Waiting for the current journal record.";
    else if (context) reason = accountBlock(context, account);
    else reason = "Waiting for live account data.";
    if (!reason && !context.settings?.account?.paper_order_verification) {
      reason = context.settings ? "Paper order verification is disabled in the settings file." :
        "Verification settings are unavailable.";
    }
    if (!reason) reason = context.session ? context.session.block_reason || "" : "Session status unavailable.";
    if (!reason && (overview?.daily_loss_lockout || context.view?.risk?.daily_loss_limit_exceeded)) {
      reason = "Daily loss limit reached. New paper entries are blocked.";
    }
    $("approval-status").textContent = reason ||
      "Approval can send a bracket to IBKR paper. The backend rechecks risk and sends it at most once.";
    $("confirm-approval").disabled = Boolean(reason) || approving || !proposal || Boolean(proposal.approval);
    $("approve").disabled = $("confirm-approval").disabled || !$("confirm-approval").checked;
    renderProtection();
  }

  function renderDetail(data) {
    const { proposal } = data;
    const { instrument, terms, estimate, warnings, risk } = proposal.approval?.review ?? proposal.review;
    $("trade-detail-title").textContent = `${instrument.symbol} · ${instrument.exchange} · ${instrument.broker_id}`;
    const status = `${stateLabel(proposal.state)} · Saved ${time(proposal.created_at)} · ${account}`;
    if ($("trade-detail-status").textContent !== status) $("trade-detail-status").textContent = status;
    const metrics = [
      ["Shares", terms.quantity],
      ["Buy limit (DAY)", amount(terms.entry_price)],
      ["Sell stop (GTC)", amount(terms.stop_price)],
      ["Sell target (GTC)", amount(terms.target_price)],
      ["Estimated entry commission", amount(estimate.entry_commission_usd)],
      ["Estimated stop commission", amount(estimate.stop_commission_usd)],
      ["Estimated target commission", amount(estimate.target_commission_usd)],
      ["Estimated loss at stop", amount(estimate.loss_at_stop_usd)],
      ["Estimated net reward", amount(estimate.net_reward_usd)],
      ["Net reward/risk", `${Number(estimate.net_reward_to_risk).toFixed(2)} R`],
      ["Available budget at review", amount(risk?.available_budget_usd)],
    ];
    $("proposal-values").replaceChildren(...metrics.map(([name, value]) => {
      const box = node("div");
      box.append(node("dt", name), node("dd", value));
      return box;
    }));
    list("proposal-warnings", warnings);
    $("submission-message").textContent = proposal.submission_message ||
      (proposal.reservation_active ? "Entry capital is reserved while IBKR reconciliation is pending." : "");
    $("submission-message").hidden = !$("submission-message").textContent;
    const orderRows = [...data.order_events].reverse().map((order) => {
      const leg = proposal.legs.find((item) => item.reference === order.reference ||
        (item.durable_order_id && item.durable_order_id === order.durable_order_id));
      return [
        time(order.updated_at), label(leg?.role || order.order_type), label(order.status), order.quantity,
        order.filled_quantity_known ? order.filled_quantity : "Not reported",
        amount(order.limit_price ?? order.stop_price, order.instrument.currency),
        [order.durable_order_id || order.broker_order_id, order.message].filter(Boolean).join(" · "),
      ];
    });
    table("order-history", orderRows, 7, "No broker order events recorded.");
    table("fill-history", fillRows([...data.fills].reverse()), 7, "No fills recorded.");
    const commissions = Object.entries(data.commissions_by_currency).map(([currency, value]) => amount(value, currency));
    $("fill-summary").textContent = [
      `Known net realized P&L: ${amount(data.known_net_realized_pnl_usd)}`,
      `Recorded commissions: ${commissions.join(", ") || "None"}`,
      `${data.pending_commission_count} pending commissions`,
      `${data.unconverted_result_count} results awaiting FX`,
      ...(data.history_incomplete ? ["Broker history may be incomplete"] : []),
    ].join(" · ");
    $("trade-notes").replaceChildren(...data.notes.map((note) => {
      const item = node("li");
      const stamp = node("time", time(note.created_at));
      stamp.dateTime = note.created_at;
      item.append(stamp, node("div", note.text));
      return item;
    }));
    $("back-to-list").href = journalHref(account, null, offset);
    $("journal-detail").hidden = false;
    $("journal-history").hidden = true;
    if (proposal.approval) $("confirm-approval").checked = false;
    controls();
  }

  async function refresh(force = false) {
    if (!account || (!force && (inFlight || Date.now() - requestedAt < REFRESH_MS))) return;
    requestedAt = Date.now();
    const started = ++generation;
    inFlight = true;
    try {
      const [history, trade] = await Promise.allSettled([
        api.journal(account, PAGE_SIZE, offset),
        selected ? api.journalTrade(account, selected) : null,
      ]);
      if (started !== generation) return;
      const errors = [];
      historyAvailable = history.status === "fulfilled";
      detailAvailable = Boolean(selected) && trade.status === "fulfilled";
      if (historyAvailable) renderOverview(overview = history.value);
      else errors.push(errorText(history.reason));
      if (detailAvailable) {
        checkingApproval = false;
        renderDetail(detail = trade.value);
      } else if (trade.status === "rejected") {
        errors.push(errorText(trade.reason));
      }
      banner("journal-load-error", errors.length ? `Could not refresh the journal. ${errors.join(" ")}` : "", "error");
      controls();
    } finally {
      if (started === generation) inFlight = false;
    }
  }

  $("journal-account-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const value = $("journal-account").value.trim();
    if (paperId.test(value)) location.assign(journalHref(value));
  });

  $("confirm-approval").addEventListener("change", controls);
  $("approve").addEventListener("click", async () => {
    if ($("approve").disabled) return;
    approving = true;
    checkingApproval = true;
    controls();
    try {
      const proposal = await api.approveProposal(account, selected);
      renderDetail(detail = { ...detail, proposal });
      banner("journal-message", "Approval recorded. Check the broker events and TWS for the result.");
    } catch (error) {
      banner("journal-message", error.kind === "unreachable" ?
        "No approval response received. Check the journal and TWS before doing anything else." :
        errorText(error), "error");
    } finally {
      $("confirm-approval").checked = false;
      approving = false;
      controls();
      void refresh(true);
    }
  });

  $("note-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("note").value.trim();
    if ($("save-note").disabled || !text) return;
    writing = true;
    $("note").disabled = true;
    controls();
    try {
      await api.addNote(account, selected, text);
      $("note").value = "";
      banner("journal-message", "Note saved.", "success");
    } catch (error) {
      banner("journal-message", errorText(error), "error");
    } finally {
      writing = false;
      $("note").disabled = false;
      controls();
      void refresh(true);
    }
  });

  if (account) $("journal-account").value = account;
  if (requested && !account) banner("journal-message", "Enter a valid IBKR paper account ID.", "error");
  watchAccount((next) => {
    context = next;
    const connection = next.view?.connection;
    if (!account && !requested && connection?.account_type === "paper" && paperId.test(connection.account_id)
        && !$("journal-account").value) {
      account = connection.account_id;
      $("journal-account").value = account;
    }
    controls();
    void refresh();
  });
})();
