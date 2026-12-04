#!/usr/bin/env bash
# Boots an Ubuntu (matching the host release) or Arch VM, builds EFL, Enlightenment and Terminology
# inside it from the host's checked-out sources, logs user "e" into an
# Enlightenment Wayland (DRM/KMS) session on tty1 and runs the UI test suite.
#
# Environment:
#   DISTRO            guest OS: ubuntu or arch (default: host /etc/os-release ID)
#   VM_DIR            state dir (default: .vm for ubuntu, .vm-arch for arch)
#   UBUNTU_CODENAME   Ubuntu guest release (default: host's VERSION_CODENAME)
#   SSH_PORT          host port forwarded to guest SSH (default: 2222)
#   VM_MEMORY/VM_CPUS guest resources (default: 4096 MiB / nproc)
#   REBUILD=1         discard the guest disk and provision from scratch
#   KEEP_VM=1         leave the VM running afterwards (ssh -p $SSH_PORT e@127.0.0.1)
#   GDM=1             boot through GDM, then log into Enlightenment
#   BOOT_TIMEOUT, PROVISION_TIMEOUT, SESSION_TIMEOUT (seconds)
#   SCREEN            guest display size (default: 1280x800)
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TESTS="$ROOT/tests"
SRC_DIR="${SRC_DIR:-$ROOT/sources}"
. /etc/os-release
HOST_ID="${ID:-ubuntu}"
HOST_VERSION_ID="${VERSION_ID:-}"
DISTRO="${DISTRO:-$HOST_ID}"
case "$DISTRO" in
  ubuntu)
    VM_DIR="${VM_DIR:-$ROOT/.vm}"
    UBUNTU_CODENAME="${UBUNTU_CODENAME:-${VERSION_CODENAME:-noble}}"
    IMAGE_BASE_URL="${IMAGE_BASE_URL:-https://cloud-images.ubuntu.com/$UBUNTU_CODENAME/current}"
    IMAGE_NAME="$UBUNTU_CODENAME-server-cloudimg-amd64.img"
    CHECKSUM_URL="$IMAGE_BASE_URL/SHA256SUMS"
    VM_LABEL="$UBUNTU_CODENAME"
    ;;
  arch|archlinux)
    DISTRO=arch
    VM_DIR="${VM_DIR:-$ROOT/.vm-arch}"
    IMAGE_BASE_URL="${IMAGE_BASE_URL:-https://geo.mirror.pkgbuild.com/images/latest}"
    IMAGE_NAME="Arch-Linux-x86_64-cloudimg.qcow2"
    CHECKSUM_URL="$IMAGE_BASE_URL/$IMAGE_NAME.SHA256"
    VM_LABEL="arch"
    ;;
  *)
    echo "Unsupported DISTRO='$DISTRO' (expected ubuntu or arch)" >&2
    exit 2
    ;;
esac
IMAGE="$VM_DIR/$IMAGE_NAME"
DISK="$VM_DIR/enlightenment-test.qcow2"
SEED="$VM_DIR/seed.img"
QMP_SOCK="$VM_DIR/qmp.sock"
PID_FILE="$VM_DIR/qemu.pid"
ARTIFACTS="$VM_DIR/artifacts"
SSH_PORT="${SSH_PORT:-2222}"
VM_MEMORY="${VM_MEMORY:-4096}"
VM_CPUS="${VM_CPUS:-$(nproc)}"
REBUILD="${REBUILD:-0}"
KEEP_VM="${KEEP_VM:-0}"
GDM="${GDM:-0}"
BOOT_TIMEOUT="${BOOT_TIMEOUT:-600}"
PROVISION_TIMEOUT="${PROVISION_TIMEOUT:-5400}"
SESSION_TIMEOUT="${SESSION_TIMEOUT:-180}"
# Also the largest mode the display advertises, so the compositor (which
# picks the largest mode) runs at exactly this size.
export SCREEN="${SCREEN:-1280x800}"

log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
fail() {
  echo "VM Wayland test failed: $*" >&2
  exit 1
}

COMMON_SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
  -o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=15 -o ServerAliveCountMax=4
  -i "$VM_DIR/id_ed25519")
guest() { ssh "${COMMON_SSH_OPTS[@]}" -p "$SSH_PORT" e@127.0.0.1 "$@"; }
to_guest() { scp -q "${COMMON_SSH_OPTS[@]}" -P "$SSH_PORT" "${@:1:$#-1}" "e@127.0.0.1:${!#}"; }

qemu_alive() {
  [[ -s "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null \
    && grep -q qemu "/proc/$(cat "$PID_FILE")/cmdline" 2>/dev/null
}

stop_vm() {
  if qemu_alive; then
    local pid
    pid="$(cat "$PID_FILE")"
    # Shut the guest down cleanly: a hard QEMU quit loses unflushed guest
    # writes and leaves zero-length build outputs behind on the disk image.
    # The session's compositor handles the power key itself, so ask systemd
    # over SSH first and use the ACPI button only as a fallback.
    timeout 20 ssh "${COMMON_SSH_OPTS[@]}" -p "$SSH_PORT" e@127.0.0.1 'sync; sudo systemctl poweroff' 2>/dev/null \
      || python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" powerdown 2>/dev/null || true
    for _ in {1..120}; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
    if kill -0 "$pid" 2>/dev/null; then
      echo "warning: guest did not power off in 60s; forcing QEMU to quit" >&2
      python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" quit 2>/dev/null || kill "$pid" 2>/dev/null || true
      for _ in {1..20}; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$PID_FILE" "$QMP_SOCK"
}

collect_diagnostics() {
  mkdir -p "$ARTIFACTS"
  qemu_alive || return 0
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$ARTIFACTS/failure.ppm" 2>/dev/null \
    && python3 "$TESTS/vm/qmp.py" - png "$ARTIFACTS/failure.ppm" "$ARTIFACTS/failure.png" 2>/dev/null || true
  guest 'cat ~/wayland.log' >"$ARTIFACTS/wayland.log" 2>/dev/null || true
  guest 'cat ~/.e-log.log' >"$ARTIFACTS/e-log.log" 2>/dev/null || true
  guest 'cat ~/.e-crashdump.txt' >"$ARTIFACTS/e-crashdump.txt" 2>/dev/null || true
  guest 'sudo journalctl -b --no-pager -n 300' >"$ARTIFACTS/journal.log" 2>/dev/null || true
  echo "Diagnostics: $ARTIFACTS (serial log: $VM_DIR/serial.log)" >&2
}

cleanup() {
  local status=$?
  trap - EXIT
  if ((status != 0)); then
    collect_diagnostics
  fi
  if [[ "$KEEP_VM" == 1 ]] && qemu_alive; then
    log "VM left running: ssh -i $VM_DIR/id_ed25519 -p $SSH_PORT e@127.0.0.1 (stop: append 'sudo systemctl poweroff' to that command)"
  else
    stop_vm
  fi
  exit "$status"
}

wait_for_ssh() {
  local deadline=$((SECONDS + BOOT_TIMEOUT))
  until guest true 2>/dev/null; do
    qemu_alive || { tail -n 40 "$VM_DIR/serial.log" >&2 || true; fail "QEMU exited during boot"; }
    ((SECONDS < deadline)) || { tail -n 40 "$VM_DIR/serial.log" >&2 || true; fail "guest SSH not available after ${BOOT_TIMEOUT}s"; }
    sleep 3
  done
}

# ---------------------------------------------------------------- preflight
for tool in curl sha256sum qemu-img qemu-system-x86_64 cloud-localds ssh scp ssh-keygen python3 git tar flock; do
  command -v "$tool" >/dev/null || fail "$tool is required (sudo apt install qemu-system-x86 qemu-utils cloud-image-utils openssh-client python3 git)"
done
[[ -r /dev/kvm && -w /dev/kvm ]] || fail "/dev/kvm is not accessible; add yourself to the kvm group"
for project in efl enlightenment terminology; do
  git -C "$SRC_DIR/$project" rev-parse HEAD >/dev/null 2>&1 \
    || fail "$SRC_DIR/$project is not a git checkout; run ./build-enlightenment.sh first"
  [[ "${ALLOW_DIRTY:-0}" == 1 ]] || git -C "$SRC_DIR/$project" diff-index --quiet HEAD -- \
    || fail "$SRC_DIR/$project has uncommitted changes (commit them or set ALLOW_DIRTY=1)"
done

mkdir -p "$VM_DIR" "$ARTIFACTS"
exec 9>"$VM_DIR/.lock"
flock -n 9 || fail "another VM test run holds $VM_DIR/.lock"

if qemu_alive; then
  log "stopping stale VM from a previous run"
  stop_vm
fi
# SO_REUSEADDR like QEMU's hostfwd, so TIME_WAIT leftovers from a previous
# run's SSH connections don't count as "in use".
if python3 -c "import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('127.0.0.1', int(sys.argv[1]))); s.listen()" "$SSH_PORT" 2>/dev/null; then :; else
  fail "TCP port $SSH_PORT is in use; set SSH_PORT"
fi
rm -f "$ARTIFACTS"/*

trap cleanup EXIT

# ------------------------------------------------------------- guest image
if [[ ! -s "$IMAGE" ]]; then
  log "downloading $IMAGE_BASE_URL/$IMAGE_NAME"
  curl --fail --silent --show-error --location --retry 3 --output "$IMAGE.tmp" "$IMAGE_BASE_URL/$IMAGE_NAME"
  mv "$IMAGE.tmp" "$IMAGE"
fi
if [[ ! -s "$IMAGE.sha256-ok" ]]; then
  expected="$(curl --fail --silent --location --retry 3 "$CHECKSUM_URL" | awk -v f="*$IMAGE_NAME" '$2 == f || $2 == substr(f, 2) {print $1}')"
  [[ -n "$expected" ]] || fail "could not obtain checksum for $IMAGE_NAME"
  if [[ "$(sha256sum "$IMAGE" | cut -d' ' -f1)" != "$expected" ]]; then
    rm -f "$IMAGE"
    fail "checksum mismatch for $IMAGE_NAME (deleted; rerun to download again)"
  fi
  echo "$expected" >"$IMAGE.sha256-ok"
fi

[[ "$REBUILD" == 1 ]] && rm -f "$DISK"
if [[ ! -s "$DISK" ]]; then
  qemu-img create -q -f qcow2 -F qcow2 -b "$IMAGE" "$DISK" 40G
fi
[[ -s "$VM_DIR/id_ed25519" ]] || ssh-keygen -q -t ed25519 -N '' -C enlightenment-vm-test -f "$VM_DIR/id_ed25519"

{
  printf '%s\n' '#cloud-config' 'users:' '  - name: e' '    uid: 1000' \
    '    groups: [adm, audio, video, input, render, tty]' \
    '    sudo: ALL=(ALL) NOPASSWD:ALL' '    shell: /bin/bash' '    ssh_authorized_keys:'
  printf '      - %s\n' "$(cat "$VM_DIR/id_ed25519.pub")"
  printf '%s\n' 'ssh_pwauth: false' 'package_update: false' 'package_upgrade: false'
} >"$VM_DIR/user-data"
printf 'instance-id: enlightenment-wayland-test\nlocal-hostname: enlightenment-wayland-test\n' >"$VM_DIR/meta-data"
cloud-localds "$SEED" "$VM_DIR/user-data" "$VM_DIR/meta-data"

# --------------------------------------------------------------------- boot
log "booting $VM_LABEL VM (cpus=$VM_CPUS mem=${VM_MEMORY}M ssh=127.0.0.1:$SSH_PORT)"
rm -f "$VM_DIR/serial.log" "$QMP_SOCK"
qemu-system-x86_64 -name enlightenment-wayland-test \
  -machine q35,accel=kvm -cpu host -smp "$VM_CPUS" -m "$VM_MEMORY" \
  -drive "file=$DISK,if=virtio,format=qcow2" \
  -drive "file=$SEED,if=virtio,format=raw,readonly=on" \
  -vga none -device "bochs-display,xres=${SCREEN%x*},yres=${SCREEN#*x},xmax=${SCREEN%x*},ymax=${SCREEN#*x}" \
  -device virtio-keyboard-pci -device virtio-tablet-pci \
  -display none -serial "file:$VM_DIR/serial.log" \
  -qmp "unix:$QMP_SOCK,server=on,wait=off" \
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$SSH_PORT-:22" \
  -device virtio-net-pci,netdev=net0 \
  -pidfile "$PID_FILE" -daemonize 9>&-
for _ in {1..20}; do qemu_alive && break; sleep 0.5; done
qemu_alive || fail "QEMU did not start"

wait_for_ssh
log "waiting for cloud-init"
cloud_status=0
guest 'cloud-init status --wait >/dev/null' || cloud_status=$?
# 2 = finished with recoverable warnings
((cloud_status == 0 || cloud_status == 2)) || { guest 'cloud-init status --long' >&2 || true; fail "cloud-init failed"; }

if [[ "$DISTRO" == arch ]]; then
  guest_id="$(guest '. /etc/os-release; echo "$ID"')"
  [[ "$guest_id" == arch ]] || fail "expected Arch Linux guest, got $guest_id"
  log "guest Arch Linux ready"
else
  guest_version="$(guest '. /etc/os-release; echo "$VERSION_ID"')"
  if [[ "$HOST_ID" == ubuntu && -n "$HOST_VERSION_ID" && "$UBUNTU_CODENAME" == "${VERSION_CODENAME:-}" ]]; then
    [[ "$guest_version" == "$HOST_VERSION_ID" ]] || fail "guest is Ubuntu $guest_version but host is $HOST_VERSION_ID"
    log "guest Ubuntu $guest_version matches host"
  else
    log "guest Ubuntu $guest_version ready"
  fi
fi

# ---------------------------------------------------------------- provision
for p in efl enlightenment terminology; do
  id="$(git -C "$SRC_DIR/$p" rev-parse HEAD)"
  if [[ "$(guest "cat ~/sources/.$p-id 2>/dev/null" || true)" != "$id" ]]; then
    log "transferring $p ($id)"
    git -C "$SRC_DIR/$p" archive --format=tar.gz --prefix="$p/" -o "$VM_DIR/$p.tar.gz" HEAD
    to_guest "$VM_DIR/$p.tar.gz" "/tmp/$p.tar.gz"
    guest "mkdir -p ~/sources && rm -rf ~/sources/$p && tar -m -C ~/sources -xzf /tmp/$p.tar.gz && rm -f /tmp/$p.tar.gz && printf '%s\n' '$id' >~/sources/.$p-id"
    rm -f "$VM_DIR/$p.tar.gz"
  fi
done
to_guest "$ROOT/build-enlightenment.sh" "$ROOT/sit.sh" "$TESTS/vm/provision.sh" /home/e/
log "provisioning guest (log: $ARTIFACTS/provision.log)"
if ! guest "sudo env GDM_MODE=$GDM timeout $PROVISION_TIMEOUT bash ~/provision.sh" >"$ARTIFACTS/provision.log" 2>&1; then
  tail -n 40 "$ARTIFACTS/provision.log" >&2
  fail "guest provisioning failed"
fi

# --------------------------------------------- reboot into the E session
if [[ "$GDM" == 1 ]]; then
  log "rebooting into GDM"
else
  log "rebooting into the autologin Enlightenment session"
fi
boot_id="$(guest cat /proc/sys/kernel/random/boot_id)"
guest 'sudo systemctl reboot' || true
deadline=$((SECONDS + BOOT_TIMEOUT))
until new_id="$(guest cat /proc/sys/kernel/random/boot_id 2>/dev/null)" && [[ "$new_id" != "$boot_id" ]]; do
  qemu_alive || fail "QEMU exited during reboot"
  ((SECONDS < deadline)) || fail "guest did not come back after reboot"
  sleep 3
done

if [[ "$GDM" == 1 ]]; then
  log "waiting for GDM to start Enlightenment"
  sleep 5
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$ARTIFACTS/gdm-login.ppm"
fi

log "waiting for the Wayland compositor"
deadline=$((SECONDS + SESSION_TIMEOUT))
until guest 'test -S /run/user/1000/wayland-0 && pgrep -u e -x enlightenment >/dev/null' 2>/dev/null; do
  ((SECONDS < deadline)) || { guest 'tail -n 60 ~/wayland.log' >&2 || true; fail "Enlightenment did not create a Wayland socket within ${SESSION_TIMEOUT}s"; }
  sleep 2
done
# Let the desktop finish its startup animation before snapshotting.
prev="$ARTIFACTS/settle-a.ppm" cur="$ARTIFACTS/settle-b.ppm"
python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$prev"
for _ in {1..30}; do
  sleep 2
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$cur"
  if [[ "$(python3 "$TESTS/vm/qmp.py" - diff "$prev" "$cur")" == 0.00* ]] \
    && (($(python3 "$TESTS/vm/qmp.py" - distinct "$cur") > 20)); then
    break
  fi
  mv "$cur" "$prev"
done
rm -f "$prev" "$cur"

if [[ "$GDM" == 1 ]]; then
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$ARTIFACTS/cursor-before.ppm"
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" move 0.2 0.2
  sleep 1
  python3 "$TESTS/vm/qmp.py" "$QMP_SOCK" screendump "$ARTIFACTS/cursor-after.ppm"
  python3 "$TESTS/vm/cursor-test.py" \
    "$ARTIFACTS/cursor-before.ppm" "$ARTIFACTS/cursor-after.ppm" 640 400 24 0.01 \
    || fail "stale hardware cursor remained at the pre-login pointer position"
  log "GDM cursor regression test passed."
  exit 0
fi

# ---------------------------------------------------------------- UI tests
export VM_DIR SSH_PORT QMP_SOCK ARTIFACTS
"$TESTS/wayland-ui-tests.sh" 2>&1 | tee "$ARTIFACTS/ui-test.log"
ui_status=${PIPESTATUS[0]}
((ui_status == 0)) || fail "UI tests failed (see $ARTIFACTS/ui-test.log)"
log "Wayland VM runtime test passed."
