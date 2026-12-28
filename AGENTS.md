# AGENTS.md

- All code, comments, docs, and commit messages in this repository are written in English.
- Python 3.12 project managed with uv; run tests with `uv run pytest`.
- Price logic lives in `src/ryanair_price_monitor/prices.py` (Ryanair), `wizzair.py` (Wizz Air via Flywizz) and `fx.py` (NBP rates), dispatched by `sources.py`; all of it must stay free of AWS dependencies so it runs both locally (`cli.py`) and in Lambda.
- The Ryanair and Wizz Air APIs are unofficial; keep requests to a minimum (Ryanair: one call per leg per check; Wizz Air: one timetable call per trip after the session handshake) and do not add aggressive retries.
- This is a personal project deployed to a private AWS account. Use private SSO config (`~/.aws/private-config`) here.
- Infrastructure will be managed with Terraform under `infra/`. Never commit state files or `*.tfvars` with secrets.
- The ntfy topic name acts as a secret; keep it out of the repository.
