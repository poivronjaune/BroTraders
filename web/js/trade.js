(function () {
  "use strict";

  const api = window.BroApi;
  const { $, accountBlock, banner, errorText, journalHref, list, node, renderReviewMetrics, watchAccount } = window.PaperPage;
  let context;
  let matches = [];
  let reviewed = null;
  let saved = null;
  let revision = 0;
  let busy = false;

  function controls() {
    const blocked = !context || Boolean(accountBlock(context));
    $("lookup").disabled = busy || blocked;
    $("listing").disabled = busy || blocked || !matches.some((match) => !match.block_reason);
    $("preview").disabled = busy || blocked || !$("listing").value;
    $("save-proposal").disabled = busy || blocked || Boolean(saved) || !reviewed?.terms ||
      reviewed.account_id !== context?.view?.connection?.account_id;
  }

  function clearReview() {
    revision += 1;
    reviewed = saved = null;
    $("trade-review").hidden = true;
    $("open-proposal").hidden = true;
    controls();
  }

  function clearListings() {
    matches = [];
    const placeholder = node("option", "Select a listing");
    placeholder.value = "";
    $("listing").replaceChildren(placeholder);
    list("listing-blocks", []);
    clearReview();
  }

  async function perform(action) {
    busy = true;
    controls();
    banner("trade-message", "");
    try {
      await action();
    } catch (error) {
      banner("trade-message", errorText(error), "error");
    } finally {
      busy = false;
      controls();
    }
  }

  function renderReview(review) {
    const contract = review.instrument;
    const { request, estimate } = review;
    $("review-contract").textContent = contract ?
      `${contract.symbol} · ${contract.exchange} · ${contract.broker_id} · ${review.account_id || "Paper"}` :
      `${request.symbol} · ${request.broker_id}`;
    renderReviewMetrics("review-values", review);
    list("review-blocks", review.block_reasons);
    list("review-warnings", review.warnings);
    const exitDetail = request.exit_type === "trailing" ? "No fixed target or target-based reward estimate." :
      "Stop and target costs are alternatives.";
    $("review-detail").textContent = estimate ?
      `${estimate.commission_plan} plan. ${exitDetail} Excludes ${estimate.excludes.join(", ")}.` :
      "No eligible order terms were produced.";
    $("trade-review").hidden = false;
    $("review-title").focus();
  }

  $("symbol").addEventListener("input", clearListings);
  $("listing").addEventListener("change", clearReview);
  for (const id of ["entry", "stop", "target", "shares", "trail-value"]) $(id).addEventListener("input", clearReview);

  function updateExitFields() {
    const trailing = $("exit-type").value === "trailing";
    $("stop-label").textContent = trailing ? "Initial stop trigger (USD)" : "Stop trigger (USD)";
    $("target-label").hidden = $("target").hidden = $("target").disabled = trailing;
    $("target").required = !trailing;
    for (const id of ["trail-unit-label", "trail-unit", "trail-value-label", "trail-value", "trail-help"]) {
      $(id).hidden = !trailing;
    }
    $("trail-unit").disabled = $("trail-value").disabled = !trailing;
    $("trail-value").required = trailing;
    $("trail-value-label").textContent = $("trail-unit").value === "percent" ? "Trail percentage (%)" : "Trail amount (USD)";
    clearReview();
  }

  $("exit-type").addEventListener("change", updateExitFields);
  $("trail-unit").addEventListener("change", updateExitFields);
  updateExitFields();

  $("lookup-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const symbol = $("symbol").value.trim().toUpperCase();
    if (!symbol || $("lookup").disabled) return;
    clearListings();
    const before = revision;
    return perform(async () => {
      const result = await api.instruments(symbol);
      if (revision !== before) return;
      matches = result;
      for (const { instrument, block_reason: reason } of matches) {
        const listing = node("option", `${instrument.symbol} · ${instrument.exchange || "Unknown exchange"} · ` +
          `${instrument.currency} · ${instrument.kind.toUpperCase()} · ${instrument.broker_id}`);
        listing.value = instrument.broker_id;
        listing.disabled = Boolean(reason);
        $("listing").append(listing);
      }
      list("listing-blocks", matches.filter((match) => match.block_reason).map(({ instrument, block_reason: reason }) =>
        `${instrument.exchange || "Unknown listing"} (${instrument.broker_id}): ${reason}`));
      if (!matches.length) banner("trade-message", "No exact stock or ETF listing was found.");
    });
  });

  $("trade-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if ($("preview").disabled) return;
    const match = matches.find((item) => item.instrument.broker_id === $("listing").value);
    if (!match || match.block_reason) return;
    const request = {
      symbol: match.instrument.symbol,
      broker_id: match.instrument.broker_id,
      entry_price: $("entry").value.trim(),
      stop_price: $("stop").value.trim(),
    };
    if ($("exit-type").value === "trailing") {
      request.exit_type = "trailing";
      const field = $("trail-unit").value === "percent" ? "trail_percent" : "trail_amount";
      request[field] = $("trail-value").value.trim();
    } else {
      request.target_price = $("target").value.trim();
    }
    if ($("shares").value) request.quantity = Number($("shares").value);
    clearReview();
    const before = revision;
    return perform(async () => {
      const review = await api.preview(request);
      if (revision !== before) return;
      reviewed = review;
      renderReview(review);
    });
  });

  $("save-proposal").addEventListener("click", () => {
    if ($("save-proposal").disabled || !reviewed?.terms) return;
    const { request, terms } = reviewed;
    const before = revision;
    return perform(async () => {
      // Pin the displayed size. The backend can block it, never silently resize it.
      const proposal = await api.saveProposal({ ...request, quantity: terms.quantity });
      const link = $("open-proposal");
      link.href = journalHref(proposal.account_id, proposal.proposal_id);
      link.hidden = false;
      $("trade-review").hidden = false;  // Keep the saved link if the form changed in flight.
      if (revision === before) {
        saved = proposal;
        renderReview(proposal.review);
      } else {
        $("review-contract").textContent = "";
        $("review-values").replaceChildren();
        list("review-blocks", []);
        list("review-warnings", []);
        $("review-detail").textContent = "";
      }
      banner("trade-message", "Proposal saved. Open it in the Journal for the final review and approval.", "success");
      link.focus();
    });
  });

  watchAccount((next) => {
    const previous = context?.view?.connection?.account_id;
    const current = next.view?.connection?.account_id;
    if (previous && current && previous !== current) clearListings();
    context = next;
    controls();
  });
})();
