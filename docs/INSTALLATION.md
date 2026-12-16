# Installation

## Requirements

| Tool | Version | Check |
|---|---|---|
| Python | 3.11 or newer | `python --version` (Windows: `py -3 --version`) |
| Node.js | 20 or newer (with npm) | `node --version` |
| Git | any recent | `git --version` |
| Claude | optional, see [CLAUDE_SETUP.md](CLAUDE_SETUP.md) | |

## Quick setup

The setup scripts create a Python virtual environment in `backend/.venv`, install the
backend and frontend dependencies, build the UI, and create your private data folders
(outside the repository).

### Windows (PowerShell)

```powershell
git clone https://github.com/Wajdi15/prospectai.git
cd prospectai
.\scripts\setup.ps1
.\scripts\start.ps1
```

If PowerShell blocks scripts, allow them for this session only:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

### macOS and Linux

```bash
git clone https://github.com/Wajdi15/prospectai.git
cd prospectai
chmod +x scripts/*.sh
./scripts/setup.sh
./scripts/start.sh
```

On Linux, keyring needs a Secret Service provider (GNOME Keyring or KWallet) to store optional
API keys. Without one, ProspectAI still works but refuses to store keys. It never falls
back to plain-text storage.

## Manual setup

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
prospectai init

cd ../frontend
npm ci
npm run build

cd ../backend
prospectai serve
```

## Development mode (hot reload)

Run two terminals:

```bash
# terminal 1: PROSPECTAI_DEV=1 lets the Vite dev server's origin call the API
cd backend && PROSPECTAI_DEV=1 prospectai serve --no-browser
# terminal 2
cd frontend && npm run dev     # http://127.0.0.1:5173
```

In PowerShell, set the variable first: `$env:PROSPECTAI_DEV = "1"`. Do not set it for
everyday use: in development mode any page served on port 5173 can call the API.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `PROSPECTAI_DATA_DIR` | OS app-data folder | Private data root |
| `PROSPECTAI_EXCHANGE_DIR` | OS app-data folder + `-Exchange` | Folder shared with Claude |
| `PROSPECTAI_PORT` | `8765` | Local port |
| `PROSPECTAI_HOST` | `127.0.0.1` | Only loopback addresses are accepted |
| `PROSPECTAI_MAX_UPLOAD_MB` | `5` | CV size limit |
| `PROSPECTAI_DEV` | off | `1` trusts the Vite dev server (`http://127.0.0.1:5173`); development only |

Both data folders must be outside the repository and separate from each other. Otherwise
the app refuses to start.

## Uninstall

1. Optional: back up first (`prospectai backup`, then copy the `backups` folder).
2. Delete the data folders shown by `prospectai paths`.
3. Delete stored keys: open your OS keychain and remove the entries for the service
   `ProspectAI`.
4. Delete the cloned repository.

## Tested platforms

Phase 1 was tested on Windows 11 with Python 3.12 and Node 22. CI runs the backend tests on
Windows, macOS and Linux. Full cross-platform install tests are part of Phase 6.
