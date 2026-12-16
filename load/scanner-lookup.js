// Scanner lookup load test for GET /products/by-barcode/{barcode}.
// Install k6 (https://grafana.com/docs/k6/latest/set-up/install-k6/). Seed first with seed-catalogue.sql, then:
//   k6 run -e BASE_URL=http://localhost:8000 -e SHOP_ID=<uuid> -e PRODUCTS=20000 load/scanner-lookup.js
// Fails if p95 is 100 ms or more, or if any lookup is not a 200.
import http from 'k6/http';
import { check } from 'k6';

const baseUrl = __ENV.BASE_URL || 'http://localhost:8000';
const products = Number(__ENV.PRODUCTS || 20000);
const headers = { 'X-Organisation-ID': __ENV.SHOP_ID };

export const options = {
  vus: Number(__ENV.VUS || 10),
  duration: __ENV.DURATION || '30s',
  thresholds: {
    http_req_duration: ['p(95)<100'],
    checks: ['rate==1'],
  },
};

export default function () {
  const n = 1 + Math.floor(Math.random() * products);
  const barcode = 'LOAD' + String(n).padStart(7, '0');
  const response = http.get(`${baseUrl}/products/by-barcode/${barcode}`, { headers });
  check(response, { 'found': (r) => r.status === 200 });
}
