#!/usr/bin/env bash
# Remove installed software so ./install.sh can be run again. Data is kept unless --delete-data.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

YES=0
DELDATA=0
for a in "$@"; do
  case "$a" in
    -y) YES=1 ;;
    --delete-data) DELDATA=1 ;;
    *) echo "Usage: ./uninstall.sh [-y] [--delete-data]"; exit 1 ;;
  esac
done

if [ ! -f "$HERE/install.sh" ] || [ ! -f "$HERE/app/app.py" ]; then
  echo "This does not look like the OraRaksha folder. Nothing was removed."
  exit 1
fi

if [ "$YES" = "0" ]; then
  echo "This removes the installed software (env/, run/, install.log)."
  read -r -p "Continue? [y/N] " ans
  case "$ans" in y|Y|yes|YES) ;; *) echo "Cancelled."; exit 0 ;; esac
  if [ -d "$HERE/data" ]; then
    read -r -p "Also DELETE all your data (projects, users, results)? [y/N] " ans2
    case "$ans2" in y|Y|yes|YES) DELDATA=1 ;; *) DELDATA=0 ;; esac
  fi
fi

[ -x "$HERE/stop.sh" ] && "$HERE/stop.sh" --force || true

rm -rf "$HERE/env" "$HERE/run" "$HERE/install.log" "$HERE/app/__pycache__"
if [ "$DELDATA" = "1" ]; then
  rm -rf "$HERE/data"
  echo "Data deleted."
else
  echo "Your data in data/ was kept."
fi

echo "Uninstalled. To install again, run:  ./install.sh"
