# Guest-only body; prepare.py prepends lifecycle.sh and its exit trap.
# UNVERIFIED: /dev/vdb and the dedicated /dev/hvc1 need live qualification.
stage seed-directory mkdir -p /run/t59-seed
stage seed-mount mount -t iso9660 -o ro,nosuid,nodev /dev/vdb /run/t59-seed
T59_STAGE=seed-mode
test "$(cat /run/t59-seed/mode.txt)" = experiment
T59_STAGE=network-guard
test "$(ls /sys/class/net)" = lo
T59_STAGE=protocol-device
test -c /dev/hvc1
T59_STAGE=guest-driver
/usr/bin/python3 /run/t59-seed/guest.py --inside-t59-guest
T59_OK=1
