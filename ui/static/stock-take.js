// Stock-take scanning screen (#36). No framework and no build step.
//
// Scanners in keyboard mode type a barcode in a fast burst and finish with Enter, so keys are
// captured at document level: the worker never has to click into a field. Each scan gets a
// scan_id and goes into a queue in localStorage before it is sent, and the queue is sent in
// order, one scan at a time. If the connection drops, scans wait in the queue and are resent
// with their original scan_id, which the API counts only once.
(() => {
  "use strict";

  const screen = document.getElementById("scan-screen");
  if (!screen) return;
  const stockTakeId = screen.dataset.stockTakeId;
  const queueKey = `stock-take-queue:${stockTakeId}`;
  const statusLine = document.getElementById("scan-status");
  const queueCount = document.getElementById("scan-queue");
  const counts = document.getElementById("counts");
  const createForm = document.getElementById("create-product");
  const MAX_GAP_MS = 100; // slower than this between keys is a person typing, not a scanner
  const RETRY_MS = 2000;

  let buffer = "";
  let lastKeyAt = 0;
  let sending = false;
  let retryTimer = null;
  let audio = null;

  // crypto.randomUUID needs a secure context, which a shop's LAN address often isn't.
  function newScanId() {
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  }

  const readQueue = () => JSON.parse(localStorage.getItem(queueKey) || "[]");
  function writeQueue(queue) {
    localStorage.setItem(queueKey, JSON.stringify(queue));
    queueCount.textContent = String(queue.length);
  }

  function show(text, kind) {
    statusLine.textContent = text;
    statusLine.className = `scan-status ${kind || ""}`;
  }

  function beep(frequency, ms, type) {
    try {
      audio = audio || new AudioContext();
      const tone = audio.createOscillator();
      tone.type = type;
      tone.frequency.value = frequency;
      tone.connect(audio.destination);
      tone.start();
      tone.stop(audio.currentTime + ms / 1000);
    } catch (_) {
      // No sound available: the colour still shows the result.
    }
  }

  function showCount(sku, counted) {
    let row = counts.querySelector(`tr[data-sku="${CSS.escape(sku)}"]`);
    if (!row) {
      row = document.createElement("tr");
      row.dataset.sku = sku;
      row.innerHTML = '<td class="mono"></td><td class="num"></td>';
      row.cells[0].textContent = sku;
      counts.prepend(row);
    }
    row.cells[1].textContent = String(counted);
  }

  function offerToCreate(barcode) {
    createForm.hidden = false;
    createForm.dataset.barcode = barcode;
    document.getElementById("new-barcode").textContent = barcode;
    document.getElementById("create-error").textContent = "";
    createForm.reset();
  }

  function enqueue(barcode) {
    const queue = readQueue();
    queue.push({ scan_id: newScanId(), barcode });
    writeQueue(queue);
    send();
  }

  async function send() {
    if (sending) return;
    sending = true;
    clearTimeout(retryTimer);
    try {
      let queue = readQueue();
      while (queue.length) {
        const scan = queue[0];
        let response;
        try {
          response = await fetch(`/stock-takes/${stockTakeId}/scans`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(scan),
          });
        } catch (_) {
          response = null; // offline: keep the scan and try again shortly
        }
        if (!response || response.status >= 500) {
          show(`Offline. ${queue.length} scan(s) will send when the connection is back.`, "offline");
          retryTimer = setTimeout(send, RETRY_MS);
          return;
        }
        queue = readQueue().slice(1);
        writeQueue(queue);
        await handle(scan, response);
      }
    } finally {
      sending = false;
    }
  }

  async function handle(scan, response) {
    const body = await response.json().catch(() => ({}));
    if (response.ok) {
      showCount(body.sku, body.counted);
      show(`${body.sku}: +${body.units_added}, counted ${body.counted}`, "ok");
      beep(880, 80, "sine");
    } else if (response.status === 404 && body.detail === "Unknown barcode") {
      show(`Unknown barcode ${scan.barcode}`, "unknown");
      beep(220, 350, "square");
      offerToCreate(scan.barcode);
    } else if (response.status === 409) {
      show("This stock take is closed. Reload the page.", "unknown");
      beep(220, 350, "square");
    } else {
      show(`Scan ${scan.barcode} was rejected (${response.status}).`, "unknown");
      beep(220, 350, "square");
    }
  }

  document.addEventListener("keydown", (event) => {
    if (event.target instanceof Element && event.target.closest("[data-typing]")) return;
    if (event.key === "Enter") {
      if (buffer) {
        event.preventDefault();
        enqueue(buffer);
        buffer = "";
      }
      return;
    }
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.timeStamp - lastKeyAt > MAX_GAP_MS) buffer = "";
    lastKeyAt = event.timeStamp;
    buffer += event.key;
    event.preventDefault();
  });

  createForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(createForm);
    const barcode = createForm.dataset.barcode;
    const product = {
      sku: form.get("sku"), name: form.get("name"), price_pence: Number(form.get("price_pence")),
    };
    const json = { "Content-Type": "application/json" };
    const created = await fetch("/products", { method: "POST", headers: json, body: JSON.stringify(product) });
    const linked = created.ok && await fetch(`/products/${encodeURIComponent(product.sku)}/barcodes`, {
      method: "POST", headers: json, body: JSON.stringify({ value: barcode }),
    });
    if (!created.ok || !linked.ok) {
      const failed = created.ok ? linked : created;
      const detail = (await failed.json().catch(() => ({}))).detail;
      document.getElementById("create-error").textContent =
        `Couldn't create the product: ${typeof detail === "string" ? detail : failed.status}`;
      return;
    }
    createForm.hidden = true;
    enqueue(barcode); // count the item that was scanned
  });
  createForm.querySelector("[data-dismiss]").addEventListener("click", () => {
    createForm.hidden = true;
  });

  window.addEventListener("online", send);
  writeQueue(readQueue());
  send(); // anything left from before a reload
})();
