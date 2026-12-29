#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

MODEL_NAME="Qwen3-0.6B-Q4_K_M.gguf"
REMOTE_MODEL_NAME="Qwen_Qwen3-0.6B-Q4_K_M.gguf"
MODEL_SHA256="9acfc1e001311f34b4252001b626f2e466d592a42065f66571bff3790d4e1b14"
MODEL_DIR="$HOME/models"
MODEL_PATH="$MODEL_DIR/$MODEL_NAME"
LLAMA_DIR="$HOME/llama.cpp"
BUILD_DIR="$LLAMA_DIR/build"
SERVER_BIN="$BUILD_DIR/bin/llama-server"
MODEL_URL="https://huggingface.co/SandLogicTechnologies/Qwen3-GGUF/resolve/main/$REMOTE_MODEL_NAME"

fail() {
    printf '\nLOI: %s\n' "$*" >&2
    exit 1
}

command -v pkg >/dev/null 2>&1 || fail "Script nay chi chay trong Termux."
case "$(uname -m)" in
    aarch64|arm64) ;;
    *) fail "Can Android ARM64 (aarch64). Kien truc hien tai: $(uname -m)" ;;
esac

printf '=== CAI AI OFFLINE CHO KAITUN DRACO ===\n'
printf 'Model nhe Qwen3 0.6B Q4_K_M, dung luong khoang 484 MB.\n'
printf 'Tat ca suy luan offline chay tren may, khong goi API tinh phi.\n\n'

pkg update -y
pkg install -y git cmake clang make libandroid-spawn curl coreutils
command -v sha256sum >/dev/null 2>&1 || fail "Thieu sha256sum; khong the xac minh model."

if [ ! -d "$LLAMA_DIR/.git" ]; then
    git clone --depth 1 https://github.com/ggml-org/llama.cpp "$LLAMA_DIR"
else
    git -C "$LLAMA_DIR" pull --ff-only
fi

cmake -S "$LLAMA_DIR" -B "$BUILD_DIR" \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_OPENMP=OFF \
    -DLLAMA_BUILD_SERVER=ON \
    -DLLAMA_BUILD_TESTS=OFF \
    -DLLAMA_BUILD_EXAMPLES=ON
cmake --build "$BUILD_DIR" --target llama-server -j2

[ -x "$SERVER_BIN" ] || fail "Khong tim thay llama-server sau khi build: $SERVER_BIN"

mkdir -p "$MODEL_DIR"
tmp=""
cleanup_download() {
    [ -z "$tmp" ] || rm -f "$tmp"
}
trap cleanup_download EXIT

if [ ! -f "$MODEL_PATH" ] || ! printf '%s  %s\n' "$MODEL_SHA256" "$MODEL_PATH" | sha256sum -c - >/dev/null 2>&1; then
    tmp="$MODEL_PATH.download"
    rm -f "$tmp"
    curl --fail --location --retry 3 --retry-delay 2 --output "$tmp" "$MODEL_URL"
    size="$(wc -c < "$tmp")"
    [ "$size" -ge 400000000 ] && [ "$size" -le 600000000 ] || {
        rm -f "$tmp"
        fail "Dung luong model khong hop le ($size bytes); da huy file tai loi."
    }
    printf '%s  %s\n' "$MODEL_SHA256" "$tmp" | sha256sum -c - >/dev/null || {
        rm -f "$tmp"
        fail "SHA256 khong khop; da huy file tai ve."
    }
    mv "$tmp" "$MODEL_PATH"
    tmp=""
fi

printf '\nCAI DAT HOAN TAT.\n'
printf 'Server: %s\n' "$SERVER_BIN"
printf 'Model:  %s\n' "$MODEL_PATH"
printf 'Khi chay AI Room, he thong se tu khoi dong llama-server khi can offline.\n'
printf 'Giu it nhat 1.5 GB dung luong trong trong bo nho may.\n'
