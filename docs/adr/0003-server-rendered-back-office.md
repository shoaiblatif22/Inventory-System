# ADR 0003: Server-rendered pages with Jinja and HTMX

**Status:** Accepted

## Context

The app needs a web front end, starting with the back office: the product list,
each product's details and barcodes, and CSV import. The screens were designed in
Magic Patterns and are deliberately plain: tables, forms and a few status
messages, with no rich client-side interaction.

The team's effort belongs in the back end. Stock, sales and imports carry the
business rules, the shop isolation and the data integrity. The UI only needs to
show that data and send simple changes back. The app is also meant for small
shops running cheap hardware, so pages must load fast with little to download.

ADR 0002 compared server-rendered HTMX, a React single-page app, and HTMX with a
small scan-capture module for the till. It is still open for the scanning
screens. This record settles the choice for every screen that doesn't scan.

## Decision

Render pages on the server with Jinja templates served by the existing FastAPI
app, and use HTMX for partial updates. Do not adopt a front-end framework such as
React or Vue.

- **A framework is overkill.** React or Vue would add Node, a bundler, a state
  library, a second test stack, matching API types and a second deployable. None
  of that pays off for tables and forms.
- **Simple and lightweight is just as effective.** Plain forms and links do
  everything these screens need. HTMX (about 50 kB, served by the app) adds live
  search, in-place page swaps and import progress polling with a few HTML
  attributes. The pages still work with JavaScript turned off.
- **A simple UI keeps the focus on back-end code.** Pages call the same services
  as the JSON API, so business rules live in one place and are tested once. The
  web layer only validates form input with Pydantic and renders templates.

How it is built:

- `app/web/` holds the page controller, form models, templates and static files.
  It calls feature code only through each module's `service`, like any other
  caller (ADR 0001).
- Every change is a form post that redirects back with a short message
  (post/redirect/get), so refreshing a page never repeats an action.
- `hx-boost` turns links and forms into in-place swaps, and 4xx pages are
  swapped too so form errors show where the user is.
- Styles are one hand-written CSS file with system fonts. There is no build step.

## Consequences

- No Node toolchain, bundle or extra container. The API image serves the pages.
- Pages need the API process up, which the shop needs anyway.
- Screens with heavy client-side state would be harder to build this way. The
  till and stock-take scanning screens remain under ADR 0002, which proposes a
  small TypeScript module just for scan capture and the offline queue.
- Forms have no CSRF protection yet. Add it with sign-in, before the pages are
  reachable from outside a developer's machine.

## When to revisit

Revisit if most screens come to need rich client-side state or offline editing,
or if a separate front-end team needs to work independently of the API.
