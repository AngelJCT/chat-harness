# Guest-only body; prepare.py prepends lifecycle.sh and its exit trap.
export DEBIAN_FRONTEND=noninteractive
mode=${1:-standard}
case "$mode" in standard|lean) ;; *) exit 2 ;; esac
if [ "$mode" = lean ]; then
  stage apt-timers systemctl disable --now apt-daily.timer apt-daily-upgrade.timer
  stage apt-services systemctl mask --runtime apt-daily.service apt-daily-upgrade.service
  stage apt-idle /usr/bin/python3 /opt/t59/setup_stage.py --wait-apt
  stage temporary-directory mkdir -m 700 -p /var/tmp/t59-provision
  export TMPDIR=/var/tmp/t59-provision
  stage temporary-filesystem /usr/bin/python3 /opt/t59/setup_stage.py --verify-tmp
  set -- -o Acquire::Languages=none
else
  set --
fi
stage apt-update apt-get "$@" update
packages='chromium chromium-sandbox libgl1-mesa-dri libegl-mesa0 libglx-mesa0 mesa-utils xvfb xauth python3 ca-certificates'
if [ "$mode" = lean ]; then
  stage apt-download apt-get "$@" install -y --no-install-recommends --download-only $packages
  stage apt-install apt-get "$@" install -y --no-install-recommends --no-download $packages
  stage apt-clean apt-get clean
  stage temporary-cleanup rm -rf /var/tmp/t59-provision
  unset TMPDIR
else
  stage apt-install apt-get install -y --no-install-recommends $packages
fi
stage preview-user useradd --create-home --shell /bin/sh preview
stage directories mkdir -p /opt/t59 /opt/t59/vendor /var/log/t59
stage directory-modes chmod 755 /opt/t59 /opt/t59/vendor
stage manifest /bin/sh -c 'dpkg-query -W -f="$1" > /opt/t59/packages.tsv' sh '${Package}\t${Version}\t${Architecture}\n'
stage browser-identity /bin/sh -c 'chromium --version > /opt/t59/chromium-version.txt'
stage kernel-identity /bin/sh -c 'uname -a > /opt/t59/kernel.txt'
stage disable-ssh systemctl disable ssh.service || true
stage disable-console systemctl disable serial-getty@hvc0.service || true
stage mask-console systemctl mask serial-getty@hvc0.service || true
stage mask-protocol systemctl mask serial-getty@hvc1.service
stage disable-timers systemctl disable apt-daily.timer apt-daily-upgrade.timer || true
stage disable-cloud-init touch /etc/cloud/cloud-init.disabled
stage enable-experiment systemctl enable t59-experiment.service
T59_OK=1
