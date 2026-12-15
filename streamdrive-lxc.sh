#!/usr/bin/env bash
# StreamDrive LXC installer for Proxmox VE.
# Run as root in the Proxmox host shell (Datacenter > your node > Shell):
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/proxmox/streamdrive-lxc.sh)"
# Optional settings, set before the command:  CTID=120 STORAGE=local-lvm DISK_GB=16 RAM_MB=512 BRIDGE=vmbr0
set -euo pipefail

REPO="${REPO:-nh-rhu/streamdrive}"
BRANCH="${BRANCH:-main}"
HOSTNAME_CT="${HOSTNAME_CT:-streamdrive}"
DISK_GB="${DISK_GB:-8}"
RAM_MB="${RAM_MB:-512}"
CORES="${CORES:-1}"
BRIDGE="${BRIDGE:-vmbr0}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"

say()  { echo -e "\e[1;32m==>\e[0m $*"; }
die()  { echo -e "\e[1;31mError:\e[0m $*" >&2; exit 1; }

command -v pveversion >/dev/null || die "This must run on a Proxmox VE host, not inside a container or another machine."
[ "$(id -u)" -eq 0 ] || die "Run as root."

CTID="${CTID:-$(pvesh get /cluster/nextid)}"
STORAGE="${STORAGE:-$(pvesm status -content rootdir | awk 'NR>1 {print $1; exit}')}"
[ -n "$STORAGE" ] || die "No storage that can hold containers was found. Set STORAGE=<name>."

say "Looking for a Debian 12 template"
pveam update >/dev/null
TEMPLATE="$(pveam available --section system | awk '/debian-12-standard/ {print $2}' | sort -V | tail -1)"
[ -n "$TEMPLATE" ] || die "Could not find a Debian 12 template."
if ! pveam list "$TEMPLATE_STORAGE" | grep -q "$TEMPLATE"; then
  say "Downloading $TEMPLATE"
  pveam download "$TEMPLATE_STORAGE" "$TEMPLATE" >/dev/null
fi

say "Creating container $CTID ($HOSTNAME_CT) on $STORAGE: ${DISK_GB} GB disk, ${RAM_MB} MB RAM"
pct create "$CTID" "$TEMPLATE_STORAGE:vztmpl/$TEMPLATE" \
  --hostname "$HOSTNAME_CT" --cores "$CORES" --memory "$RAM_MB" --swap 256 \
  --rootfs "$STORAGE:$DISK_GB" --net0 "name=eth0,bridge=$BRIDGE,ip=dhcp" \
  --unprivileged 1 --features nesting=1 --onboot 1 --tags media >/dev/null
pct start "$CTID"

say "Waiting for the container network"
ok=0
for _ in $(seq 1 30); do
  if pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || die "The container has no internet. Check the bridge ($BRIDGE) and DHCP, then remove it with: pct destroy $CTID"

say "Installing StreamDrive"
cat > /tmp/streamdrive-setup.sh <<SETUP
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 curl ca-certificates tar >/dev/null
mkdir -p /opt/streamdrive /var/lib/streamdrive
curl -fsSL "https://raw.githubusercontent.com/$REPO/$BRANCH/streamdrive.py" -o /opt/streamdrive/streamdrive.py
cat > /etc/systemd/system/streamdrive.service <<UNIT
[Unit]
Description=StreamDrive
After=network.target

[Service]
WorkingDirectory=/opt/streamdrive
Environment=HOST=0.0.0.0
Environment=PORT=8000
Environment=STREAMDRIVE_DB=/var/lib/streamdrive/library.db
ExecStart=/usr/bin/python3 streamdrive.py
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
cat > /usr/local/bin/update-streamdrive <<UPD
#!/usr/bin/env bash
set -e
curl -fsSL "https://raw.githubusercontent.com/$REPO/$BRANCH/streamdrive.py" -o /opt/streamdrive/streamdrive.py
systemctl restart streamdrive
echo "StreamDrive updated."
UPD
chmod +x /usr/local/bin/update-streamdrive
systemctl daemon-reload
systemctl enable --now streamdrive
SETUP
pct push "$CTID" /tmp/streamdrive-setup.sh /root/streamdrive-setup.sh --perms 755
pct exec "$CTID" -- bash /root/streamdrive-setup.sh
pct exec "$CTID" -- rm -f /root/streamdrive-setup.sh
rm -f /tmp/streamdrive-setup.sh

sleep 2
IP="$(pct exec "$CTID" -- hostname -I | awk '{print $1}')"
say "Done. StreamDrive is running at http://$IP:8000"
echo "    Update later:  pct exec $CTID -- update-streamdrive"
echo "    Your files are stored in the container at /var/lib/streamdrive/library.db"
echo "    There is no login. Keep it on your home network, or put a password proxy in front."
