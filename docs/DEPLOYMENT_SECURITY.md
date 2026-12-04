# Workbench access and remote deployment

The CLI and Compose defaults serve PlotProof only on the host's loopback interface. Keep that default for the local judge workflow. Host and Origin checks reduce browser and DNS-rebinding risks; they do not identify a user. The container listens on its own network interfaces, so changing the published host binding can expose it.

## Optional login

Set the private server environment variable `PLOTPROOF_ACCESS_PASSWORD` to a long, unique random password before sharing the service. The username is `plotproof`. This password is separate from `PLOTPROOF_API_KEY`, which authorizes requests to a model provider. Do not reuse the provider key as a workbench password, put credentials in URLs, or commit them to the repository.

For Compose, use a private `.env` file beside `compose.yaml`; `.gitignore` and `.dockerignore` exclude it. Copy `.env.example` only if `.env` does not already exist, then set its values locally. Compose passes the access password into the container. For a direct CLI launch, set the variable in the server process's environment; the CLI does not automatically read `.env` files.

When the password is nonempty, the browser presents its standard HTTP Basic login prompt. The same credential protects dashboard HTML/assets, API reads and writes, downloadable images/exports, Swagger documentation and the OpenAPI schema. HTTP clients must send the same Basic credentials. Missing, empty, malformed and incorrect credentials receive `401`; user and password comparisons use constant-time operations. No workbench password is stored in application JavaScript or returned by an API. Authenticated responses prohibit shared/browser caching.

An unset or empty access password preserves anonymous localhost use. It does **not** enable authentication. Verify an unauthenticated request to `/api/overview` returns `401` after configuring a password and recreating the Compose service or restarting the direct CLI server. Verify a browser login succeeds before sharing access. `GET /api/health` remains public for container health checks and returns only status and application version. Other health methods and nested paths remain protected.

## HTTPS proxy configuration

HTTP Basic credentials are encoded, not encrypted. Keep the upstream host port on `127.0.0.1`; publish only an HTTPS reverse proxy with a trusted certificate. Never expose a Basic-auth endpoint over public plaintext HTTP. Restrict access to the upstream port so clients cannot bypass TLS or the proxy. A tunnel that terminates HTTPS must enforce the same restriction.

Set `PLOTPROOF_ALLOWED_HOSTS` to the proxy's exact hostname (comma-separated for multiple hosts, without a scheme, port or wildcard). Preserve that validated Host header at the proxy. Set `PLOTPROOF_ALLOWED_ORIGINS` to the exact HTTPS browser origin, for example `https://plotproof.example.org`; add a nonstandard port if one is used. Do not allow arbitrary hosts/origins. These variables and the password are supported by `compose.yaml` and illustrated in `.env.example`. Origin restrictions still apply after successful authentication.

Prevent brute-force attempts with rate limits/access controls at the HTTPS proxy. A VPN or an identity-aware proxy is preferable for a private team. Protect the host, container environment and mounted evidence directory, and keep provider keys scoped and revocable. The application does not implement per-user accounts, roles, rate limits, audit identity, automatic TLS, a distributed queue or logout/session management. Browser Basic credentials can remain cached until the browser session is closed; rotate the server password and restart the service to revoke old credentials.

Authentication adds access control. Frozen evidence hashes and provenance checks remain necessary to detect changes to artifact bytes; they do not substitute for host filesystem permissions or independent provider attestation.
