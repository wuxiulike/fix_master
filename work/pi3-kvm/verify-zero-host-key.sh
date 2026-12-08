#!/bin/sh
set -eu

if [ "$#" -eq 3 ]; then
    host=$1
    expected=$2
    output=$3
else
    echo "usage: $0 HOST EXPECTED_SHA256 OUTPUT" >&2
    exit 2
fi

case "$host" in
    ""|-*|*[!A-Za-z0-9.:-]*)
        echo "invalid host" >&2
        exit 2
        ;;
esac
case "$expected" in
    SHA256:*) ;;
    *)
        echo "expected fingerprint must start with SHA256:" >&2
        exit 2
        ;;
esac

output_dir=$(dirname -- "$output")
if [ ! -d "$output_dir" ]; then
    echo "output directory does not exist" >&2
    exit 2
fi

temp_dir=$(mktemp -d)
staged=
cleanup() {
    rm -f -- "$staged"
    rm -rf -- "$temp_dir"
}
trap cleanup EXIT HUP INT TERM

scan=$temp_dir/known_hosts
ssh-keyscan -T 5 -t ed25519 "$host" >"$scan" 2>/dev/null
line_count=$(grep -c '^[^#]' "$scan")
if [ "$line_count" -ne 1 ]; then
    echo "expected exactly one ED25519 host key" >&2
    exit 1
fi
actual=$(ssh-keygen -lf "$scan" -E sha256 | awk 'NR == 1 { print $2 }')
if ! [ "$actual" = "$expected" ]; then
    echo "host key fingerprint mismatch" >&2
    exit 1
fi

staged=$(mktemp "$output.tmp.XXXXXX")
install -o pi3-kvm -g pi3-kvm-planner -m 0600 "$scan" "$staged"
mv -f -- "$staged" "$output"
staged=
