# Contributing

Thank you for considering a contribution. Planner is distributed under the MIT License; see [LICENSE](LICENSE).

## Before opening an issue

- Search existing issues for the same problem or suggestion.
- Use the bug or feature request template where available.
- Do not include personal planner data, database files, passwords, private hostnames or public IP addresses in an issue.
- For security vulnerabilities, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Development setup

Requirements:

- Python 3.12 or later.
- Docker Compose is optional for backend-only development.

Clone the repository, then run:

```bash
python -m unittest discover -s tests -v
python -m py_compile app.py
```

For a local application instance:

```bash
mkdir -p data
python app.py
```

Open http://127.0.0.1:8000.

## Pull requests

- Keep changes focused and explain the user-visible behaviour.
- Add or update tests for backend changes.
- Test calendar date boundaries, timezone rollovers and legacy database compatibility when touching date or storage logic.
- Do not commit `data/planner.db`, backups, `.env` files, credentials or personal deployment configuration.
- Update `CHANGELOG.md` and the relevant documentation for user-facing changes.
- Avoid adding dependencies where the Python standard library or browser APIs are sufficient.

## Style

- Python: standard library first; use clear names, type hints where they improve clarity, and explicit validation.
- JavaScript: vanilla browser JavaScript; avoid adding a build tool unless there is a clear reason.
- CSS: keep the existing responsive, dark, restrained visual language.
- Compose: retain least-privilege defaults and loopback-only port binding.
