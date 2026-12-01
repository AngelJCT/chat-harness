# Prepended to guest scripts by prepare.py; never run on the host.
set -eu
T59_STAGE=entry
T59_OK=0
diagnostic() {
  # Bound opening/writing the console as well as the write itself.
  timeout -k 1 2 /bin/sh -c 'printf "\n%s\n" "$1" > /dev/hvc0' sh "$1"
}
finish() {
  result=$?
  trap - 0 HUP INT TERM
  set +e
  if [ "$result" -eq 0 ] && [ "$T59_OK" -ne 1 ]; then result=1; fi
  if [ "$result" -ne 0 ]; then
    diagnostic "T59_${T59_KIND}_FAILED stage=$T59_STAGE status=$result"
  fi
  timeout -k 1 4 sync
  sync_status=$?
  if [ "$sync_status" -ne 0 ]; then
    if [ "$result" -eq 0 ]; then result=$sync_status; fi
    diagnostic "T59_${T59_KIND}_FAILED stage=sync status=$sync_status"
  fi
  if [ "$result" -eq 0 ] && [ "$T59_KIND" = PROVISION ]; then
    diagnostic T59_PROVISION_COMPLETE
    result=$?
  fi
  timeout -k 1 4 poweroff
  shutdown_status=$?
  if [ "$shutdown_status" -ne 0 ]; then
    diagnostic "T59_${T59_KIND}_FAILED stage=poweroff status=$shutdown_status"
    if [ "$result" -eq 0 ]; then result=$shutdown_status; fi
  fi
  exit "$result"
}
trap finish 0
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
stage() {
  T59_STAGE=$1
  shift
  /usr/bin/python3 /opt/t59/setup_stage.py "$T59_STAGE" "$@"
}
