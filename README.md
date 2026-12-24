# Local Endpoint Lab

A Windows desktop app for logging in, running configured HTTP endpoints, and managing viewer accounts.

## Install from GitHub

### Windows

Download `EndpointLab-Setup.exe` from the latest GitHub Release and run it. The installer needs no administrator access.

### macOS

Download `EndpointLab-macOS.tar.gz`, extract it, and move `EndpointLab.app` to Applications.

Or, with GitHub CLI authenticated:

```sh
sh install.sh
```

### Linux

Download `EndpointLab-Linux.tar.gz`, extract it, and run `EndpointLab`.

Or:

```sh
sh install.sh
~/.local-endpoint-lab/EndpointLab
```

## Login

The packaged app starts an endpoint server on `http://127.0.0.1:8765`.

- Default administrator: `demo`
- Default password: `demo`

Set your own credentials before starting the app:

```powershell
$env:LOCAL_APP_USERNAME = "your-admin"
$env:LOCAL_APP_PASSWORD = "your-strong-password"
$env:LOCAL_APP_PORT = "8765"
```

The app stores runtime configuration in `endpoints.json` and viewer credentials in `users.json`. Both remain local to the installed machine.

## Development run

Requirements: Windows with Python 3.11 or newer.

```bat
run.bat
```

Or:

```powershell
$env:LOCAL_APP_PORT = "8765"
python server.py
```

Open `http://127.0.0.1:8765`.

## Create a release

Publish a version tag to build and attach the Windows installer:

```powershell
git tag v1.0.0
git push origin v1.0.0
```
