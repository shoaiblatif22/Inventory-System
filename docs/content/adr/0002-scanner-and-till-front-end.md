# ADR 0002: Web front end for the scanner and till screens

**Status:** Proposed (issue #15). Not yet accepted. The scanner evidence below is still to be
gathered.

## Context

The till (#42) and stock-take scanning screen (#36) are used with barcode scanners on cheap
hardware. Most USB scanners, and Bluetooth scanners or phones in keyboard (HID) mode, act as
a keyboard. They type the barcode very quickly, usually in under 50 ms, and finish with
Enter. That shapes the front end:

- **Focus.** Keystrokes go wherever focus is. A scan typed into a button, a dialog or nowhere
  is lost. #36 requires capture "without clicking into a field".
- **Missed or merged scans.** Two scans in quick succession can merge into one value if the
  field isn't cleared between them. A scan can also be dropped if the page re-renders the
  field while it is being typed. Capture must work on the Enter terminator, not on a timer
  or a server round trip.
- **Offline.** The stock-take screen must queue scans when Wi-Fi drops and send them in order,
  each with its original `scan_id` (#36). For version 1 the till only has to say clearly that
  it can't record a sale while offline (#42). The API is already idempotent on `scan_id` /
  `entry_id` (#33, #39), so a queued scan can be resent safely.
- **Speed.** A scanned item must appear within half a second with the running total (#42).
- **Team and stack.** The back end is FastAPI and Python, run with Docker Compose and the
  Helm chart in Toolkit `deployments/`. There is no JavaScript toolchain in the repo today.

## Options

### A. Server-rendered pages with HTMX

FastAPI renders Jinja templates. HTMX swaps in HTML fragments for each action, such as
posting a scan and returning the new sale line and total.

- **Scan focus:** possible, but each swap can replace or blur the input. The scan field has
  to sit outside the swapped region, and a little JS has to put focus back. HTMX's request
  queueing (`hx-sync`) helps keep scans in order but doesn't buffer keystrokes.
- **Offline queue:** not supported. HTMX needs the server for every interaction. The #36
  queue would be hand-written JS (IndexedDB plus a retry loop) beside HTMX, with two models
  of state on one screen.
- **Build effort:** lowest. It is Python and templates in the existing app, with no Node
  build, no client-side state library and no API contract to keep in sync.
- **Hosting:** the existing API container serves the pages, so there are no new deployables
  and no CORS. Pages need the API process up, which the till requires anyway.
- **Cheap hardware:** very light. It is mostly HTML, with HTMX at about 14 kB.

### B. React and TypeScript single-page app

A Vite-built SPA calls the JSON API. A service worker and IndexedDB handle offline work.

- **Scan focus:** full control. A global keydown listener can capture scans no matter what
  has focus, buffer by keystroke timing, and split on Enter. React re-renders don't touch the
  capture buffer.
- **Offline queue:** natural fit. Scans go into IndexedDB first and a sync loop drains them in
  order. The same code could later support offline tills.
- **Build effort:** highest. It adds Node, TypeScript, a bundler, a component and state
  library, a second test stack (Vitest or Playwright) and CI jobs. Every screen also needs
  matching API endpoints and types.
- **Hosting:** it needs a second artefact, either static files behind the API or a separate
  container or CDN. That means another image, Helm template and route, plus CORS or
  same-origin routing and cache-busting on deploys.
- **Cheap hardware:** fine after the first load. The bundle (about 150 kB or more) is cached
  by the service worker. First load and memory use are higher than A.

### C. HTMX pages plus one small TypeScript scan-capture module

Option A for every screen, plus a single framework-free TypeScript module (a few hundred
lines) used only on the till and stock-take screens. The module:

- listens for keydown at document level, buffers characters, and treats Enter (or a pause
  after a fast burst) as the end of a scan, so focus never decides whether a scan is captured;
- writes each scan with a new `scan_id` to an IndexedDB queue before sending it, and sends
  them in order (stock take) or refuses with a clear offline message (till, version 1);
- hands the server's HTML fragment to HTMX (`htmx.swap`) so rendering stays server-side.

Compared with the other options:

- **Scan focus and offline:** the same guarantees as B, in the one place that needs them.
- **Build effort:** close to A. One small TS file needs a compile step (esbuild or `tsc`)
  and unit tests for buffering and queue order. No framework or state library.
- **Hosting:** the same as A. The compiled module is a static file the API serves.
- **Risk:** two styles on the scanning screens. If the app later needs rich offline editing
  across many screens, moving to B would be more work.

## Comparison

| | A. HTMX | B. React SPA | C. HTMX + scan module |
| --- | --- | --- | --- |
| Keeps scans captured regardless of focus | Needs extra JS | Yes | Yes |
| Offline scan queue (#36) | Hand-written beside HTMX | Built in | Built in (module) |
| Build effort | Low | High | Low to medium |
| Hosting | Existing API container | Extra artefact, CORS/routing | Existing API container |
| Fit for cheap hardware | Best | Good after first load | Best |
| Room to grow into offline tills | Poor | Best | Moderate (module grows) |

## Recommendation (proposed)

Choose **C**. The hard requirements are reliable capture and the stock-take offline queue, and
both are scanning concerns. A focused module covers them without taking on an SPA build and
deploy for every screen. The API's `scan_id` idempotency already makes queued resends safe.

Revisit and move to **B** if offline tills become a requirement, or if most screens end up
needing client-side state beyond scanning.

## Evidence still needed before acceptance

Issue #15 asks for a one-day prototype tested with real scanners. Per the decision to write
the ADR first, no prototype has been built. Before this ADR is accepted, test the chosen
approach with:

- a USB scanner: 100 rapid scans of mixed barcodes, with none missed or merged, and focus
  deliberately moved to a button or dialog mid-run;
- a Bluetooth scanner or phone in keyboard mode: the same run, plus drop and restore Wi-Fi
  during it, and check that queued scans arrive in order with their original `scan_id`.

## Consequences if accepted

- Add Jinja templates and HTMX to the app, and a `frontend/` folder with the scan module, its
  build and tests in CI.
- Update #36, #42 and #39 to name the scan module for capture and queueing, and update the
  #50 and #51 search and tile tickets to say they are HTMX screens.
