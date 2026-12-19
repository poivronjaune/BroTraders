(function () {
  "use strict";

  const api = window.BroApi;
  const { $, accountBlock, amount, banner, errorText, journalHref, list, node, watchAccount } = window.PaperPage;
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
    const { request, estimate, risk, terms } = review;
    $("review-contract").textContent = contract ?
      `${contract.symbol} · ${contract.exchange} · ${contract.broker_id} · ${review.account_id || "Paper"}` :
      `${request.symbol} · ${request.broker_id}`;
    const metrics = [
      ["Buy limit (DAY)", amount(request.entry_price)],
      ["Sell stop (GTC)", amount(request.stop_price)],
      ["Sell target (GTC)", amount(request.target_price)],
      ["Reviewed shares", terms?.quantity ?? estimate?.quantity ?? request.quantity],
      ["Maximum shares", review.maximum_quantity],
      ["Entry value", amount(estimate?.entry_value_usd)],
      ["Estimated entry commission", amount(estimate?.entry_commission_usd)],
      ["Estimated stop commission", amount(estimate?.stop_commission_usd)],
      ["Estimated target commission", amount(estimate?.target_commission_usd)],
      ["Estimated loss at stop", amount(estimate?.loss_at_stop_usd)],
      ["Estimated net reward", amount(estimate?.net_reward_usd)],
      ["Net reward/risk", estimate ? `${Number(estimate.net_reward_to_risk).toFixed(2)} R` : null],
      ["Available virtual budget", amount(risk?.available_budget_usd)],
    ];
    $("review-values").replaceChildren(...metrics.map(([name, value]) => {
      const box = node("div");
      box.append(node("dt", name), node("dd", value ?? "—"));
      return box;
    }));
    list("review-blocks", review.block_reasons);
    list("review-warnings", review.warnings);
    $("review-detail").textContent = estimate ?
      `${estimate.commission_plan} plan. Stop and target costs are alternatives. Excludes ${estimate.excludes.join(", ")}.` :
      "No eligible order terms were produced.";
    $("trade-review").hidden = false;
    $("review-title").focus();
  }

  $("symbol").addEventListener("input", clearListings);
  $("listing").addEventListener("change", clearReview);
  for (const id of ["entry", "stop", "target", "shares"]) $(id).addEventListener("input", clearReview);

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
      target_price: $("target").value.trim(),
    };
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
