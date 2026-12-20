// The only file that talks to the backend. Pages use BroApi and nothing else, so
// the web client depends on the public API alone (PRD 4).
(function () {
  "use strict";

  const config = window.BROTRADERS_CONFIG || {};
  const port = config.backendPort || 8000;
  // Same host name as this page (127.0.0.1 or localhost): both are accepted by the
  // backend, and the browser sends the matching Origin by itself.
  const base = `${location.protocol}//${location.hostname}:${port}`;

  // kind: "unreachable" (no answer) or "refused" (the backend answered with an error).
  class ApiError extends Error {
    constructor(kind, status, message, problems) {
      super(message);
      this.kind = kind;
      this.status = status;
      this.problems = problems || [];
    }
  }

  async function request(method, path, body) {
    const options = { method, cache: "no-store" };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }

    let response;
    try {
      response = await fetch(base + path, options);
    } catch (error) {
      throw new ApiError("unreachable", 0, `Cannot reach the backend at ${base}.`);
    }

    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      // Not JSON: reported below with the status only.
    }
    if (!response.ok) {
      throw new ApiError(
        "refused",
        response.status,
        (data && data.error) || `The backend answered ${response.status}.`,
        data && data.problems
      );
    }
    return data;
  }

  const journalPath = "/api/journal";
  const proposalsPath = "/api/trades/proposals";
  const replayPath = "/api/replay";
  const scanWatchlistPath = "/api/scans/watchlist";
  const scanProfilesPath = "/api/scans/profiles";
  const scanRunsPath = "/api/scans/runs";
  const accountJournal = (account) => `${journalPath}/${encodeURIComponent(account)}`;
  const proposalJournal = (account, proposal) =>
    `${accountJournal(account)}/${encodeURIComponent(proposal)}`;

  function stream(path) {
    const url = new URL(path, base);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return new WebSocket(url);
  }

  window.BroApi = {
    base,
    ApiError,
    status: () => request("GET", "/api/status"),
    historicalCatalog: () => request("GET", "/api/historical/catalog"),
    historicalQuality: (filters) =>
      request("GET", "/api/historical/quality" + "?" + new URLSearchParams(filters)),
    openReplay: (selection) => request("POST", replayPath, selection),
    replayControl: (session, action) =>
      request("POST", `${replayPath}/${encodeURIComponent(session)}/control`, action),
    replayStream: () => stream("/api/replay/stream"),
    scanWatchlist: () => request("GET", scanWatchlistPath),
    saveScanWatchlist: (watchlist) => request("PUT", scanWatchlistPath, watchlist),
    scanProfiles: () => request("GET", scanProfilesPath),
    saveScanProfile: (profile, id) => id
      ? request("PUT", `${scanProfilesPath}/${encodeURIComponent(id)}`, profile)
      : request("POST", scanProfilesPath, profile),
    scanHistory: (limit, offset) =>
      request("GET", `${scanRunsPath}?${new URLSearchParams({ limit, offset })}`),
    scanRun: (id) => request("GET", `${scanRunsPath}/${encodeURIComponent(id)}`),
    startScan: (scan) => request("POST", scanRunsPath, scan),
    settings: () => request("GET", "/api/settings"),
    // Only the settings to change, as nested sections: {"risk": {"risk_per_trade_pct": 0.5}}
    update: (changes) => request("PATCH", "/api/settings", changes),
    account: () => request("GET", "/api/account"),
    connect: () => request("POST", "/api/broker/connect"),
    disconnect: () => request("POST", "/api/broker/disconnect"),
    resetBudget: (note) => request("POST", "/api/budget/reset", { note }),
    adjustBudget: (amount_usd, note) => request("POST", "/api/budget/adjustment", { amount_usd, note }),
    instruments: (symbol) =>
      request("GET", "/api/instruments" + "?" + new URLSearchParams({ symbol })),
    usSession: () => request("GET", "/api/sessions/us"),
    preview: (trade) => request("POST", "/api/trades/preview", trade),
    saveProposal: (trade) => request("POST", proposalsPath, trade),
    approveProposal: (account, proposal) =>
      request("POST", `${proposalsPath}/${encodeURIComponent(account)}/${encodeURIComponent(proposal)}/approve`),
    journal: (account, limit, offset) =>
      request("GET", `${accountJournal(account)}?${new URLSearchParams({ limit, offset })}`),
    journalTrade: (account, proposal) => request("GET", proposalJournal(account, proposal)),
    addNote: (account, proposal, text) => request("POST", `${proposalJournal(account, proposal)}/notes`, { text }),
    accountStream: () => stream("/api/stream"),
  };
})();
