# ADR 0006: Card payments at the till through Teya POSLink

**Status:** Proposed. Not yet accepted. The open questions at the end need answers from Teya.

## Context

The till (epic #37) records sales, but card payments stay on the shop's own card machine: the
cashier types the amount into the terminal and then picks "card" on the till. That allows keying
errors, and the app has no proof a payment was approved. The shops use **Teya** card machines.

What Teya offers for in-person payments (from [developer.teya.com](https://developer.teya.com),
read 2026-12-19):

- **POSLink Direct API**: a cloud REST API. The till asks Teya to show an amount on a paired
  card machine and follows the result. Browser-based tills must use it, since the SDKs are
  native (Android, iOS, Windows).
- **ePOS SDK / All-in-One**: native SDKs, or an Android app that runs on the card machine itself.
- **No POSLink webhooks.** Neither the docs nor the POSLink OpenAPI spec define webhooks or
  callbacks. Results come from a Server-Sent Events (SSE) stream on the payment request.
  Signed webhooks (`x-teya-signature`, RSA SHA-256) exist only for Online Payments.
- **Pairing**: the merchant types a six-digit code into the card machine (Integrated mode). The
  `paired` event returns per-store `client_id`, `client_secret`, `store_id` and `terminal_id`.
  It returns them **only once**. The till gets access tokens with the client credentials grant.
  No refresh token is issued, so it asks again before the token expires.
- **Payments**: `POST /poslink/v3/payment-requests` with an `Idempotency-Key` header,
  `merchant_reference`, and the amount in minor units. Statuses are `NEW`, `IN_PROGRESS`,
  `CANCELLING`, then one final status: `SUCCESSFUL`, `FAILED` or `CANCELLED`.
  `GET /poslink/v3/payment-requests/{id}` (SSE) always starts with a `full` snapshot. It ends
  with a final `full` event that carries `gateway_payment_id`. Teya calls that event
  authoritative. A lost id can be found again by `store_id` + `merchant_reference`.
- **Cancel**: `PATCH .../payment-requests/{id}` with `CANCELLING` is only a request. It works
  only before a card is presented. A payment that is already being processed can still end
  `SUCCESSFUL`.
- **Refunds**: `POST /poslink/v2/refunds` with the original `gateway_payment_id` and an amount
  no larger than the sale. The answer is synchronous (`SUCCESS` / `FAILURE`; `PENDING` means
  send it again with the same key). There is **no endpoint to look a refund up later**. Teya
  documents no void of an approved payment. Unreferenced refunds are closed to new
  applications.
- **Environments**: staging `partner.teya.xyz`, production `partner.teya.com`. Credentials
  don't carry over. A free mock payment app (APK) runs on any Android device or emulator, so no
  card machine is needed. Direct API integrations must pass a certification call (login,
  payment, cancellation, and refunds if supported) before production.

## Decision

**Integrate the POSLink Direct API from the FastAPI back end, behind a `PaymentGateway`
interface. Stock falls only when a payment is approved.**

### Sale and payment flow

1. Scanning adds lines to an open sale. **Stock does not change while the sale is open.** This
   replaces "each sale removes stock immediately" in #37/#39. Removing a line or cancelling the
   sale (#41) then needs no reversal movements.
2. The cashier picks **Card**. The sale becomes `awaiting_payment`, and a `payments` row is saved
   with our own id. That id is the `merchant_reference` and the `Idempotency-Key`, and it is
   saved **before** Teya is called, so a retried call or a crash can't take a second payment.
3. The back end creates the payment request and follows its SSE stream in a background task. The
   till screen (HTMX) polls our own API for the payment status, never Teya.
4. A final status is applied once, as a guarded state change (`pending` → final). A repeated
   event, a reconnect snapshot or a second follower changes nothing.
   - `SUCCESSFUL`: store `gateway_payment_id`, mark the sale `completed`, then record a
     `sale` stock movement for each line through `ProductServiceInterface.adjust_stock`.
   - `FAILED` / `CANCELLED`: the sale goes back to `open`. The cashier can try again or take cash.
5. **Recovery.** After a restart or a dropped stream, the payment-status endpoint restarts the
   follower for any `pending` payment. The first `full` snapshot gives the current state even if
   the payment finished while we were down. If the Teya id was never saved, look it up by
   `merchant_reference`.

The **browser never reports a payment outcome**. Only the back end's reading of Teya's final
event completes a sale. This is the source of truth that webhooks would be elsewhere (see open
question 1).

Cash sales skip steps 2 to 5 and complete at once.

### Stock rules for paid sales

- The card has already been charged, so an approved sale's movements are **always recorded,
  even if stock goes below zero**. A negative level shows as a discrepancy for the next stock
  take. Refusing the movement would lose a real sale. This is an exception to the "never
  negative" check in `adjust`, for `sale` movements only.
- Sales and stock are in different databases (ADR 0004), so completing a sale can't be one
  transaction. Each movement carries the sale line id as a unique reference, which makes a
  retried completion idempotent.

### Refunds and cancellations

- **Before approval**: cancelling a sale that is `awaiting_payment` sends the `CANCELLING`
  request and waits for a final status. If Teya ends it `SUCCESSFUL` anyway, the sale completes
  as normal, and the cashier refunds it if needed.
- **After approval**: there is no void, so every reversal is a referenced refund (whole sale or
  chosen lines). A `refunds` row and its idempotency key are saved before the call. `PENDING`
  is retried with the same key, because Teya has no refund lookup.
- Each refunded line with **restock** ticked (the default) records a `refund` stock movement
  that puts the units back. Damaged goods are refunded without restocking.
- Unreferenced refunds are not used.

### Payment gateway interface

Following the Dependency Inversion pattern from PR 120, the `sales` module's `interfaces.py`
defines:

```python
class PaymentGateway(ABC):
    def start_payment(self, shop: ShopPaymentConfig, payment: NewCardPayment) -> GatewayPayment: ...
    def follow(self, shop: ShopPaymentConfig, provider_id: str) -> Iterator[GatewayPayment]: ...
    def find_by_reference(self, shop: ShopPaymentConfig, reference: UUID) -> GatewayPayment | None: ...
    def request_cancel(self, shop: ShopPaymentConfig, provider_id: str) -> None: ...
    def refund(self, shop: ShopPaymentConfig, refund: NewRefund) -> RefundResult: ...
```

Its models (Pydantic) use our own statuses (`pending`, `approved`, `declined`, `cancelled`)
and amounts in pence. `TeyaPOSLinkGateway` maps Teya's fields and statuses onto them.
`FakePaymentGateway` returns scripted outcomes for tests and local development. Only
`app/__main__.py` picks between them, based on settings. Pairing a card machine is a separate
back office action, not part of the gateway.

### Data

There is a new `sales` module with its own database (ADR 0004): `sales`, `sale_lines`,
`payments` and `refunds`, added by Flyway migrations. We store ids, amounts, statuses,
timestamps and the card brand at most. We never store card numbers.

### Secrets

- **Partner credentials** (Teya client id and secret for our pairing app) come from the
  environment: a hand-made Kubernetes Secret, the same as the database URLs. They are never
  committed.
- **Per-shop store credentials** from pairing are delivered only once. They are saved at once,
  encrypted with a key from the environment, and kept in the shop's settings.
- Access tokens stay in memory only and are renewed at about 80% of their lifetime. None of
  these values is ever logged or sent to the browser.

### PCI scope

The card machine reads the card and the PIN. Card data never reaches our app, network or
database. The app only sends amounts and receives ids and statuses. This keeps the app out of
cardholder-data handling. Which self-assessment the shops need is an open question.

### Testing

- Unit tests run the sale flow against `FakePaymentGateway`: approve, decline, cancel race,
  duplicate final events, refund `PENDING` then `SUCCESS`, and crash recovery.
- `TeyaPOSLinkGateway` is tested against recorded JSON and SSE responses through httpx's
  mock transport. CI never calls Teya.
- End-to-end runs are manual, against Teya staging with the mock payment app on an Android
  emulator. They are also the recording for certification.

## Options considered

- **A. Keep the standalone card machine.** The cashier keys the amount and marks the sale
  "card". There's nothing to build, but there are keying errors and no proof of payment. Keep
  it only as a manual fallback.
- **B. POSLink Direct API from the back end (chosen).** It fits the server-rendered till
  (ADR 0003), and credentials stay on the server.
- **C. POSLink Direct API from the browser.** This puts store credentials in the till's browser,
  and the outcome would be reported by the client. Rejected.
- **D. ePOS SDK or All-in-One app on the card machine.** This needs a native Android app
  alongside the web till. It is too much for the MVP.

## Consequences

- Card sales can't be miskeyed, and only an approved payment completes a sale or changes stock.
- The till depends on Teya's cloud. When Teya or the card machine is unreachable, the cashier
  uses option A and the sale is marked "card (manual)".
- The app gains its first outbound integration, a background follower per payment, an
  encryption key to manage, and a yearly Teya certification.
- #37, #39, #41 and #42 need rewriting for "stock falls on approval" before they are built.
  `MovementKind` gains `refund`, and stock movements gain a unique reference.
- Tips, Pay at Table, MOTO and the daily reconciliation against Teya's Reporting API are out of
  scope.

## Open questions for Teya

1. Is there any webhook or server notification for POSLink payments? If so, we would add a
   signed webhook endpoint (verify the signature on the raw body, deduplicate on the payment
   id) as the primary signal, and keep SSE for the live screen.
2. Can an in-house, single-business integration go through partner onboarding and
   certification, and what does onboarding ask for?
3. Are there rate or connection limits on SSE streams opened from a server?
4. When does a refund return 409 "cannot be reversed"? Is there a refund time limit, or a limit
   on partial refunds?
5. What does `metadata.payment_method_details` contain (brand, last four digits)?
6. Which PCI DSS self-assessment questionnaire does Teya expect from merchants who use POSLink?
7. Which scopes must the pairing request ask for (`payment_requests`, `payment_requests/id`,
   `refunds`)?
8. Payments taken in standalone fallback mode never reach the ePOS. Can the Reporting API match
   them to sales later?
