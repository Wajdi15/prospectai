# Contributing to ProspectAI

Thanks for helping. A few rules keep the project safe to share.

## Ground rules

* **Fictional data only.** Use names such as "Alex Example" or "Sam Sample", the
  `example.com`/`example.org` domains and Ofcom's drama phone range (for example
  `+44 20 7946 0123`). Never paste a real CV, email or contact into an issue, test or fixture.
* **No fake integrations.** If something cannot be verified, document the limitation instead
  of pretending it works.
* **No new paid services or LLM providers.** Claude is used only through the user's own
  subscription (Cowork, official CLI, manual chat).
* **No automatic email sending,** bulk mail, BCC campaigns or automatic follow-ups.
* Respect website terms, robots rules and rate limits. Never bypass logins or CAPTCHAs.

## Development setup

See [docs/INSTALLATION.md](docs/INSTALLATION.md), then:

```bash
pip install pre-commit && pre-commit install
cd backend && pytest && ruff check . && ruff format --check .
cd ../frontend && npm test && npm run build
python ../scripts/privacy_audit.py
```

## Pull requests

1. Keep each PR small and focused on one task from `docs/PROGRESS.md` or `docs/ROADMAP.md`.
2. Add or update tests. Schema changes need an Alembic migration.
3. Update the docs that describe the behavior you changed.
4. CI must pass: tests, lint, build, gitleaks and the privacy audit.
5. Use short, plain commit messages ("Add Lever adapter", "Fix CV page limit").

## Code style

* Python: Ruff (configured in `backend/pyproject.toml`), type hints and small functions.
  Services must not import FastAPI.
* TypeScript: strict mode, components in `src/components`, pages in `src/pages`, and all
  HTTP calls through `src/lib/api.ts`.
* Accessibility: every input has a label, keyboard navigation works, and color is never the
  only signal.

By contributing you agree that your contribution is licensed under the MIT License.
