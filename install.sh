#!/usr/bin/env sh
set -eu

REPOSITORY="${1:-kevin-1-art/local-endpoint-lab}"
INSTALL_DIR="${HOME}/.local-endpoint-lab"

if ! command -v gh >/dev/null 2>&1; then
    echo "GitHub CLI (gh) is required to access private releases." >&2
    exit 1
fi

gh auth status >/dev/null 2>&1 || gh auth login

UNAME="$(uname -s)"
case "$UNAME" in
    Darwin)
        ASSET="EndpointLab-macOS.tar.gz"
        ;;
    Linux)
        ASSET="EndpointLab-Linux.tar.gz"
        ;;
    *)
        echo "Unsupported operating system: $UNAME" >&2
        exit 1
        ;;
esac

RELEASE_JSON="$(gh api "repos/$REPOSITORY/releases/latest")"
ASSET_ID="$(
    printf '%s' "$RELEASE_JSON" |
    python3 -c 'import json,sys; data=json.load(sys.stdin); print(next(a["id"] for a in data["assets"] if a["name"]=="'"$ASSET"'" ))'
)"

DOWNLOAD="/tmp/$ASSET"
gh api "repos/$REPOSITORY/releases/assets/$ASSET_ID" \
    -H "Accept: application/octet-stream" \
    --output "$DOWNLOAD"

mkdir -p "$INSTALL_DIR"
tar -xzf "$DOWNLOAD" -C "$INSTALL_DIR"
chmod +x "$INSTALL_DIR/EndpointLab" 2>/dev/null || true

if [ "$UNAME" = "Darwin" ]; then
    echo "Installed to $INSTALL_DIR/EndpointLab.app"
else
    echo "Installed to $INSTALL_DIR/EndpointLab"
fi
