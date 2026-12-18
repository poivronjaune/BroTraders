// The setup page (M0-T6): shows the settings and saves changes through BroApi.
// The backend decides what is valid. This page only checks that a number field
// holds a number, and never builds HTML from values (textContent only).
(function () {
  "use strict";

  const api = window.BroApi;
  const POLL_MS = 10000;

  const state = {
    catalogue: null, // sections and fields from js/fields.json
    fields: new Map(), // path -> field description
    original: new Map(), // path -> value as the backend has it
    readOnly: new Set(), // paths only the settings file can change
    controls: new Map(), // path -> { kind, read(), write(value), root }
    warnings: new Map(), // path -> warning message from the backend
    saving: false,
  };

  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------------- helpers

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function getPath(object, dotted) {
    return dotted.split(".").reduce((value, name) => value[name], object);
  }

  function nest(dotted, value, into) {
    const names = dotted.split(".");
    let level = into;
    names.slice(0, -1).forEach((name) => {
      level[name] = level[name] || {};
      level = level[name];
    });
    level[names[names.length - 1]] = value;
  }

  function show(value) {
    if (value === null || value === undefined) return "(none)";
    if (typeof value === "boolean") return value ? "on" : "off";
    if (Array.isArray(value)) return value.join(", ");
    return String(value);
  }

  function label(path) {
    const field = state.fields.get(path);
    return field ? field.label : path;
  }

  function isEditable(field) {
    return field.editable !== false && !state.readOnly.has(field.path);
  }

  // ----------------------------------------------------------- messages

  // tag "connection": a message that goes away by itself when the backend answers again.
  function banner(kind, title, lines, tag) {
    const box = $("banner");
    box.replaceChildren();
    box.dataset.tag = tag || "";
    box.className = `banner ${kind}`;
    box.hidden = false;
    box.appendChild(el("strong", null, title));
    if (lines && lines.length) {
      const list = el("ul");
      lines.forEach((line) => list.appendChild(el("li", null, line)));
      box.appendChild(list);
    }
  }

  function clearBanner() {
    const box = $("banner");
    box.hidden = true;
    box.replaceChildren();
  }

  // ------------------------------------------------------- number fields

  const INTEGER = /^-?\d+$/;
  const DECIMAL = /^-?(\d+\.?\d*|\.\d+)$/;

  // Returns {value} or {error}. Rules about the value itself are the backend's.
  function parseNumber(text, kind) {
    const trimmed = text.trim();
    if (trimmed === "") return { error: "Enter a number." };
    if (trimmed.includes(",")) {
      return { error: "Use a dot for decimals and no thousands separator, for example 2500.50." };
    }
    if (kind === "integer" ? !INTEGER.test(trimmed) : !DECIMAL.test(trimmed)) {
      return { error: kind === "integer" ? "Enter a whole number." : "Enter a number." };
    }
    return { value: Number(trimmed) };
  }

  // ------------------------------------------------------------ the form

  function buildControl(field, id) {
    const editable = isEditable(field);

    if (!editable) {
      // Shown, not editable. The value is filled in by write().
      const box = el("div", "readonly");
      box.id = id;
      return {
        node: box,
        read: () => state.original.get(field.path),
        write(value) {
          box.replaceChildren();
          if (field.kind === "list") {
            const list = el("ul", "origins");
            value.forEach((item) => list.appendChild(el("li", null, item)));
            box.appendChild(list);
          } else if (field.kind === "bool") {
            box.appendChild(el("span", value ? "state on" : "state off", value ? "ON" : "OFF"));
          } else if (field.kind === "choice") {
            const match = (field.choices || []).find((choice) => choice.value === value);
            box.appendChild(el("span", "state", match ? match.label : show(value)));
          } else {
            box.appendChild(el("span", "state", show(value)));
          }
        },
        editable: false,
      };
    }

    if (field.kind === "choice") {
      const select = el("select");
      select.id = id;
      field.choices.forEach((choice) => {
        const option = el("option", null, choice.label);
        option.value = choice.value;
        select.appendChild(option);
      });
      return {
        node: select,
        read: () => ({ value: select.value }),
        write: (value) => { select.value = value; },
        editable: true,
      };
    }

    if (field.kind === "bool") {
      const box = el("input");
      box.type = "checkbox";
      box.id = id;
      return {
        node: box,
        read: () => ({ value: box.checked }),
        write: (value) => { box.checked = value; },
        editable: true,
      };
    }

    const input = el("input");
    input.type = "text";
    input.id = id;
    input.autocomplete = "off";
    input.spellcheck = false;
    const numeric = field.kind === "number" || field.kind === "integer";
    if (numeric) {
      input.inputMode = field.kind === "integer" ? "numeric" : "decimal";
      input.classList.add("number");
    }
    let written = null; // the text this page put in the box
    return {
      node: input,
      read() {
        if (!numeric) return { value: input.value };
        // Text the user did not touch is the backend's own value, even if it is
        // written in a form the user could not type (such as 1e-7).
        if (input.value === written) return { value: state.original.get(field.path) };
        return parseNumber(input.value, field.kind);
      },
      write(value) {
        written = String(value);
        input.value = written;
      },
      editable: true,
    };
  }

  function buildField(field) {
    const id = `f-${field.path.replace(/\./g, "-")}`;
    const wrap = el("div", "field");
    wrap.dataset.path = field.path;

    const control = buildControl(field, id);
    const isBool = field.kind === "bool" && control.editable;

    const labelNode = el("label", null, field.label);
    labelNode.htmlFor = id;
    if (!control.editable) {
      // A div is not labelable: tie the label to the box for screen readers.
      control.node.setAttribute("role", "group");
      control.node.setAttribute("aria-labelledby", `${id}-label`);
      labelNode.id = `${id}-label`;
      labelNode.removeAttribute("for");
    }

    const row = el("div", "control");
    if (isBool) {
      row.appendChild(control.node);
      row.appendChild(labelNode);
    } else {
      wrap.appendChild(labelNode);
      row.appendChild(control.node);
    }
    if (field.unit) row.appendChild(el("span", "unit", field.unit));
    if (!control.editable) row.appendChild(el("span", "lock", field.lock || "Settings file only"));
    wrap.appendChild(row);

    const describedBy = [];
    const text = field.help || (control.editable ? "" : field.note) || "";
    if (text) {
      const help = el("p", "help", text);
      help.id = `${id}-help`;
      describedBy.push(help.id);
      wrap.appendChild(help);
    }
    if (field.note && field.help && !control.editable) {
      const note = el("p", "help", field.note);
      wrap.appendChild(note);
    }
    // Filled in later: a warning from the backend, or a reason a change was refused.
    const message = el("p", "message");
    message.id = `${id}-message`;
    message.hidden = true;
    describedBy.push(message.id);
    wrap.appendChild(message);
    control.node.setAttribute("aria-describedby", describedBy.join(" "));

    if (control.editable) {
      control.node.addEventListener("input", onEdit);
      control.node.addEventListener("change", onEdit);
    }
    control.root = wrap;
    control.message = message;
    state.controls.set(field.path, control);
    return wrap;
  }

  function buildForm() {
    const container = $("sections");
    container.replaceChildren();
    state.controls.clear();
    state.catalogue.sections.forEach((section) => {
      const card = el("section", "card");
      card.id = `s-${section.id}`;
      card.appendChild(el("h3", null, section.title));
      if (section.intro) card.appendChild(el("p", "intro", section.intro));
      const grid = el("div", "fields");
      section.fields.forEach((field) => grid.appendChild(buildField(field)));
      card.appendChild(grid);
      container.appendChild(card);
    });
  }

  // ------------------------------------------------------ values and edits

  function loadValues(settings) {
    state.original.clear();
    state.fields.forEach((field, path) => {
      const value = getPath(settings, path);
      state.original.set(path, value);
      state.controls.get(path).write(value);
    });
  }

  function sameValue(a, b) {
    return JSON.stringify(a) === JSON.stringify(b);
  }

  // The edits made on the page: {changes, errors}. A field that does not hold a
  // usable value is in errors and never sent.
  function collect() {
    const changes = [];
    const errors = new Map();
    state.controls.forEach((control, path) => {
      if (!control.editable) return;
      const result = control.read();
      if (result.error) {
        errors.set(path, result.error);
      } else if (!sameValue(result.value, state.original.get(path))) {
        changes.push({ path, value: result.value });
      }
    });
    return { changes, errors };
  }

  // Back to what the backend said about the field: its warning, if it has one.
  function resetMark(path) {
    const control = state.controls.get(path);
    control.root.classList.remove("has-error", "has-warning");
    control.message.hidden = true;
    control.message.className = "message";
    control.message.textContent = "";
    if (state.warnings.has(path)) markField(path, "warning", state.warnings.get(path));
  }

  function clearFieldMarks() {
    state.controls.forEach((control, path) => resetMark(path));
  }

  function clearErrors() {
    state.controls.forEach((control, path) => {
      if (control.root.classList.contains("has-error")) resetMark(path);
    });
  }

  function markField(path, kind, text) {
    const control = state.controls.get(path);
    if (!control) return false;
    control.root.classList.add(kind === "error" ? "has-error" : "has-warning");
    control.message.textContent = text;
    control.message.className = `message ${kind}`;
    control.message.hidden = false;
    return true;
  }

  function refreshButtons() {
    const { changes, errors } = collect();
    state.controls.forEach((control, path) => {
      if (!control.editable) return;
      const edited = errors.has(path) || changes.some((item) => item.path === path);
      control.root.classList.toggle("changed", edited);
    });
    // A value that is not a number still counts as an edit: Save must stay
    // available, so that pressing it explains what to fix.
    const edits = changes.length + errors.size;
    $("save").disabled = state.saving || edits === 0;
    $("discard").disabled = state.saving || edits === 0;

    const parts = [];
    if (changes.length) parts.push(`${changes.length} unsaved ${changes.length === 1 ? "change" : "changes"}`);
    if (errors.size) parts.push(`${errors.size} ${errors.size === 1 ? "field has" : "fields have"} no valid number`);
    $("pending").textContent = parts.join(", ");
  }

  function onEdit(event) {
    const wrap = event.target.closest(".field");
    // An old refusal no longer describes what is typed.
    if (wrap && wrap.classList.contains("has-error")) resetMark(wrap.dataset.path);
    refreshButtons();
  }

  // -------------------------------------------------------------- warnings

  function showWarnings(warnings) {
    const list = $("warning-list");
    list.replaceChildren();
    warnings.forEach((warning) => {
      list.appendChild(el("li", null, warning.message));
    });
    $("warnings").hidden = warnings.length === 0;

    state.warnings = new Map(warnings.map((warning) => [warning.setting, warning.message]));
    clearFieldMarks();
  }

  // ----------------------------------------------------------- status chips

  function chip(id, text, kind) {
    const node = $(id);
    node.textContent = text;
    node.className = kind ? `chip ${kind}` : "chip";
  }

  function showStatus(status) {
    chip("chip-version", `Version ${status.version}`);
    chip(
      "chip-mode",
      status.account_mode ? `Account: ${status.account_mode.toUpperCase()}` : "Account: unknown",
      status.account_mode === "paper" ? "paper" : "alert"
    );
    chip("chip-broker", `IBKR: ${status.broker.replace(/_/g, " ")}`);
    const since = new Date(status.started_at).toLocaleTimeString();
    chip("chip-backend", `Backend: running since ${since}`, "ok");
  }

  function showUnreachable() {
    chip("chip-backend", "Backend: not reachable", "alert");
  }

  // ------------------------------------------------------------- loading

  function startHelp() {
    return [
      "Start it in a PowerShell window: python -m brotools.api",
      `This page looks for it at ${api.base}.`,
    ];
  }

  async function load({ keepEdits }) {
    let status;
    try {
      status = await api.status();
    } catch (error) {
      showUnreachable();
      if (!state.original.size) {
        $("loading").hidden = true;
        banner("error", "The backend is not running.", startHelp(), "connection");
      }
      return false;
    }
    showStatus(status);

    if (!status.settings_ok) {
      $("loading").hidden = true;
      $("settings-form").hidden = true;
      $("warnings").hidden = true;
      banner("error", "The settings file is invalid, so settings cannot be shown. Correct config/settings.yaml, then reload this page.", status.problems, "connection");
      return false;
    }

    // Hand edits and other front ends show up, unless something is typed here:
    // typed values are never replaced behind the user's back.
    if (keepEdits && state.controls.size) {
      const { changes, errors } = collect();
      if (changes.length || errors.size) return true;
    }

    let view;
    try {
      view = await api.settings();
    } catch (error) {
      if (error.kind === "unreachable") showUnreachable();
      else banner("error", error.message, error.problems);
      return false;
    }

    state.readOnly = new Set(view.read_only);
    if (!state.controls.size) buildForm();
    loadValues(view.settings);
    showWarnings(view.warnings);
    $("loading").hidden = true;
    $("settings-form").hidden = false;
    if ($("banner").dataset.tag === "connection") clearBanner();
    refreshButtons();
    return true;
  }

  // -------------------------------------------------------------- saving

  async function save(event) {
    event.preventDefault();
    if (state.saving) return;

    clearErrors();
    const { changes, errors } = collect();

    if (errors.size) {
      errors.forEach((text, path) => markField(path, "error", text));
      banner("error", "Not saved. Fix the fields marked below.", [...errors.keys()].map(label));
      return;
    }
    if (!changes.length) return;

    const body = {};
    changes.forEach((item) => nest(item.path, item.value, body));

    state.saving = true;
    refreshButtons();
    try {
      const result = await api.update(body);
      loadValues(result.settings);
      showWarnings(result.warnings);
      const lines = result.changed.map(
        (item) => `${label(item.setting)}: ${show(item.old)} -> ${show(item.new)}`
      );
      banner(
        "success",
        lines.length
          ? "Saved. These changes are recorded in the settings history."
          : "Nothing was different, so nothing was saved.",
        lines
      );
    } catch (error) {
      reportFailure(error);
    } finally {
      state.saving = false;
      refreshButtons();
    }
  }

  // Backend messages start with the setting, for example
  // "risk.risk_per_trade_pct: must be greater than 0 (you gave 0)".
  function reportFailure(error) {
    if (error.kind === "unreachable") {
      showUnreachable();
      banner("error", "Not saved. The backend is not reachable.", startHelp());
      return;
    }
    const lines = [];
    (error.problems || []).forEach((problem) => {
      const split = problem.indexOf(": ");
      const path = split > 0 ? problem.slice(0, split) : problem;
      if (state.controls.has(path)) {
        const reason = split > 0 ? problem.slice(split + 2) : problem;
        markField(path, "error", reason);
        lines.push(`${label(path)}: ${reason}`);
      } else {
        lines.push(problem);
      }
    });
    const title = error.status === 422
      ? "Not saved. The backend refused these values, and nothing was changed."
      : `Not saved. ${error.message}`;
    banner("error", title, lines);
  }

  function discard() {
    clearBanner();
    clearFieldMarks();
    state.original.forEach((value, path) => state.controls.get(path).write(value));
    refreshButtons(); // at once: the page must not wait for the backend to say "nothing to save"
    // Also pick up anything changed meanwhile (by hand or by another front end).
    load({ keepEdits: false });
  }

  // ---------------------------------------------------------------- start

  async function start() {
    if (location.protocol !== "http:" && location.protocol !== "https:") {
      $("loading").hidden = true;
      banner("error", "Open this page through the web server, not as a file.", [
        "Start it with: python web\\serve.py",
        "Then open http://127.0.0.1:8080",
      ]);
      return;
    }
    try {
      const response = await fetch("js/fields.json", { cache: "no-store" });
      if (!response.ok) throw new Error(`status ${response.status}`);
      state.catalogue = await response.json();
    } catch (error) {
      $("loading").hidden = true;
      banner("error", "The description of the settings could not be loaded.", [String(error)]);
      return;
    }
    state.catalogue.sections.forEach((section) =>
      section.fields.forEach((field) => state.fields.set(field.path, field))
    );

    $("settings-form").addEventListener("submit", save);
    $("discard").addEventListener("click", discard);

    await load({ keepEdits: false });
    // Light polling: keeps the status current and picks up edits made by hand.
    window.setInterval(() => load({ keepEdits: true }), POLL_MS);
  }

  start();
})();
