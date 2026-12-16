# Security policy

## Reporting a vulnerability

Please use **GitHub private vulnerability reporting** on this repository (Security tab →
"Report a vulnerability"). Do not open a public issue for security problems, and do not
include real personal data in reports. Use fictional examples.

## Supported versions

Only the latest release on `main` receives security fixes while the project is pre-1.0.

## Threat model (summary)

ProspectAI is a single-user application on the user's own computer.

| Threat | Mitigation |
|---|---|
| Malicious website calls the local API (CSRF) | Every API call needs the `X-ProspectAI-Request` header, which forces a CORS preflight. CORS allows only the app's own origins. Foreign `Origin` values and `Sec-Fetch-Site: cross-site` are rejected. |
| DNS rebinding | The `Host` header must be a loopback name. |
| Network exposure | The server binds to loopback only. Other hosts are refused at startup. |
| Malicious uploads | Extension allowlist, magic-byte check, size limit enforced before parsing, PDF page limit, encrypted PDFs rejected, random storage names, no client-controlled paths. |
| Path traversal | All file paths are built by the app and checked with `ensure_within`. |
| Secret leakage | API keys are stored only in the OS keychain. Logs are redacted. Keys never appear in API responses. |
| Prompt injection from web content (Phase 2+) | Research output is validated against a strict JSON schema. Web content is never executed or treated as instructions. The research agent gets no unrestricted filesystem or email access. |
| SSRF | Every outbound request goes through one HTTP client. It resolves the host and connects only to public addresses it has checked (so DNS rebinding cannot slip in), re-checks every redirect, allows only http and https on ports 80 and 443, ignores proxy variables, caps response size and keeps no cookies. |
| Abuse of public sources | Every source is off by default and runs only on a user action. robots.txt is honoured, requests are rate-limited, social networks and aggregators are never fetched, and logins, CAPTCHAs and anti-bot protection are never bypassed. |
| Spending paid credits | Providers are asked for their free balance before every call, and a quota error blocks them locally until reset. Verifalia's paid credit packs are never used. |
| Accidental commit of private data | Runtime data lives outside the repo. Layered with `.gitignore`, gitleaks, pre-commit hooks and `scripts/privacy_audit.py`. |

### Known limitations

* Any program running under the same OS user can call the API on `127.0.0.1` and read the
  data folder. A per-launch API token is planned for Phase 6.
* The Content Security Policy is sent only when the backend serves the built UI, not when
  you use the Vite dev server.

## Safeguards for contributors

```bash
pip install pre-commit
pre-commit install          # runs gitleaks, ruff and the privacy audit on every commit
python scripts/privacy_audit.py --denylist /path/outside/repo/my_private_terms.txt
```

The denylist is a local file (one term per line, for example your own name) that must
never be committed.
