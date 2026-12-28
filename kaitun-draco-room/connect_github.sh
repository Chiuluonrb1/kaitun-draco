#!/data/data/com.termux/files/usr/bin/bash
set -eu

REPO="Chiuluonrb1/kaitun-draco"
BRANCH="bridge/kaitun-draco-room"
SOURCE="https://raw.githubusercontent.com/${REPO}/${BRANCH}/kaitun-draco-room/setup_github.py"

if ! command -v python >/dev/null 2>&1; then
  echo "THIEU PYTHON: cai python trong Termux truoc."
  exit 1
fi
if ! command -v curl >/dev/null 2>&1; then
  echo "THIEU CURL: cai curl trong Termux truoc."
  exit 1
fi
if ! command -v termux-clipboard-get >/dev/null 2>&1; then
  echo "THIEU TERMUX:API: can app Termux:API va goi lenh pkg install termux-api."
  exit 1
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT HUP INT TERM

echo "Dang tai bo cai ket noi tu GitHub..."
curl --fail --silent --show-error --location "$SOURCE" --output "$tmp"
echo "Dang doc token tu clipboard, xac minh repo/branch va luu an toan..."
python "$tmp" --replace --clipboard
