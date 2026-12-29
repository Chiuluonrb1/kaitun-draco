#!/usr/bin/env bash
set -eo pipefail
REPO="Chiuluonrb1/kaitun-draco"
BRANCH="feature/hrb-control-center"
SCRIPT_URL="https://raw.githubusercontent.com/$REPO/$BRANCH/termux-control-center/control_center.py"

if [ -z "$PREFIX" ]; then
    echo "[THAT BAI] Khong tim thay PREFIX cua Termux."
    echo "Hay chay lenh nay truc tiep trong ung dung Termux."
    exit 1
fi
command -v curl >/dev/null 2>&1 || { echo "[THAT BAI] Thieu curl."; exit 1; }
command -v python >/dev/null 2>&1 || { echo "[THAT BAI] Thieu Python."; exit 1; }

DEST="$PREFIX/bin/hrb-center"
TMP="$(mktemp)"
NEW="$DEST.new"
cleanup() { rm -f "$TMP" "$NEW"; }
trap cleanup EXIT

echo "Dang tai HRB Control Center..."
curl -fsSL "$SCRIPT_URL" -o "$TMP"
python -c 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); compile(p.read_text(encoding="utf-8"), str(p), "exec")' "$TMP"

mkdir -p "$PREFIX/bin"
cp "$TMP" "$NEW"
chmod 700 "$NEW"
if [ -f "$DEST" ]; then
    BACKUP="$DEST.bak.$(date +%Y%m%d-%H%M%S)-$$"
    cp "$DEST" "$BACKUP"
    echo "Da sao luu ban cu: $BACKUP"
fi
mv "$NEW" "$DEST"
echo "[THANH CONG] Da cai HRB Control Center."
echo "Mo bang lenh: hrb-center"
echo "Khong tu them lenh vao .bash_profile va khong chay nen."
