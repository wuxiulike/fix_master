#!/bin/sh
set -eu

if [ "$#" -ne 0 ]; then
    echo "usage: $0" >&2
    exit 2
fi
if [ "$(id -u)" -ne 0 ]; then
    echo "must run as root" >&2
    exit 1
fi

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$base"

getent group pi3-kvm-planner >/dev/null ||
    groupadd --system pi3-kvm-planner
getent group pi3-kvm-approver >/dev/null ||
    groupadd --system pi3-kvm-approver
getent group pi3-kvm-media >/dev/null ||
    groupadd --system pi3-kvm-media
getent group pi3-kvm-emergency >/dev/null ||
    groupadd --system pi3-kvm-emergency
getent group pi3-kvm-hermes >/dev/null ||
    groupadd --system pi3-kvm-hermes

if ! id pi3-kvm >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/pi3-kvm --create-home --shell /usr/sbin/nologin --gid pi3-kvm-planner pi3-kvm
else
    usermod -g pi3-kvm-planner -d /var/lib/pi3-kvm -s /usr/sbin/nologin pi3-kvm
fi
usermod -a -G pi3-kvm-approver pi3-kvm

if ! id pi3-kvm-agent >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/pi3-kvm-agent --create-home --shell /usr/sbin/nologin --gid pi3-kvm-planner pi3-kvm-agent
else
    usermod -g pi3-kvm-planner -d /var/lib/pi3-kvm-agent -s /usr/sbin/nologin pi3-kvm-agent
fi
gpasswd -d pi3-kvm-agent pi3-kvm-approver >/dev/null 2>&1 || true
usermod -a -G pi3-kvm-media pi3-kvm-agent
usermod -a -G pi3-kvm-emergency pi3-kvm-agent

if ! id pi3-kvm-capture >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/pi3-kvm-capture --create-home --shell /usr/sbin/nologin --gid pi3-kvm-media pi3-kvm-capture
else
    usermod -g pi3-kvm-media -d /var/lib/pi3-kvm-capture -s /usr/sbin/nologin pi3-kvm-capture
fi
gpasswd -d pi3-kvm-capture pi3-kvm-approver >/dev/null 2>&1 || true
gpasswd -d pi3-kvm-capture pi3-kvm-planner >/dev/null 2>&1 || true
gpasswd -d pi3-kvm-capture pi3-kvm-emergency >/dev/null 2>&1 || true

if ! id pi3-kvm-hermes >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/pi3-kvm-hermes --create-home --shell /usr/sbin/nologin --gid pi3-kvm-hermes pi3-kvm-hermes
else
    usermod -g pi3-kvm-hermes -d /var/lib/pi3-kvm-hermes -s /usr/sbin/nologin pi3-kvm-hermes
fi
gpasswd -d pi3-kvm-hermes pi3-kvm-planner >/dev/null 2>&1 || true
gpasswd -d pi3-kvm-hermes pi3-kvm-approver >/dev/null 2>&1 || true
usermod -a -G pi3-kvm-media pi3-kvm-hermes
usermod -a -G pi3-kvm-emergency pi3-kvm-hermes

install -d -o root -g root -m 0755 /etc/pi3-kvm
install -d -o pi3-kvm-hermes -g pi3-kvm-hermes -m 0700 /var/lib/pi3-kvm-hermes/.hermes
install -o root -g pi3-kvm-planner -m 0640 config/analysis-prompt.txt /etc/pi3-kvm/analysis-prompt.txt
if [ ! -f /etc/pi3-kvm/peer-heartbeat.env ]; then
    install -o root -g pi3-kvm-planner -m 0640 config/peer-heartbeat.env.example /etc/pi3-kvm/peer-heartbeat.env
fi
if [ ! -f /etc/pi3-kvm/hermes-platforms.env ]; then
    install -o root -g pi3-kvm-hermes -m 0640 config/hermes-platforms.env.example /etc/pi3-kvm/hermes-platforms.env
fi

install -d -o root -g root -m 0755 /usr/local/lib/pi3-kvm/pi3_kvm
for source in src/pi3_kvm/*.py; do
    install -o root -g root -m 0644 "$source" "/usr/local/lib/pi3-kvm/pi3_kvm/$(basename "$source")"
done
install -o root -g root -m 0755 bin/capturectl /usr/local/bin/capturectl
install -o root -g root -m 0755 bin/repairctl /usr/local/bin/repairctl
install -o root -g root -m 0755 bin/repair-loopctl /usr/local/bin/repair-loopctl
install -o root -g root -m 0755 bin/configure-hermes-kvm-tools /usr/local/sbin/configure-hermes-kvm-tools
install -o root -g root -m 0755 hermes/skills/visual-repair/scripts/repair-tool /usr/local/bin/repair-tool
install -d -o root -g root -m 0755 /usr/local/share/pi3-kvm
install -o root -g root -m 0644 edid/two-lane.edid /usr/local/share/pi3-kvm/two-lane.edid
install -d -o root -g root -m 0755 /usr/local/share/pi3-kvm/hermes/skills/visual-repair
install -o root -g root -m 0644 hermes/skills/visual-repair/SKILL.md /usr/local/share/pi3-kvm/hermes/skills/visual-repair/SKILL.md
install -d -o root -g root -m 0755 /var/lib/pi3-kvm-hermes/.hermes/skills
install -d -o root -g root -m 0755 /var/lib/pi3-kvm-hermes/.hermes/skills/visual-repair
install -o root -g root -m 0644 hermes/skills/visual-repair/SKILL.md /var/lib/pi3-kvm-hermes/.hermes/skills/visual-repair/SKILL.md
install -o root -g root -m 0644 systemd/pi3-kvm-capture.service /etc/systemd/system/pi3-kvm-capture.service
install -o root -g root -m 0644 systemd/pi3-kvm-controller.service /etc/systemd/system/pi3-kvm-controller.service
install -o root -g root -m 0644 systemd/pi3-kvm-repair-loop.service /etc/systemd/system/pi3-kvm-repair-loop.service
install -o root -g root -m 0644 systemd/pi3-kvm-hermes-gateway.service /etc/systemd/system/pi3-kvm-hermes-gateway.service
install -o root -g root -m 0644 systemd/pi3-kvm-peer-heartbeat.service /etc/systemd/system/pi3-kvm-peer-heartbeat.service

install -d -o pi3-kvm -g pi3-kvm-planner -m 0700 /var/lib/pi3-kvm/keys
if [ ! -f /var/lib/pi3-kvm/keys/zero_executor ]; then
    runuser -u pi3-kvm -- ssh-keygen -q -t ed25519 -N '' -f /var/lib/pi3-kvm/keys/zero_executor
fi
chown pi3-kvm:pi3-kvm-planner /var/lib/pi3-kvm/keys/zero_executor /var/lib/pi3-kvm/keys/zero_executor.pub
chmod 0600 /var/lib/pi3-kvm/keys/zero_executor
chmod 0644 /var/lib/pi3-kvm/keys/zero_executor.pub

systemctl daemon-reload
systemctl enable pi3-kvm-capture.service
systemctl enable pi3-kvm-controller.service
systemctl enable pi3-kvm-peer-heartbeat.service

echo "Pi 3 executor public key:"
cat /var/lib/pi3-kvm/keys/zero_executor.pub
