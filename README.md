#Planner

An account-free planner designed to run on a home server, homelab or other private Docker host. It combines a to-do list, monthly calendar, repeating tasks, revision schedules, a rolling short-cycle list and project boards in one small application.

**No user accounts, subscriptions, hosted database or cloud service are required.** The application and its SQLite database run on infrastructure you control.

> **Licence:** Planner is released under the [MIT License](LICENSE). See [ownership and licensing](LICENSING.md) and [third-party notices](THIRD_PARTY_NOTICES.md) for scope and component information.

## Features

- **To do:** quick-add, edit, complete and delete tasks; tasks can have an optional due date.
- **Calendar:** Monday-first monthly calendar, overflow days, date-specific event creation and event editing/completion.
- **One-off events:** dated calendar tasks can optionally also appear in To do; the option defaults off. Undated tasks remain in To do.
- **Repeating tasks:** daily, selected weekdays or a custom interval, with an optional inclusive end date and occurrence-level completion/deletion.
- **Revision plans:** start date, deadline, intensity, static or deadline-weighted session placement, custom session labels and a highlighted deadline event.
- **Revision-linked projects:** revision plans automatically create a project board; completing the deadline or deleting the entire plan removes the linked board.
- **Projects:** standalone or revision-linked Kanban boards with Not done and Done columns.
- **Dump:** a separate Today/Tomorrow capture list. At the selected timezone's midnight, unfinished Today items move to Overflow, completed Today items are cleared, Tomorrow becomes Today, and the previous Overflow is cleared at the next rollover.
- **Timezones:** hourly fixed offsets from UTC-12:00 through UTC+12:00. The neutral default is UTC. The selected timezone is saved in the browser.
- **Responsive interface:** desktop navigation and a mobile navigation bar.
- **Persistent storage:** SQLite database in `./data/planner.db`, outside the container filesystem.

- <img width="700" height="400" alt="image" src="https://github.com/user-attachments/assets/3d16af42-8a90-4f52-8666-34a44aefd87a" />
- <img width="700" height="400" alt="image" src="https://github.com/user-attachments/assets/9fa49360-b34e-45e0-b8d5-73145788a74c" />
- <img width="700" height="400" alt="image" src="https://github.com/user-attachments/assets/3dec1e92-c751-45ce-be2d-90303a4d7b9e" />
- <img width="700" height="400" alt="image" src="https://github.com/user-attachments/assets/5c888cb8-916c-45e3-878d-c88ac9c08559" />
- <img width="700" height="400" alt="image" src="https://github.com/user-attachments/assets/d7df8fa5-4831-40d3-9ae6-934198efb940" />

See [docs/FEATURES.md](docs/FEATURES.md) for the full feature guide.

## Quick start

### Requirements

- Docker Engine with the Compose plugin, or Docker Desktop with Compose.
- A supported platform capable of running the official Python 3.12 slim image.

### Run

```bash
git clone https://github.com/OWNER/planner.git
cd planner
cp .env.example .env
docker compose up -d --build
```

Open **http://127.0.0.1:3456**.

On Windows PowerShell, use `Copy-Item .env.example .env` instead of `cp`.

Check the service:

```bash
docker compose ps
docker compose logs --tail=50 planner
curl -fsS http://127.0.0.1:3456/api/health
```

The expected health response is:

```json
{"status":"ok"}
```

### Default configuration

The example Compose deployment binds to loopback (`127.0.0.1`) so the application is not directly exposed to the LAN or internet. Settings can be changed in `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `PLANNER_VERSION` | `0.4.1` | Local Docker image tag |
| `PLANNER_BIND_ADDRESS` | `127.0.0.1` | Host interface to bind |
| `PLANNER_HTTP_PORT` | `3456` | Host-side HTTP port |
| `TZ` | `Etc/UTC` | Container/server timezone |

The persistent database is stored at `./data/planner.db`. Do not commit this file or share it publicly; it contains the planner's personal records.

## Network and security model

**This application has no authentication, accounts, user roles or permission separation.** Anyone who can reach the application can read, create, change and delete the same planner data. It is intended for one trusted user or a trusted shared household workspace, not as a public multi-user service.

- Keep the default loopback binding when using a reverse proxy on the same host.
- For remote access, prefer a private VPN or private network and an authentication layer at the reverse proxy if more than one person/device trust boundary is involved.
- Do not expose the application directly to the public internet or forward its port from a router.
- If changing `PLANNER_BIND_ADDRESS` to a LAN interface, use a private interface address and understand that all devices able to reach it have full access.
- Back up the SQLite database before upgrades and store backups securely.

See [docs/INSTALLATION.md](docs/INSTALLATION.md), [docs/BACKUP-RESTORE.md](docs/BACKUP-RESTORE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Data and privacy

Planner records are stored in SQLite in the mounted `data/` directory. The application does not require an external database, sign-in provider or third-party API for its core features. The timezone preference is stored in the browser's local storage; task and project data are stored in SQLite.

The application has no multi-user account model. Separate browser profiles do not create separate planner accounts: they access the same server-side database while keeping their own browser timezone preference.

## Development and tests

The Python backend uses the standard library and does not require third-party Python packages.

```bash
python -m unittest discover -s tests -v
python -m py_compile app.py
```

For local development without Docker:

```bash
mkdir -p data
python app.py
```

Then open http://127.0.0.1:8000. Set `PLANNER_DB_PATH`, `PLANNER_HOST` or `PLANNER_PORT` in the environment to change the local defaults.

## Project documentation

- [Feature guide](docs/FEATURES.md)
- [Installation and configuration](docs/INSTALLATION.md)
- [Backup and restore](docs/BACKUP-RESTORE.md)
- [Application architecture and API](docs/ARCHITECTURE.md)
- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Ownership and licensing](LICENSING.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)
- [MIT License](LICENSE)
- [GitHub publishing checklist](PUBLISHING.md)

## Contributions

Bug reports, suggestions and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) first.
