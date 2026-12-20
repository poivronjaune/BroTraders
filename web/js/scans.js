(function () {
  "use strict";

  const api = window.BroApi;
  const $ = (id) => document.getElementById(id);
  const form = $("scan-form");
  const field = (name) => form.elements.namedItem(name);
  const limits = [
    "min_price", "max_price", "min_gap_pct", "max_spread_pct",
    "min_average_daily_volume", "min_premarket_volume",
  ];
  const integerFields = ["average_daily_sessions", "max_quote_age_seconds"];
  const labels = {
    price: "Midpoint (USD)",
    spread_pct: "Spread (%)",
    gap_pct: "Gap (%)",
    previous_close: "Previous close (USD)",
    average_daily_volume: "Average daily volume",
    premarket_volume: "Pre-market volume",
    min_price: "Minimum price (USD)",
    max_price: "Maximum price (USD)",
    min_gap_pct: "Minimum gap (%)",
    max_spread_pct: "Maximum spread (%)",
    min_average_daily_volume: "Minimum average daily volume",
    min_premarket_volume: "Minimum pre-market volume",
    average_daily_sessions: "Daily volume window (sessions)",
    max_quote_age_seconds: "Maximum quote age (seconds)",
  };
  const eastern = new Intl.DateTimeFormat(undefined, {
    timeZone: "America/New_York", dateStyle: "medium", timeStyle: "medium",
  });
  const states = {
    running: "Running", completed: "Completed", partial: "Completed with unavailable candidates",
    unavailable: "Unavailable", failed: "Failed",
    matched: "Matched", rejected: "Rejected", missing: "Missing",
    stale: "Stale", delayed: "Delayed", frozen: "Frozen", unknown: "Unknown",
  };
  const pageSize = 20;
  let profiles = [];
  let selectedProfile = null;
  let watchlistRevision = null;
  let historyOffset = 0;
  let historyRequest = 0;
  let openedRun = 0;
  let poll;
  let pendingRequest = null;

  const lines = (value) => value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const formatEntry = ({ symbol, broker_id }) => broker_id ? `${symbol},${broker_id}` : symbol;
  const marketTime = (value) => `${eastern.format(new Date(value))} ET`;
  const state = (value) => states[value] || value;

  function node(tag, text) {
    const result = document.createElement(tag);
    result.textContent = text;
    return result;
  }

  function notice(message, error = false) {
    $("scan-status").textContent = message;
    $("scan-status").classList.toggle("error", error);
  }

  function showError(error) {
    notice([error.message, ...(error.problems || [])].join(" "), true);
  }

  function readWatchlist() {
    return lines(field("symbols").value).map((line) => {
      const parts = line.split(",").map((part) => part.trim());
      if (parts.length > 2) throw new Error("Use one symbol and at most one contract ID per line.");
      return { symbol: parts[0], broker_id: parts[1] || null };
    });
  }

  function criteria() {
    const data = {
      watchlist: readWatchlist(),
      excluded_symbols: lines(field("excluded_symbols").value),
      excluded_contracts: lines(field("excluded_contracts").value),
      instrument_kind: field("instrument_kind").value || null,
    };
    for (const name of limits) data[name] = field(name).value || null;
    for (const name of integerFields) data[name] = Number(field(name).value);
    return data;
  }

  function applyProfile(profile) {
    selectedProfile = profile;
    if (!profile) return; // Keep the current criteria so they can be saved as a new profile.
    field("name").value = profile.name;
    const data = profile.criteria;
    field("symbols").value = data.watchlist.map(formatEntry).join("\n");
    field("excluded_symbols").value = data.excluded_symbols.join("\n");
    field("excluded_contracts").value = data.excluded_contracts.join("\n");
    for (const name of ["instrument_kind", ...limits, ...integerFields]) {
      field(name).value = data[name] ?? "";
    }
  }

  function renderProfiles(id) {
    const picker = $("scan-profile");
    picker.replaceChildren(new Option("New profile", ""), ...profiles.map(
      (profile) => new Option(profile.name, profile.profile_id),
    ));
    picker.value = id || "";
  }

  async function loadWatchlist() {
    const watchlist = await api.scanWatchlist();
    watchlistRevision = watchlist.revision;
    field("symbols").value = watchlist.entries.map(formatEntry).join("\n");
  }

  async function loadHistory(offset = historyOffset) {
    const request = ++historyRequest;
    const runs = await api.scanHistory(pageSize + 1, offset);
    if (request !== historyRequest) return;
    historyOffset = offset;
    $("newer-runs").disabled = offset === 0;
    $("older-runs").disabled = runs.length <= pageSize;
    const items = runs.slice(0, pageSize).map((run) => {
      const item = document.createElement("li");
      const link = node("a", `${run.label || "One-time scan"} — ${marketTime(run.started_at)} — ${state(run.status)}`);
      link.href = `?${new URLSearchParams({ run: run.run_id })}`;
      link.addEventListener("click", (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        selectRun(run.run_id);
      });
      item.append(link);
      return item;
    });
    $("scan-runs").replaceChildren(...(items.length ? items : [node("li", "No saved runs on this page.")]));
  }

  function renderRun(run) {
    $("scan-detail").hidden = false;
    $("scan-result-title").textContent = run.label || "One-time scan";
    const result = run.result;
    const completed = run.completed_at ? ` · Finished ${marketTime(run.completed_at)}` : "";
    const count = result ? ` · ${result.candidates.length} candidates` : "";
    const running = run.status === "running" ? " · Historical data requests can take several minutes." : "";
    const runStatus = run.status === "unavailable" ? "Data unavailable for all candidates" : state(run.status);
    $("scan-result-status").textContent =
      `${runStatus} · Started ${marketTime(run.started_at)}${completed}${count}${running}` +
      (run.error ? ` · ${run.error}` : "");
    const data = run.criteria;
    const settings = [
      ["Watchlist", data.watchlist.map(formatEntry).join(", ")],
      ["Instrument type", data.instrument_kind || "Stocks and ETFs"],
      ["Excluded symbols", data.excluded_symbols.join(", ") || "None"],
      ["Excluded contracts", data.excluded_contracts.join(", ") || "None"],
      ...[...limits, ...integerFields].map((name) => [labels[name], data[name] ?? "Off"]),
    ];
    $("scan-criteria").replaceChildren(...settings.flatMap(([name, value]) => [
      node("dt", name), node("dd", value),
    ]));
    $("scan-results").hidden = !result;
    $("scan-candidates").replaceChildren(...(result?.candidates || []).map((candidate) => {
      const row = document.createElement("tr");
      const listing = candidate.instrument;
      const identity = listing
        ? `${listing.symbol} · ${listing.exchange || "Unverified venue"} · ${listing.kind} · ${listing.broker_id}`
        : formatEntry(candidate.requested);
      const signature = node("th", identity);
      signature.scope = "row";
      const measurements = document.createElement("td");
      for (const [name, item] of Object.entries(candidate.measurements)) {
        const value = item.value ?? state(item.status);
        const detail = [item.reason, item.source, item.as_of && marketTime(item.as_of)].filter(Boolean);
        measurements.append(node("div", `${labels[name] || name}: ${value}${detail.length ? ` · ${detail.join(" · ")}` : ""}`));
      }
      row.append(signature, node("td", state(candidate.outcome)), node("td", candidate.reasons.join("; ") || "Passed enabled filters"), measurements);
      return row;
    }));
  }

  async function followRun(id, selection) {
    try {
      const run = await api.scanRun(id);
      if (openedRun !== selection) return;
      renderRun(run);
      if (run.status === "running") {
        poll = setTimeout(() => followRun(id, selection), 2000);
      } else {
        await loadHistory();
      }
    } catch (error) {
      if (openedRun !== selection) return;
      showError(error);
      if (error.kind === "unreachable") poll = setTimeout(() => followRun(id, selection), 4000);
    }
  }

  function selectRun(id) {
    clearTimeout(poll);
    window.history.replaceState(null, "", `?${new URLSearchParams({ run: id })}`);
    return followRun(id, ++openedRun);
  }

  function onClick(id, action) {
    const button = $(id);
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await action();
      } catch (error) {
        showError(error);
      } finally {
        button.disabled = false;
      }
    });
  }

  $("scan-profile").addEventListener("change", () => {
    applyProfile(profiles.find((profile) => profile.profile_id === $("scan-profile").value) || null);
  });
  onClick("refresh-profiles", async () => {
    const id = selectedProfile?.profile_id;
    profiles = await api.scanProfiles();
    renderProfiles(id);
    if (id) applyProfile(profiles.find((profile) => profile.profile_id === id) || null);
    notice("Profiles reloaded.");
  });
  onClick("load-watchlist", async () => {
    await loadWatchlist();
    notice("Saved watchlist loaded into Symbols.");
  });
  onClick("save-watchlist", async () => {
    if (watchlistRevision === null) throw new Error("Load the saved watchlist before replacing it.");
    const saved = await api.saveScanWatchlist({ entries: readWatchlist(), revision: watchlistRevision });
    watchlistRevision = saved.revision;
    notice("Watchlist saved.");
  });
  onClick("save-profile", async () => {
    if (!form.reportValidity()) return;
    const data = { name: field("name").value, criteria: criteria() };
    if (selectedProfile) data.revision = selectedProfile.revision;
    const saved = await api.saveScanProfile(data, selectedProfile?.profile_id);
    selectedProfile = saved;
    field("name").value = saved.name;
    profiles = await api.scanProfiles();
    renderProfiles(saved.profile_id);
    notice(`Saved profile: ${saved.name}.`);
  });
  onClick("refresh-runs", () => loadHistory(0));
  $("newer-runs").addEventListener("click", () => loadHistory(Math.max(0, historyOffset - pageSize)).catch(showError));
  $("older-runs").addEventListener("click", () => loadHistory(historyOffset + pageSize).catch(showError));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = $("run-scan");
    if (button.disabled) return;
    button.disabled = true;
    try {
      const input = { label: field("name").value.trim() || null, criteria: criteria() };
      const key = JSON.stringify(input);
      if (pendingRequest?.key !== key) pendingRequest = { key, id: crypto.randomUUID() };
      notice("Starting scan…");
      const run = await api.startScan({ run_id: pendingRequest.id, ...input });
      pendingRequest = null;
      notice("Scan accepted. You can reopen it from history.");
      await loadHistory(0);
      await selectRun(run.run_id);
    } catch (error) {
      showError(error);
    } finally {
      button.disabled = false;
    }
  });

  async function initialize() {
    try {
      profiles = await api.scanProfiles();
      renderProfiles();
      await loadWatchlist();
      await loadHistory();
      notice("Choose a profile or enter symbols to run a scan.");
    } catch (error) {
      showError(error);
    }
    const id = new URLSearchParams(location.search).get("run");
    if (id) await selectRun(id);
  }

  initialize();
})();
