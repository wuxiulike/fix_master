#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo "usage: $0 EXECUTOR_ED25519_PUBLIC_KEY_FILE CAPTURE_ED25519_PUBLIC_KEY_FILE" >&2
    exit 2
fi
read_key() {
    key_file=$1
    key_role=$2
    key_snapshot=
    cleanup_key_snapshot() {
        [ -z "$key_snapshot" ] || rm -f -- "$key_snapshot"
    }
    trap cleanup_key_snapshot EXIT HUP INT TERM
    [ -f "$key_file" ] || {
        echo "invalid $key_role public key file" >&2
        exit 2
    }
    key_snapshot=$(mktemp /tmp/zero-kvm-public-key.XXXXXX)
    chmod 0600 -- "$key_snapshot"
    if ! awk '
            {
                lines += 1
                sub(/\r$/, "", $0)
                if (lines != 1 || (NF != 2 && NF != 3) || $1 != "ssh-ed25519") {
                    invalid = 1
                }
                if (NF == 2) {
                    value = $1 " " $2
                } else if (NF == 3) {
                    value = $1 " " $2 " " $3
                }
            }
            END {
                if (lines != 1 || invalid) {
                    exit 1
                }
                print value
            }
        ' "$key_file" > "$key_snapshot"
    then
        echo "invalid $key_role public key file" >&2
        exit 2
    fi
    /usr/bin/ssh-keygen -l -f "$key_snapshot" >/dev/null 2>&1 || {
        echo "invalid $key_role public key file" >&2
        exit 2
    }
    IFS=' ' read -r key_type key_blob key_comment < "$key_snapshot" || {
        echo "invalid $key_role public key file" >&2
        exit 2
    }
    rm -f -- "$key_snapshot"
    key_snapshot=
    trap - EXIT HUP INT TERM
    printf '%s %s\n' "$key_type" "$key_blob"
}

executor_key=$(read_key "$1" executor)
capture_key=$(read_key "$2" capture)

if [ "$(id -u)" -ne 0 ]; then
    echo "must run as root" >&2
    exit 1
fi

require_real_directory() {
    directory=$1
    if [ -L "$directory" ]; then
        echo "unsafe directory path: $directory" >&2
        exit 1
    fi
    if [ -e "$directory" ] && [ ! -d "$directory" ]; then
        echo "unsafe directory path: $directory" >&2
        exit 1
    fi
}

secure_root_directory() {
    directory=$1
    directory_mode=$2
    require_real_directory "$directory"
    if [ -e "$directory" ]; then
        chown -h root:root -- "$directory"
        chmod "$directory_mode" -- "$directory"
    else
        install -d -o root -g root -m "$directory_mode" "$directory"
    fi
    require_real_directory "$directory"
}

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$base"
sha256sum -c SHA256SUMS

install -o root -g root -m 0755 src/kvmctl-shell /usr/local/sbin/kvmctl-shell
install -o root -g root -m 0755 src/kvm-capture-ssh /usr/local/sbin/kvm-capture-ssh
install -d -o root -g root -m 0755 /usr/local/lib/zero-kbd
install -o root -g root -m 0644 src/service.py /usr/local/lib/zero-kbd/service.py
install -o root -g root -m 0644 src/panel_service.py /usr/local/lib/zero-kbd/panel_service.py
install -o root -g root -m 0644 src/kvm_executor.py /usr/local/lib/zero-kbd/kvm_executor.py
install -o root -g root -m 0644 src/media_policy.py /usr/local/lib/zero-kbd/media_policy.py
install -o root -g root -m 0644 src/zero_capture.py /usr/local/lib/zero-kbd/zero_capture.py
install -o root -g root -m 0755 src/kvmctl-ssh /usr/local/sbin/kvmctl-ssh
install -o root -g root -m 0755 src/kvm-release-all /usr/local/sbin/kvm-release-all
install -o root -g root -m 0755 src/zero-kvm-capture-setup /usr/local/sbin/zero-kvm-capture-setup
install -o root -g root -m 0644 systemd/zero-kbd.service /etc/systemd/system/zero-kbd.service
install -o root -g root -m 0644 systemd/zero-kvm-panel.service /etc/systemd/system/zero-kvm-panel.service
install -o root -g root -m 0644 systemd/zero-kvm-executor.service /etc/systemd/system/zero-kvm-executor.service
install -o root -g root -m 0644 systemd/zero-kvm-capture-ready.service /etc/systemd/system/zero-kvm-capture-ready.service
install -d -o root -g root -m 0755 /usr/local/share/zero-kvm
install -o root -g root -m 0644 ../pi3-kvm/edid/two-lane.edid /usr/local/share/zero-kvm/two-lane.edid

getent group zero-kvm-remote >/dev/null ||
    groupadd --system zero-kvm-remote
getent group zero-kvm-capture >/dev/null ||
    groupadd --system zero-kvm-capture
getent group video >/dev/null ||
    groupadd --system video
if ! id zero-kvm >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/zero-kvm-ssh --no-create-home --shell /usr/local/sbin/kvmctl-shell --gid zero-kvm-remote zero-kvm
else
    usermod -d /var/lib/zero-kvm-ssh -s /usr/local/sbin/kvmctl-shell -g zero-kvm-remote zero-kvm
fi
if ! id zero-kvm-capture >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/zero-kvm-capture --no-create-home --shell /usr/local/sbin/kvm-capture-ssh --gid zero-kvm-capture --groups video zero-kvm-capture
else
    usermod -d /var/lib/zero-kvm-capture -s /usr/local/sbin/kvm-capture-ssh -g zero-kvm-capture -G video zero-kvm-capture
fi

secure_root_directory "/var/lib/zero-kvm-ssh" 0755
secure_root_directory "/var/lib/zero-kvm-capture" 0755
secure_root_directory "/var/lib/zero-kvm-ssh/.ssh" 0710
secure_root_directory "/var/lib/zero-kvm-capture/.ssh" 0710
chown root:zero-kvm-remote -- "/var/lib/zero-kvm-ssh/.ssh"
chown root:zero-kvm-capture -- "/var/lib/zero-kvm-capture/.ssh"

require_real_directory "/var/lib/zero-kvm-ssh"
require_real_directory "/var/lib/zero-kvm-capture"
require_real_directory "/var/lib/zero-kvm-ssh/.ssh"
require_real_directory "/var/lib/zero-kvm-capture/.ssh"
install -o root -g zero-kvm-capture -m 0640 /dev/null /var/lib/zero-kvm-capture/capture.lock

executor_authorized_keys=/var/lib/zero-kvm-ssh/.ssh/authorized_keys
capture_authorized_keys=/var/lib/zero-kvm-capture/.ssh/authorized_keys
executor_authorized_keys_tmp=
capture_authorized_keys_tmp=
cleanup_authorized_keys() {
    [ -z "$executor_authorized_keys_tmp" ] || rm -f -- "$executor_authorized_keys_tmp"
    [ -z "$capture_authorized_keys_tmp" ] || rm -f -- "$capture_authorized_keys_tmp"
}
trap cleanup_authorized_keys EXIT HUP INT TERM

executor_authorized_keys_tmp=$(mktemp "${executor_authorized_keys}.XXXXXX")
chmod 0600 -- "${executor_authorized_keys_tmp}"
chown root:root -- "${executor_authorized_keys_tmp}"
printf 'restrict,command="/usr/local/sbin/kvmctl-ssh" %s controller-kvm-executor\n' \
    "$executor_key" > "$executor_authorized_keys_tmp"
chown root:zero-kvm-remote -- "${executor_authorized_keys_tmp}"
chmod 0640 -- "${executor_authorized_keys_tmp}"
mv -fT -- "${executor_authorized_keys_tmp}" "${executor_authorized_keys}"
executor_authorized_keys_tmp=

capture_authorized_keys_tmp=$(mktemp "${capture_authorized_keys}.XXXXXX")
chmod 0600 -- "${capture_authorized_keys_tmp}"
chown root:root -- "${capture_authorized_keys_tmp}"
printf 'restrict,command="/usr/local/sbin/kvm-capture-ssh" %s controller-kvm-capture\n' \
    "$capture_key" > "$capture_authorized_keys_tmp"
chown root:zero-kvm-capture -- "${capture_authorized_keys_tmp}"
chmod 0640 -- "${capture_authorized_keys_tmp}"
mv -fT -- "${capture_authorized_keys_tmp}" "${capture_authorized_keys}"
capture_authorized_keys_tmp=
trap - EXIT HUP INT TERM

systemctl daemon-reload
systemctl disable zero-mouse.service
systemctl enable zero-kvm-executor.service
systemctl enable zero-kvm-capture-ready.service
systemctl restart zero-kbd.service zero-kvm-panel.service zero-kvm-executor.service
systemctl is-active --quiet zero-kbd.service zero-kvm-panel.service zero-kvm-executor.service
