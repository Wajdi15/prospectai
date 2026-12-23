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
| Malicious website calls the local API (CSRF) | Every API call needs the `X-ProspectAI-Request` header, which forces a CORS preflight. CORS allows only the app's own origins; the Vite dev server's origin is trusted only when `PROSPECTAI_DEV=1` is set. Foreign `Origin` values and `Sec-Fetch-Site: cross-site` are rejected. |
| DNS rebinding | The `Host` header must be a loopback name. |
| Network exposure | The server binds to loopback only. Other hosts are refused at startup. |
| Malicious uploads | Extension allowlist, magic-byte check, size limit enforced before parsing, PDF page limit, encrypted PDFs rejected, random storage names, no client-controlled paths. PDFs are parsed by pypdf with decompression capped at 10 MB per stream (PDF bombs are rejected), no external decoder program, in a worker thread so other requests keep working. |
| Path traversal | All file paths are built by the app and checked with `ensure_within`. |
| Secret leakage | API keys are stored only in the OS keychain. Logs are redacted. Keys never appear in API responses. |
| Prompt injection from web content (Phase 2+) | Research output is validated against a strict JSON schema, and parsed without regular expressions that hostile text could slow down. Web content is never executed or treated as instructions. The Claude Code agent gets only WebSearch and WebFetch, runs in restricted mode in a per-user temporary folder outside the data folder, and may not fetch local or cloud-metadata hosts. Claude Code settings, hooks or MCP files that ProspectAI did not write are moved out of the exchange folder at every start. |
| SSRF | Every outbound request goes through one HTTP client. It resolves the host and connects only to public addresses it has checked (so DNS rebinding cannot slip in), including IPv4 addresses embedded in IPv6 translation prefixes, re-checks every redirect, allows only http and https on ports 80 and 443, ignores proxy variables, caps response size and total time, and keeps no cookies. |
| Hostile web content (denial of service) | robots.txt rules are matched without regular expressions, extraction patterns are bounded, page text and parser input are capped, and only known character sets are decoded. |
| Abuse of public sources | Every source is off by default and runs only on a user action. robots.txt is honoured, requests are rate-limited, social networks and aggregators are never fetched, and logins, CAPTCHAs and anti-bot protection are never bypassed. |
| Spending paid credits | Providers are asked for their free balance before every call; an unknown balance blocks the call. The balance check and the call run under one lock per provider, so two requests cannot both spend the last free credit. A quota error blocks the provider locally until reset. Verifalia's paid credit packs are never used. |
| Data left behind after deletion | Deleting the profile also deletes research runs and their task and result files, and SQLite overwrites deleted rows (`secure_delete`) and is compacted afterwards. Backups are never changed automatically. |
| Accidental commit of private data | Runtime data lives outside the repo. Layered with `.gitignore`, gitleaks, pre-commit hooks and `scripts/privacy_audit.py`. |
| Exported files | CSV cells that start with `=`, `+`, `-`, `@`, a tab or a carriage return get a leading apostrophe, so spreadsheet programs show them as text instead of running them as formulas. Exports need the request header like every other API call. |
| Supply chain | CI pins GitHub Actions to commit SHAs, never stores the checkout token, verifies the gitleaks download against a recorded checksum, and runs `npm audit` and `pip-audit`. Dependabot proposes updates weekly. |

### Known limitations

* Any program running under the same OS user can call the API on `127.0.0.1` and read the
  data folder. A per-launch API token is planned for Phase 7.
* The Content Security Policy is sent only when the backend serves the built UI, not when
  you use the Vite dev server.
* Claude Code permission rules match host names, not address ranges, so the research
  agent's WebFetch cannot be denied private network ranges (for example `10.0.0.0/8`) one
  by one. A hostile page could ask the agent to fetch an intranet address. ProspectAI's own
  API stays protected by its Host and header checks.
* Backups made from Settings keep the data they had when they were made, including your
  CV text. Delete old backups yourself when you delete your profile.
* Python's HTML parser had a slow case before Python 3.12.11 and 3.13.5; ProspectAI caps
  parser input, but use the latest patch release of your Python version.
* The privacy audit reads text files only. Binary files are blocked by type or must be
  reviewed by hand, and personal data inside image metadata is not detected.
* Last full security review: 2026-12-16 (network and parsing, local API and files,
  frontend, repository and dependencies).

## Safeguards for contributors

```bash
pip install pre-commit
pre-commit install          # runs gitleaks, ruff and the privacy audit on every commit
python scripts/privacy_audit.py --denylist /path/outside/repo/my_private_terms.txt
```

The denylist is a local file (one term per line, for example your own name) that must
never be committed.
