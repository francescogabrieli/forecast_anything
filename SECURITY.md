# Security

Forecast Anything runs as a local workspace on your own machine. No supported-version schedule, hosted service or response-time commitment is established yet.

## Report a vulnerability

Report vulnerabilities privately through GitHub's private vulnerability reporting: open the [Security tab](https://github.com/francescogabrieli/forecast_anything/security) and choose **Report a vulnerability**. Do not post credentials, private source data or exploit details in a public issue. If the private route is unavailable, open a public issue that only asks for a private channel and contains no details. Share the affected revision (version or commit), a minimal synthetic reproducer, expected impact and relevant sanitized logs. No response-time commitment is established yet.

## Operate the local workspace

- Bind the API to loopback unless you have configured an appropriate network boundary and TLS. Its workspace bearer token grants broad workspace access; this is not a multi-user authorization system. `/health` is unauthenticated; documentation, normal API routes and event streams require authentication.
- Generate a private workspace token. Keep it out of source control, URLs and logs. The console holds its token in memory. Restrict `FORECAST_ANYTHING_CONSOLE_ORIGINS` to the exact trusted console origins; an empty setting permits no cross-origin browser access. CORS is not an authorization boundary.
- Treat source registration as privileged: registered CSV locations are read by the core process and HTTP JSON sources can make outbound requests. The HTTP adapter is not a general network isolation or SSRF prevention layer. Restrict filesystem permissions and source-service network access to the sources you intend to allow.
- Keep SQLite files on local disk, protect their permissions and backups, and run one worker per workspace. The source catalog retains source locations and secret references even though API responses omit them. Sanitized samples can still contain sensitive business data; review what a source exposes before registering it.
- For authenticated HTTP JSON sources, inject a source-scoped credential resolver in the application. `secret_ref` names a credential; it is not the credential itself. The stock CLI does not resolve arbitrary environment secrets. Authenticated fetches require HTTPS; redirects must preserve origin and credential-shaped URLs are rejected.

## Model and integration boundaries

External discovery clients use a dedicated bridge token and a distinct agent-to-core token. Keep these separate from the workspace token. The Python core owns source access, tool budgets and qualification. See the [runtime decision](docs/decisions/agent-runtime.md).

Timestral is the default model for new product forecasts. Its weights retain a separate license and should be prepared explicitly using the pinned revision. Do not enable its guarded real-model test or download weights as part of ordinary offline verification. External data, dependencies and weights retain their own terms and trust boundaries; keep revisions pinned and review changes before use.
