(function () {
  "use strict";

  const form = document.querySelector("#quality-filters");
  const fields = form.elements;
  const button = form.querySelector("button");
  const status = document.querySelector("#quality-status");
  const totals = document.querySelector("#quality-totals");
  const days = document.querySelector("#quality-days");
  const tickers = document.querySelector("#quality-tickers");
  const eastern = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const number = new Intl.NumberFormat();
  let groups = [];
  let request = 0;

  function options() {
    const matching = groups.filter((group) => !fields.exchange.value || group.exchange === fields.exchange.value);
    const symbols = [...new Set(matching.flatMap((group) => group.tickers))].sort();
    tickers.replaceChildren(...symbols.map((symbol) => new Option(symbol, symbol)));
  }

  function cell(text) {
    const item = document.createElement("td");
    item.textContent = text;
    return item;
  }

  function values(row) {
    return [
      number.format(row.observed),
      row.expected === null ? "Unknown" : `${number.format(row.regular)} / ${number.format(row.expected)}`,
      ...[row.missing, row.missing_sessions, row.outside_session].map((value) =>
        value === null ? "—" : number.format(value)),
    ];
  }

  function dailyRow(row, ticker) {
    const line = document.createElement("tr");
    const session = {regular: "Regular session", closed: "Closed", unknown: "Unknown"}[row.session];
    line.append(...[row.day, row.exchange, session, ...values(row)].map(cell));
    const detail = cell(row.gaps ? "None" : "—");
    if (row.gaps?.length) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = `${row.gaps.length} gap(s)`;
      const list = document.createElement("ul");
      for (const gap of row.gaps) {
        const item = document.createElement("li");
        item.textContent = `${eastern.format(new Date(gap.start))}–${eastern.format(new Date(gap.end))} (${gap.minutes} min)`;
        list.append(item);
      }
      details.append(summary, list);
      detail.replaceChildren(details);
    }
    line.append(detail);
    const replay = cell("—");
    if (ticker && row.regular > 0) {
      const link = document.createElement("a");
      link.href = "replay.html?" + new URLSearchParams({ exchange: row.exchange, ticker, day: row.day });
      link.textContent = "Replay day";
      replay.replaceChildren(link);
    }
    line.append(replay);
    return line;
  }

  async function refresh() {
    const id = ++request;
    status.textContent = "Calculating coverage…";
    totals.replaceChildren();
    days.replaceChildren();
    try {
      const report = await BroApi.historicalQuality(Object.fromEntries(new FormData(form)));
      if (id !== request) return;
      totals.replaceChildren(...report.totals.map((row) => {
        const line = document.createElement("tr");
        line.append(...[row.exchange, number.format(row.series), ...values(row)].map(cell));
        return line;
      }));
      days.replaceChildren(...report.days.map((row) => dailyRow(row, report.ticker)));
      status.textContent = report.days.length
        ? `${report.start} through ${report.end}${report.ticker ? ` · ${report.ticker}` : ""}`
        : "No imported series match these filters.";
    } catch (error) {
      if (id === request) status.textContent = error.message;
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    refresh();
  });
  fields.exchange.addEventListener("change", options);

  async function init() {
    BroApi.status().then((status) => {
      document.querySelector("#quality-account").hidden = status.account_mode === "simulated";
    }).catch(() => {});
    try {
      const catalog = await BroApi.historicalCatalog();
      groups = catalog.groups;
      if (!catalog.last_day) {
        status.textContent = "No historical bars have been imported.";
        return;
      }
      fields.exchange.append(...groups.map((group) => new Option(group.exchange, group.exchange)));
      options();
      fields.start.value = catalog.last_day;
      fields.end.value = catalog.last_day;
      button.disabled = false;
      await refresh();
    } catch (error) {
      status.textContent = error.message;
    }
  }
  init();
})();
