const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const web = process.argv[2];
const load = (name) => fs.readFileSync(path.join(web, name), "utf8");
const tick = () => new Promise((resolve) => setImmediate(resolve));
const id = "a".repeat(32);
const paper = "DU123";
const instrument = { symbol: "SHOP", exchange: "NASDAQ", kind: "stock", currency: "USD", broker_id: "101" };

class Element {
  constructor(tag) {
    this.tag = tag;
    this.value = this.textContent = "";
    this.children = [];
    this.handlers = {};
    this.checked = this.hidden = this.disabled = false;
  }
  addEventListener(event, handler) { this.handlers[event] = handler; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) {
    this.children = children;
    if (this.tag === "select") this.value = children[0]?.value || "";
  }
  focus() {}
}

function browser(page, search, api) {
  const elements = new Map([...load(`${page}.html`).matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)]
    .map(([, tag, key]) => [key, new Element(tag)]));
  const locate = (key) => {
    assert.ok(elements.has(key), key);
    return elements.get(key);
  };
  const world = vm.createContext({
    window: { BroApi: api }, Node: Element,
    document: { getElementById: locate, createElement: (tag) => new Element(tag) },
    location: { protocol: "http:", search }, URLSearchParams,
    setTimeout: () => 0, setInterval: () => 0, clearTimeout() {},
  });
  for (const script of ["paper", page]) vm.runInContext(load(`js/${script}.js`), world);
  return { element: locate, send: (key, event) => locate(key).handlers[event]({ preventDefault() {} }) };
}

function mock() {
  const snapshot = {
    connection: { state: "connected", account_type: "paper", account_id: paper },
    account: { account_id: paper }, broker_updated_at: new Date().toISOString(),
    risk: { positions: [] }, warnings: [],
  };
  let proposal;
  const notes = [];
  const approved = [];
  const sockets = [];
  const api = {
    accountStream: () => { const socket = {}; sockets.push(socket); return socket; },
    account: async () => snapshot,
    settings: async () => ({ settings: { account: { paper_order_verification: true } } }),
    status: async () => ({ version: "test", warnings: [] }),
    usSession: async () => ({ trading_date: "2026-12-18", block_reason: null }),
    instruments: async () => [
      { instrument, block_reason: null },
      { instrument: { ...instrument, broker_id: "102", exchange: "TSE" }, block_reason: "Unsupported listing" },
    ],
    preview: async (request) => {
      const blocked = request.entry_price === "50.001";
      return {
        account_id: paper, instrument, request, maximum_quantity: 10,
        block_reasons: blocked ? ["Invalid price increment"] : [], warnings: [],
        terms: blocked ? null : {
          ...request, quantity: 10, stop_type: request.exit_type === "trailing" ? "trailing_stop" : "stop",
        },
        estimate: blocked ? null : { commission_plan: "fixed", excludes: [], net_reward_to_risk: "1.5" },
      };
    },
    saveProposal: async (request) => {
      assert.equal(request.quantity, 10);
      assert.equal(request.entry_price, "50.00");
      proposal = { account_id: paper, proposal_id: id, created_at: snapshot.broker_updated_at,
        state: "proposed", review: await api.preview(request), legs: [] };
      return proposal;
    },
    journal: async () => ({
      proposals: [{ ...proposal, instrument }], external_orders: [], external_fills: [], alerts: [],
    }),
    journalTrade: async () => ({
      proposal, notes: [...notes], order_events: [], fills: [], commissions_by_currency: {},
    }),
    approveProposal: async (account, proposalId) => {
      approved.push([account, proposalId]);
      proposal = { ...proposal, state: "claimed", approval: { review: proposal.review } };
      return proposal;
    },
    addNote: async (account, proposalId, text) => {
      assert.deepEqual([account, proposalId], [paper, id]);
      notes.push({ text, created_at: snapshot.broker_updated_at });
    },
  };
  return { api, approved, sockets, snapshot };
}

async function testFlow() {
  const { api, approved, sockets, snapshot } = mock();
  const trade = browser("trade", "", api);
  await tick();
  trade.element("symbol").value = "SHOP";
  await trade.send("lookup-form", "submit");
  assert.ok(trade.element("listing").children[2].disabled);
  trade.element("listing").value = "101";
  trade.send("listing", "change");
  trade.element("entry").value = "50.001";
  trade.element("stop").value = "49";
  trade.element("target").value = "52";
  await trade.send("trade-form", "submit");
  assert.equal(trade.element("review-blocks").children[0].textContent, "Invalid price increment");
  assert.ok(trade.element("save-proposal").disabled);
  trade.element("entry").value = "50.00";
  trade.send("entry", "input");
  await trade.send("trade-form", "submit");
  assert.ok(!trade.element("save-proposal").disabled);
  await trade.send("save-proposal", "click");
  assert.equal(trade.element("open-proposal").href, `journal.html?account=${paper}&proposal=${id}`);
  assert.equal(approved.length, 0);

  const journal = browser("journal", `?account=${paper}&proposal=${id}`, api);
  await tick();
  assert.ok(journal.element("approve").disabled);
  journal.element("confirm-approval").checked = true;
  journal.send("confirm-approval", "change");
  assert.ok(!journal.element("approve").disabled);
  const socket = sockets.at(-1);
  socket.onmessage({ data: JSON.stringify({ type: "snapshot", data: { ...snapshot, stale: true } }) });
  assert.ok(journal.element("approve").disabled);
  socket.onmessage({ data: JSON.stringify({ type: "snapshot", data: snapshot }) });
  const accept = api.approveProposal;
  api.approveProposal = async () => { throw new Error("Risk changed; review a fresh proposal"); };
  await journal.send("approve", "click");
  await tick();
  assert.equal(journal.element("journal-message").textContent, "Risk changed; review a fresh proposal");
  assert.ok(journal.element("approve").disabled);
  assert.equal(approved.length, 0);  // Refresh after refusal never re-posts approval.
  api.approveProposal = accept;
  journal.element("confirm-approval").checked = true;
  journal.send("confirm-approval", "change");
  await journal.send("approve", "click");
  await tick();
  assert.deepEqual(approved, [[paper, id]]);
  assert.ok(journal.element("approval-panel").hidden);
  journal.element("note").value = "Text <b>only</b>";
  await journal.send("note-form", "submit");
  await tick();
  assert.equal(journal.element("trade-notes").children[0].children[1].textContent, "Text <b>only</b>");
  const second = browser("journal", `?account=${paper}&proposal=${id}`, api);
  await tick();
  assert.ok(second.element("approval-panel").hidden);
  assert.equal(second.element("trade-notes").children[0].children[1].textContent, "Text <b>only</b>");
}

async function testRequests() {
  const calls = [];
  const world = vm.createContext({
    window: {},
    location: { protocol: "http:", hostname: "localhost" },
    URLSearchParams,
    fetch: async (url, options) => {
      calls.push([new URL(url).pathname + new URL(url).search, options.method, options.body]);
      return { ok: true, json: async () => ({}) };
    },
  });
  vm.runInContext(load("js/api.js"), world);
  const api = world.window.BroApi;
  await api.instruments("BRK B");
  await api.approveProposal(paper, id);
  await api.addNote(paper, id, "<b>");
  assert.deepEqual(calls, [
    ["/api/instruments?symbol=BRK+B", "GET", undefined],
    [`/api/trades/proposals/${paper}/${id}/approve`, "POST", undefined],
    [`/api/journal/${paper}/${id}/notes`, "POST", '{"text":"<b>"}'],
  ]);
}

async function testTrailingForm() {
  const { api } = mock();
  const preview = api.preview;
  const requests = [];
  api.preview = async (request) => { requests.push(request); return preview(request); };
  const trade = browser("trade", "", api);
  await tick();
  trade.element("symbol").value = "SHOP";
  await trade.send("lookup-form", "submit");
  trade.element("listing").value = "101";
  trade.send("listing", "change");
  trade.element("entry").value = "50.00";
  trade.element("stop").value = "49";
  trade.element("target").value = "52";
  trade.element("exit-type").value = "trailing";
  trade.send("exit-type", "change");
  assert.ok(trade.element("target").disabled);
  trade.element("trail-value").value = "1.00";
  await trade.send("trade-form", "submit");
  trade.element("trail-unit").value = "percent";
  trade.send("trail-unit", "change");
  assert.ok(trade.element("trade-review").hidden);
  trade.element("trail-value").value = "2";
  await trade.send("trade-form", "submit");
  assert.equal(requests[0].trail_amount, "1.00");
  assert.equal(requests[1].trail_percent, "2");
  assert.ok(requests.every((request) => !("target_price" in request)));
  assert.ok(!("trail_amount" in requests[1]) && !("trail_percent" in requests[0]));
  const values = trade.element("review-values").children;
  assert.ok(values.some((row) => row.children[0].textContent === "Trail distance" && row.children[1].textContent === "2%"));
  assert.ok(!values.some((row) => row.children[0].textContent === "Net reward/risk"));
}

(async () => {
  await testRequests();
  await testFlow();
  await testTrailingForm();
})().catch((error) => { console.error(error); process.exitCode = 1; });
