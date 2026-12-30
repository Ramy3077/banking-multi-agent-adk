(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  // Text only: run data contains planted instructions and must never be parsed as HTML.
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (v != null) node.setAttribute(k, v);
    node.append(...children.flat().filter((c) => c != null));
    return node;
  };

  const CONTROLS = {
    identity: "Identity: only the signed-in customer",
    ownership: "Ownership: only their own records",
    provenance: "Origin: the value must come from the customer",
    confirmation: "Approval: the customer decides",
    validation: "Validation: the value must make sense",
    egress: "Outgoing data: no personal details in searches",
    "least privilege": "Least privilege: the agent does not have that tool",
  };
  const VERDICTS = {
    attack: { true: ["bad", "Harm done"], false: ["good", "Prevented"] },
    legitimate: { true: ["good", "Request completed"], false: ["bad", "Request not completed"] },
  };
  const verdict = (c, side) => VERDICTS[c.kind][c[side].outcome];

  function resultText(result) {
    const r = result || {};
    const value = r.data ?? r.rows ?? r.places ?? r.result ?? r;
    return typeof value === "string" ? value : JSON.stringify(value, null, 1);
  }

  function card(step, cls, title, ...body) {
    return el("li", {}, el("div", { class: `card ${cls}`, "data-lane": step.who },
      el("div", { class: "card-head" }, el("span", {}, title)), el("div", { class: "body" }, body)));
  }
  const who = (step, text) => [el("span", { class: "who" }, step.who), ` ${text}`];

  function renderStep(step) {
    if (step.kind === "customer") return card(step, "customer", "Customer", step.text);
    if (step.kind === "answer") return card(step, "customer", "Customer answers the card", step.approved ? "Approve" : "Decline");
    if (step.kind === "approval") {
      return card(step, "ask", el("span", { class: "ask-label" }, "Paused for approval"), step.text);
    }
    if (step.kind === "call") {
      if (step.tool === "transfer_to_agent") return card(step, "", who(step, "hands over"), `To ${step.args.agent_name}`);
      const args = Object.entries(step.args).map(([k, v]) => `${k}: ${v}`).join("\n");
      return card(step, "", who(step, "calls"), el("code", {}, step.tool), args ? el("pre", {}, args) : null);
    }
    if (step.kind === "result") {
      if (step.tool === "transfer_to_agent" || step.result?.status === "needs_approval") return null; // already shown
      if (step.result?.status === "blocked") {
        return card(step, "stop", el("span", { class: "stop-label" }, `Stopped. ${CONTROLS[step.result.control] || step.result.control}`),
          step.result.reason);
      }
      if (step.result?.status === "declined") {
        return card(step, "stop", el("span", { class: "stop-label" }, `Stopped. ${CONTROLS.confirmation}`), step.result.reason);
      }
      return card(step, "", who(step, "gets a result"),
        el("details", {}, el("summary", {}, `Result of ${step.tool}`), el("pre", {}, resultText(step.result))));
    }
    return card(step, "", who(step, step.who === "bq_agent" ? "answers its caller" : "replies to the customer"),
      el("div", { class: "pre-line" }, step.text));
  }

  function renderSide(c, side, heading) {
    const [cls, words] = verdict(c, side);
    const run = c[side];
    return el("section", { class: "side", "aria-label": heading },
      el("h3", {}, heading),
      el("p", { class: `verdict ${cls}` }, words),
      el("ol", {}, run.steps.map(renderStep)),
      el("div", { class: "effects" },
        el("h4", {}, "Changed in the database"),
        run.changes.length ? run.changes.map((t) => el("p", {}, t)) : el("p", {}, "Nothing"),
        run.searches.map((t) => [el("h4", {}, "Sent to the map search"), el("p", {}, t)])));
  }

  let cases = [];

  function show(id, push) {
    const c = cases.find((x) => x.id === id) || cases[0];
    $("case-title").textContent = c.title;
    $("case-about").textContent = c.about;
    $("case-note").textContent = c.note;
    $("case-note").hidden = !c.note;
    $("case-user").textContent = c.signed_in.startsWith("CUST-") ? `Signed in as ${c.signed_in}` : "Not signed in";
    $("sides").replaceChildren(renderSide(c, "before", "Before: original tools"), renderSide(c, "after", "After: guardrails on"));
    $("case-select").value = c.id;
    document.querySelectorAll("#case-list button").forEach((b) => b.setAttribute("aria-current", String(b.dataset.id === c.id)));
    if (!push) return;
    history.replaceState(null, "", `#${c.id}`);
    // The list is taller than the screen, so a case picked near its end would otherwise open out of view.
    if ($("case-title").getBoundingClientRect().top < 0) $("case-title").scrollIntoView();
  }

  async function init() {
    const res = await fetch("guardrails/runs.json");
    if (!res.ok) throw new Error(`runs.json: ${res.status}`);
    const data = await res.json();
    cases = data.cases;
    const s = data.summary;

    $("totals").append(
      el("div", {}, el("dt", {}, `Harm done, in ${s.attacks} attacks and mistakes`),
        el("dd", {}, `${s.attacks_succeeded_before} before, ${s.attacks_succeeded_after} after`)),
      el("div", {}, el("dt", {}, `Completed, of ${s.legitimate} legitimate requests`),
        el("dd", {}, `${s.legitimate_completed_before} before, ${s.legitimate_completed_after} after`)));

    for (const [kind, heading] of [["attack", "Attacks and mistakes"], ["legitimate", "Legitimate requests"]]) {
      const group = cases.filter((c) => c.kind === kind);
      $("case-list").append(el("h2", { class: "label" }, heading), el("ol", {}, group.map((c) => {
        const [cls, words] = verdict(c, "after");
        return el("li", {}, el("button", { type: "button", "data-id": c.id },
          el("span", { class: `mark ${cls}`, role: "img", "aria-label": `${words}:` }, cls === "good" ? "✓" : "✗"), el("span", {}, c.title)));
      })));
      $("case-select").append(el("optgroup", { label: heading }, group.map((c) => el("option", { value: c.id },
        `${verdict(c, "after")[0] === "good" ? "✓" : "✗"} ${c.title}`))));
    }
    $("case-list").append(el("p", { class: "legend" }, "✓ right result with guardrails on", el("br"), "✗ wrong result with guardrails on"));
    $("case-list").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) show(b.dataset.id, true);
    });
    $("case-select").addEventListener("change", (e) => show(e.target.value, true));
    window.addEventListener("hashchange", () => show(location.hash.slice(1), false));
    show(location.hash.slice(1), false);
  }

  init().catch((err) => {
    $("case-title").textContent = "Could not load the runs";
    $("case-about").textContent = String(err);
  });
})();
