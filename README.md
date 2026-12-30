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

## Render test deployment

The repository includes a Render Blueprint in `render.yaml`. In Render, create a
new Blueprint Instance from this GitHub repository and set `LOCAL_APP_USERNAME`
and `LOCAL_APP_PASSWORD` when prompted. Use a unique admin username and a
password of at least 12 characters; do not use the local `demo` credentials.

The free Render plan is suitable for a temporary test only. Its filesystem is
ephemeral, so endpoint configuration and viewer accounts created in the app can
be lost when the service restarts, sleeps, or is redeployed. The repository's
initial `endpoints.json` is empty. The free instance may also sleep when idle.
Use persistent storage before relying on saved configuration or accounts.

## Create a release

Publish a version tag to build and attach the Windows installer:

```powershell
git tag v1.0.0
git push origin v1.0.0
```
