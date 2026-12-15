#!/usr/bin/env bash
# StreamDrive installer.
#   curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/install.sh | bash
#   ... | bash -s -- --service     (also install and start a systemd service, needs sudo)
set -euo pipefail

REPO="${STREAMDRIVE_REPO:-nh-rhu/streamdrive}"
BRANCH="${STREAMDRIVE_BRANCH:-main}"
DIR="${STREAMDRIVE_DIR:-$HOME/streamdrive}"
SERVICE=0
[ "${1:-}" = "--service" ] && SERVICE=1

command -v python3 >/dev/null || { echo "Python 3 is required. Install it and run this again."; exit 1; }

if [ -d "$DIR/.git" ]; then
  echo "Updating $DIR ..."
  git -C "$DIR" pull --ff-only
elif command -v git >/dev/null; then
  echo "Downloading StreamDrive to $DIR ..."
  git clone --depth 1 --branch "$BRANCH" "https://github.com/$REPO.git" "$DIR"
elif command -v curl >/dev/null && command -v tar >/dev/null; then
  echo "Downloading StreamDrive to $DIR ..."
  mkdir -p "$DIR"
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz" | tar -xz --strip-components=1 -C "$DIR"
else
  echo "Need git, or curl and tar, to download StreamDrive."; exit 1
fi

if [ "$SERVICE" = 1 ]; then
  UNIT=/etc/systemd/system/streamdrive.service
  echo "Installing systemd service (sudo needed) ..."
  sudo tee "$UNIT" >/dev/null <<UNITEOF
[Unit]
Description=StreamDrive
After=network.target

[Service]
WorkingDirectory=$DIR
ExecStart=$(command -v python3) streamdrive.py
Restart=always
User=$USER

[Install]
WantedBy=multi-user.target
UNITEOF
  sudo systemctl daemon-reload
  sudo systemctl enable --now streamdrive
  echo "Running at http://localhost:8000"
else
  echo
  echo "Installed. Start it with:"
  echo "  cd $DIR && python3 streamdrive.py"
  echo "Then open http://localhost:8000"
fi
