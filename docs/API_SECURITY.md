# API source-address security

> **Superseded authentication note (OD-F-2):** Google sign-in (Firebase Auth)
> supersedes Discord OTP login and the OTP endpoints have been removed. The
> proxy trust, rate-limit, and header guidance below remains relevant for the
> API.

S8 originally added per-source-address controls for the public OTP endpoints. The backend
continues to apply its existing per-person limits as well. Source-address
limits are 100 OTP requests and 300 verification attempts in a 15-minute
window by default. A source-limited OTP request keeps the neutral
`202 {"status":"accepted"}` response; a source-limited verification returns
the existing `429 RATE_LIMITED` response.

Requirement trace: the source-address rate limits and seven-day session policy
implement the authentication security portion of NFR-SEC-06. Proxy trust,
durable shared limiting and response headers are operational controls that
support that requirement; they do not change authorization requirements.

## Client address and reverse proxies

`serve-api` disables Uvicorn's automatic proxy-header rewriting. The API uses
the direct socket peer unless that peer belongs to an explicitly configured
`API_TRUSTED_PROXY_CIDRS` list. The default list is empty. Forwarding headers
from any other peer are ignored, including forged `X-Forwarded-For` values.

For a trusted peer, the API parses the comma-separated `X-Forwarded-For` chain
right-to-left and stops at the first untrusted address. A trusted proxy must
append the address it actually observed or overwrite any client-provided
forwarding value. Configure only narrow proxy addresses or networks, for
example `127.0.0.1/32` or `2001:db8:1234::5/128`; never use a trust-all range.
Missing or malformed forwarding data from a trusted proxy is rejected on the
OTP endpoints. The app accepts IP literals, not hostnames or `Forwarded` header
syntax. IPv4, IPv6 and IPv4-mapped IPv6 addresses are canonicalized.

When the trusted-proxy list is empty and traffic arrives through a proxy,
requests share the proxy's direct peer address and therefore its rate-limit
budget. The deployment firewall should prevent clients from bypassing the
configured proxy and connecting directly to an exposed API bind address.

## Configuration

The API requires `API_RATE_LIMIT_HMAC_KEY`. Startup fails if it is missing or
shorter than 32 UTF-8 bytes; the application never generates or replaces it.
Generate a high-entropy value once and place it in the deployment's secret
manager, not in source control or command-line arguments:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Every API process sharing the same database must use the same stable key. The
key is used only to HMAC canonical IP bytes before storage. Raw addresses and
HMAC values are not included in API responses or request logs. The key is
excluded from configuration representations.

| Environment variable | Default | Purpose |
| --- | ---: | --- |
| `API_RATE_LIMIT_HMAC_KEY` | Required | Stable shared secret for source-address HMACs |
| `API_TRUSTED_PROXY_CIDRS` | Empty | Comma-separated proxy peer CIDRs; empty trusts none |
| `AUTH_OTP_SOURCE_LIMIT` | `100` | OTP requests per address in the source window |
| `AUTH_VERIFY_SOURCE_LIMIT` | `300` | Verification attempts per address in the source window |
| `AUTH_SOURCE_RATE_WINDOW_SECONDS` | `900` | Source-address window in seconds |
| `API_SOURCE_RATE_MAX_RECORDS` | `100000` | Maximum active source-attempt rows in SQLite |

The source window is configured separately from the existing per-person
`AUTH_RATE_WINDOW_SECONDS`, preserving per-person behavior. At the global row
cap, new address attempts fail closed until expired entries are cleaned. This
preserves the cap but can deny sign-in to new addresses during a high-cardinality
flood; monitor capacity as part of operations.

## Storage, cleanup and key rotation

Migration 0029 stores only the HMAC digest, endpoint kind and attempt time in
SQLite. A `BEGIN IMMEDIATE` transaction deletes rows strictly older than the
active window, checks the applicable endpoint budget and global row cap, then
inserts the attempt. Rows exactly on the window boundary remain active. Rejected
attempts do not add rows. The table is shared by API processes using the same
SQLite database, persists across process restarts, and is excluded from exports.

Rotate the HMAC key deliberately: because stored digests are keyed, changing
the key makes existing active rows unmatchable and effectively starts new
address budgets. Schedule rotation during a quiet period, coordinate the new
key across every API process, and allow at least one source window for old rows
to expire before treating the limiter as fully settled. No process silently
generates a replacement key.

## Response headers and TLS

The API applies `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`,
and `Referrer-Policy: no-referrer` to success and error responses. It does not
emit HSTS: this API terminates plain HTTP and cannot safely infer external TLS
from an untrusted forwarded-proto header. Configure HSTS at the eventual
TLS-terminating reverse proxy alongside HTTPS, as required by NFR-SEC-06.
`deploy/Caddyfile.example` sets `Strict-Transport-Security: max-age=31536000`
on the HTTPS site; any other proxy deployment must set an equivalent header and
verify it on a real HTTPS response.

These per-address limits can affect many festival attendees behind one venue
NAT or shared Wi-Fi egress address. The defaults are configurable; operators
should size them for the event network without weakening the existing
per-person controls.
