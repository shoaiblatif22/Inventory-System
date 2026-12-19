// Till screen (#42). No framework and no build step.
//
// Scanners in keyboard mode type a barcode in a fast burst and finish with Enter, so keys are
// captured at document level, as on the stock-take screen. The first scan opens a sale; its ID
// is kept in localStorage so a reload carries on with the same basket. Every action goes to the
// JSON sale API one at a time, and the basket is drawn from the sale the API returns, so the
// screen always shows what was recorded. Offline tills are out of scope for version 1: if the
// API can't be reached, the screen says so and nothing is queued.
(() => {
  "use strict";

  const till = document.getElementById("till");
  if (!till) return;
  const SALE_KEY = "till-sale";
  const MAX_GAP_MS = 100; // slower than this between keys is a person typing, not a scanner
  const VAT_LABELS = { standard: "VAT 20%", reduced: "VAT 5%", zero: "VAT 0%", exempt: "VAT exempt" };
  const statusLine = document.getElementById("till-status");
  const lines = document.getElementById("lines");
  const total = document.getElementById("total");
  const vat = document.getElementById("vat");
  const payButtons = till.querySelectorAll("[data-pay]");
  const cancelButton = document.getElementById("cancel-sale");
  const json = { "Content-Type": "application/json" };

  let saleId = localStorage.getItem(SALE_KEY);
  let busy = Promise.resolve();
  let buffer = "";
  let lastKeyAt = 0;
  let audio = null;

  class Unreachable extends Error {}

  const gbp = (pence) => `£${(pence / 100).toFixed(2)}`;

  // crypto.randomUUID needs a secure context, which a shop's LAN address often isn't.
  function newScanId() {
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  }

  function show(text, kind) {
    statusLine.textContent = text;
    statusLine.className = `scan-status ${kind || ""}`;
  }

  function beep(ok) {
    try {
      audio = audio || new AudioContext();
      const tone = audio.createOscillator();
      tone.type = ok ? "sine" : "square";
      tone.frequency.value = ok ? 880 : 220;
      tone.connect(audio.destination);
      tone.start();
      tone.stop(audio.currentTime + (ok ? 0.08 : 0.35));
    } catch (_) {
      // No sound available: the colour still shows the result.
    }
  }

  // One request; throws Unreachable when the API can't be reached or fails on its side.
  async function call(method, path, body) {
    let response;
    try {
      response = await fetch(path, {
        method, headers: body ? json : {}, body: body ? JSON.stringify(body) : undefined,
      });
    } catch (_) {
      throw new Unreachable();
    }
    if (response.status >= 500) throw new Unreachable();
    return { status: response.status, ok: response.ok, body: await response.json().catch(() => ({})) };
  }

  function render(sale) {
    const current = sale && sale.status === "open" ? sale : null;
    lines.replaceChildren(...(current ? current.lines : []).map((line) => {
      const row = document.createElement("tr");
      row.dataset.line = line.id;
      row.innerHTML = '<td></td><td class="num"></td><td class="num"></td><td class="num"></td>' +
        '<td class="num"><button class="link danger" type="button">Remove</button></td>';
      row.cells[0].textContent = line.name;
      row.cells[1].textContent = String(line.units);
      row.cells[2].textContent = gbp(line.unit_price_pence);
      row.cells[3].textContent = gbp(line.line_total_pence);
      row.querySelector("button").setAttribute("aria-label", `Remove ${line.name}`);
      return row;
    }));
    total.textContent = gbp(current ? current.total_pence : 0);
    vat.replaceChildren(...(current ? current.vat_totals : []).flatMap((rate) => {
      const label = document.createElement("dt");
      const amount = document.createElement("dd");
      label.textContent = VAT_LABELS[rate.vat_rate] || rate.vat_rate;
      amount.textContent = gbp(rate.vat_pence);
      return [label, amount];
    }));
    const empty = !current || current.lines.length === 0;
    payButtons.forEach((button) => { button.disabled = empty; });
    cancelButton.disabled = !current;
  }

  function forgetSale() {
    saleId = null;
    localStorage.removeItem(SALE_KEY);
    render(null);
  }

  async function openSale() {
    const opened = await call("POST", "/sales");
    if (!opened.ok) throw new Error(`Couldn't open a sale (${opened.status}).`);
    saleId = opened.body.id;
    localStorage.setItem(SALE_KEY, saleId);
    return saleId;
  }

  async function refresh() {
    const sale = await call("GET", `/sales/${saleId}`);
    if (sale.ok && sale.body.status === "open") render(sale.body);
    else forgetSale();
  }

  async function scan(barcode, retried) {
    const sale = saleId || await openSale();
    const added = await call("POST", `/sales/${sale}/scans`, { scan_id: newScanId(), barcode });
    const detail = added.body.detail;
    if (added.ok) {
      await refresh();
      show(`${added.body.name}: ${gbp(added.body.line_total_pence)}`, "ok");
      beep(true);
    } else if (!retried && (detail === "Sale not found" || detail === "Sale is no longer open")) {
      forgetSale(); // closed on another screen: start a new sale with this item
      await scan(barcode, true);
    } else {
      show(detail === "Unknown barcode" ? `Unknown barcode ${barcode}` :
        typeof detail === "string" ? detail : `Scan ${barcode} was rejected (${added.status}).`,
      "unknown");
      beep(false);
    }
  }

  async function removeLine(lineId) {
    const removed = await call("DELETE", `/sales/${saleId}/lines/${lineId}`);
    if (removed.ok) {
      render(removed.body);
      show("Item removed.", "ok");
    } else {
      await refresh();
      show("That item couldn't be removed. The basket shows what is recorded.", "unknown");
    }
  }

  async function pay(method) {
    const paid = await call("POST", `/sales/${saleId}/complete`, { payment_method: method });
    if (!paid.ok) {
      await refresh();
      show(typeof paid.body.detail === "string" ? paid.body.detail : "The sale couldn't be completed.", "unknown");
      return;
    }
    forgetSale();
    show(`Paid ${gbp(paid.body.total_pence)} by ${method}. Ready for the next customer.`, "ok");
  }

  async function cancelSale() {
    const cancelled = await call("POST", `/sales/${saleId}/cancel`);
    forgetSale();
    show(cancelled.ok ? "Sale cancelled. Ready for the next customer." :
      "That sale was already completed. Ready for the next customer.", cancelled.ok ? "ok" : "unknown");
  }

  // Run actions one at a time, in the order they happened.
  function queue(action) {
    busy = busy.then(action).catch((error) => {
      if (error instanceof Unreachable) {
        show("Can't reach the server, so this sale can't be recorded. Check the connection, then try again.", "offline");
      } else {
        show(error.message, "unknown");
      }
      beep(false);
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      if (buffer) {
        event.preventDefault(); // a scan, not a press of the focused button
        const barcode = buffer;
        buffer = "";
        queue(() => scan(barcode, false));
      }
      return;
    }
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.timeStamp - lastKeyAt > MAX_GAP_MS) buffer = "";
    lastKeyAt = event.timeStamp;
    buffer += event.key;
    event.preventDefault();
  });

  lines.addEventListener("click", (event) => {
    const row = event.target instanceof Element && event.target.closest("button") &&
      event.target.closest("tr[data-line]");
    if (row) queue(() => removeLine(row.dataset.line));
  });
  payButtons.forEach((button) => button.addEventListener("click", () => {
    button.blur();
    queue(() => pay(button.dataset.pay));
  }));
  cancelButton.addEventListener("click", () => {
    cancelButton.blur();
    if (saleId) queue(cancelSale);
  });

  if (saleId) queue(refresh); // carry on with the basket from before a reload
})();
