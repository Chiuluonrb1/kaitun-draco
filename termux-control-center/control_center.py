#!/usr/bin/env python3
"""HRB Control Center: lightweight, on-demand Termux dashboard.

Standard library only. No daemon, auto-start, model loading, or file mutation.
"""
from __future__ import annotations
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Dict, Optional

HOME = Path.home()
ROOM_DIR = HOME / "kaitun-draco-room"
MODEL_FILE = HOME / "models" / "Qwen3-0.6B-Q4_K_M.gguf"
LLAMA_SERVER = HOME / "llama.cpp" / "build" / "bin" / "llama-server"
USE_COLOR = bool(sys.stdout.isatty()) and os.environ.get("TERM") != "dumb"


def color(value: str, code: str) -> str:
    return f"\033[{code}m{value}\033[0m" if USE_COLOR else value


def title(text: str) -> None:
    print()
    print(color("=" * 44, "35"))
    print(color(text, "1;35"))
    print(color("=" * 44, "35"))


def human_bytes(value: Optional[int]) -> str:
    if value is None:
        return "không rõ"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def read_meminfo() -> Dict[str, int]:
    result: Dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                result[parts[0].rstrip(":")] = int(parts[1]) * 1024
    except (OSError, ValueError):
        pass
    return result


def get_battery() -> Optional[dict]:
    command = shutil.which("termux-battery-status")
    if not command:
        return None
    try:
        result = subprocess.run([command], capture_output=True, text=True,
                                timeout=3, check=False)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data if isinstance(data, dict) else None
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def show_device() -> None:
    title("TỔNG QUAN ĐIỆN THOẠI")
    mem = read_meminfo()
    total = mem.get("MemTotal")
    available = mem.get("MemAvailable")
    swap_total = mem.get("SwapTotal")
    swap_free = mem.get("SwapFree")
    print(f"RAM tổng       : {human_bytes(total)}")
    print(f"RAM khả dụng   : {human_bytes(available)}")
    if total and available is not None:
        used = max(0, total - available)
        print(f"RAM dùng*      : {human_bytes(used)} ({round(used * 100 / total)}%)")
    print(f"Swap tổng      : {human_bytes(swap_total)}")
    if swap_total is not None and swap_free is not None:
        used = max(0, swap_total - swap_free)
        percent = round(used * 100 / swap_total) if swap_total else 0
        print(f"Swap đã dùng   : {human_bytes(used)} ({percent}%)")
    try:
        disk = shutil.disk_usage(HOME)
        print(f"Bộ nhớ trong   : còn {human_bytes(disk.free)} / {human_bytes(disk.total)}")
    except OSError as exc:
        print(f"Bộ nhớ trong   : không đọc được ({exc})")
    battery = get_battery()
    if battery:
        percent = battery.get("percentage")
        status = battery.get("status", "không rõ")
        print(f"Pin            : {percent}% - {status}" if percent is not None else f"Pin: {status}")
    else:
        print("Pin            : chưa có termux-api hoặc không đọc được")
    print()
    print(color("* RAM dùng được ước tính từ RAM tổng trừ RAM khả dụng.", "2"))


def show_projects() -> None:
    title("DỰ ÁN VÀ AI CỤC BỘ")
    checks = [
        ("AI Room", ROOM_DIR / "room.py"),
        ("Module AI offline", ROOM_DIR / "offline_ai.py"),
        ("Cơ sở dữ liệu chat", ROOM_DIR / "data" / "room.sqlite3"),
        ("Model Qwen3", MODEL_FILE),
        ("llama-server", LLAMA_SERVER),
    ]
    for label, path in checks:
        exists = path.exists()
        details = human_bytes(path.stat().st_size) if exists and path.is_file() else (
            "thư mục" if exists else "chưa tìm thấy"
        )
        marker = color("[CÓ]", "32") if exists else color("[THIẾU]", "33")
        print(f"{marker} {label}: {path}")
        print(f"      {details}")
    print()
    print("Chỉ kiểm tra sự tồn tại; không tải model, chạy AI hay sửa dữ liệu.")


def run_room() -> None:
    title("MỞ AI ROOM")
    room_file = ROOM_DIR / "room.py"
    if not room_file.is_file():
        print(f"Không tìm thấy: {room_file}")
        return
    print("Đang mở AI Room. Khi thoát AI Room, menu này sẽ hiện lại.")
    print("Control Center không tự khởi động model offline.")
    try:
        result = subprocess.run([sys.executable, str(room_file)],
                                cwd=str(ROOM_DIR), check=False)
        print(f"\nAI Room đã kết thúc (mã thoát: {result.returncode}).")
    except OSError as exc:
        print(f"Không mở được AI Room: {exc}")


def git_readonly(repo: Path, args: list[str]) -> Optional[str]:
    git = shutil.which("git")
    if not git:
        return None
    try:
        result = subprocess.run([git, "-C", str(repo), *args],
                                capture_output=True, text=True,
                                timeout=4, check=False)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def show_github_status() -> None:
    title("GITHUB / GIT - CHỈ ĐỌC")
    if not shutil.which("git"):
        print("Chưa tìm thấy lệnh git trong PATH.")
        return
    candidates = [HOME / "kaitun-draco", ROOM_DIR, HOME / "kaitun-draco-bridge"]
    found = 0
    for repo in candidates:
        if not (repo / ".git").exists():
            continue
        found += 1
        branch = git_readonly(repo, ["branch", "--show-current"]) or "không rõ"
        status = git_readonly(repo, ["status", "--short"])
        state = "sạch" if status == "" else (status if status is not None else "không đọc được")
        print(f"Repo: {repo}\nNhánh: {branch}\nTrạng thái: {state}\n")
    if not found:
        print("Chưa phát hiện bản clone Git cục bộ ở các thư mục dự án đã biết.")
        print("Không có kết nối GitHub tự động trong mục này.")
    print("Không fetch, pull, push, commit hoặc đọc nội dung token.")


def show_home_files() -> None:
    title("THƯ MỤC HOME")
    try:
        entries = sorted(HOME.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as exc:
        print(f"Không đọc được thư mục Home: {exc}")
        return
    visible = [entry for entry in entries if not entry.name.startswith(".")]
    for entry in visible[:40]:
        print(entry.name + ("/" if entry.is_dir() else ""))
    if len(visible) > 40:
        print(f"... còn {len(visible) - 40} mục khác")
    print("\nChỉ liệt kê; không xóa, di chuyển hoặc đổi tên file.")


def show_tools() -> None:
    title("KIỂM TRA CÔNG CỤ")
    for name in ("python", "git", "curl", "termux-battery-status", "termux-open"):
        location = shutil.which(name)
        print(f"{'[CÓ]' if location else '[THIẾU]'} {name}: {location or 'không có trong PATH'}")
    print(f"[CÓ] Python: {sys.version.split()[0]}")
    print(f"[CÓ] Hệ điều hành: {sys.platform}")



def extract_hrb_firewall_archive(archive_bytes: bytes, workspace: Path) -> int:
    """Extract only hrb-firewall regular files; preserve local secrets and data."""
    root = workspace.resolve()
    count = 0
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            parts = PurePosixPath(member.name).parts
            if ".." in parts or "." in parts or "hrb-firewall" not in parts:
                continue
            index = parts.index("hrb-firewall")
            relative_parts = parts[index + 1:]
            if not relative_parts:
                continue
            if any(part in {".git", ".venv", "node_modules", "dist", "build"} for part in relative_parts):
                continue
            relative = Path(*relative_parts)
            if relative.name == ".env" or relative.suffix in {".db", ".sqlite", ".sqlite3"}:
                continue
            destination = (root / relative).resolve()
            if root not in destination.parents:
                continue
            source = archive.extractfile(member)
            if source is None:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source, destination.open("wb") as output:
                shutil.copyfileobj(source, output)
            count += 1
    return count


def sync_hrb_firewall_source(workspace: Path) -> None:
    """Fetch the public project branch and update only its HRB Firewall subtree."""
    url = "https://codeload.github.com/Chiuluonrb1/kaitun-draco/tar.gz/refs/heads/feature/hrb-control-center"
    request = urllib.request.Request(url, headers={"User-Agent": "HRB-Control-Center"})
    print("Đang tải mã nguồn HRB Firewall từ nhánh feature/hrb-control-center...")
    with urllib.request.urlopen(request, timeout=60) as response:
        archive_bytes = response.read(50 * 1024 * 1024 + 1)
    if len(archive_bytes) > 50 * 1024 * 1024:
        raise RuntimeError("Gói mã nguồn vượt giới hạn 50 MB; đã hủy để bảo vệ bộ nhớ.")
    workspace.mkdir(parents=True, exist_ok=True)
    count = extract_hrb_firewall_archive(archive_bytes, workspace)
    if count == 0:
        raise RuntimeError("Không tìm thấy file HRB Firewall hợp lệ trong gói GitHub.")
    print(f"[THÀNH CÔNG] Đã cập nhật {count} file vào: {workspace}")
    print("Đã giữ nguyên .env, cơ sở dữ liệu và thư mục môi trường ảo.")


def show_hrb_firewall() -> None:
    """Open the HRB Firewall project manager; never starts background services."""
    workspace = HOME / "hrb-firewall"
    title("HRB FIREWALL")
    print("CẤU HÌNH ĐÃ CHỐT: DEEP SCAN • MULTI ADMIN")
    print("Nền tảng: Android + iOS + HRB Private Server")
    print(f"Workspace: {workspace}")
    print()
    while True:
        print("1. Kiểm tra trạng thái dự án")
        print("2. Khởi tạo cấu trúc dự án (không ghi đè file)")
        print("3. Xem kế hoạch và giới hạn nền tảng")
        print("4. Mở thư mục dự án")
        print("5. Tải/cập nhật mã nguồn từ GitHub")
        print("0. Quay lại Control Center")
        try:
            choice = input("\nHRB Firewall > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice == "1":
            title("TRẠNG THÁI HRB FIREWALL")
            paths = [
                ("Android app", workspace / "android"),
                ("iOS app", workspace / "ios"),
                ("Private Server", workspace / "server"),
                ("Admin Dashboard", workspace / "dashboard"),
                ("Tài liệu", workspace / "docs"),
                ("Cấu hình dự án", workspace / "README.md"),
            ]
            for label, path in paths:
                print(f"[{'CÓ' if path.exists() else 'CHƯA CÓ'}] {label}: {path}")
            print("\nChưa có thành phần nào được báo là hoàn thành chỉ dựa trên thư mục.")
        elif choice == "2":
            title("KHỞI TẠO WORKSPACE")
            directories = [
                workspace / "android",
                workspace / "ios",
                workspace / "server",
                workspace / "dashboard",
                workspace / "docs",
            ]
            try:
                for directory in directories:
                    directory.mkdir(parents=True, exist_ok=True)
                readme = workspace / "README.md"
                if not readme.exists():
                    readme.write_text(
                        "# HRB Firewall\\n\\n"
                        "- Antivirus: Deep Scan\\n"
                        "- Admin model: Multi Admin (Owner approval, MFA, RBAC)\\n"
                        "- Platforms: Android, iOS, HRB Private Server\\n"
                        "- Screen sharing: explicit OS consent, visible session, revocable access\\n"
                        "- Android: Kotlin, VPNService, MediaProjection\\n"
                        "- iOS: Swift, Network Extension entitlement, ReplayKit\\n"
                        "- Server: FastAPI, PostgreSQL, Redis, WebRTC\\n\\n"
                        "This is a project workspace, not a completed security product.\\n",
                        encoding="utf-8",
                    )
                print(f"[THÀNH CÔNG] Workspace sẵn sàng: {workspace}")
                print("Không ghi đè file đã tồn tại; không cài daemon hoặc tự chạy nền.")
            except OSError as exc:
                print(f"[LỖI] Không tạo được workspace: {exc}")
        elif choice == "3":
            title("KẾ HOẠCH HRB FIREWALL")
            print("ANDROID : Kotlin | VPNService | Deep Scan APK/tệp được cấp quyền | MediaProjection")
            print("iOS     : Swift | Network Extension khi được Apple cấp entitlement | ReplayKit")
            print("SERVER  : FastAPI | PostgreSQL | Redis | xác thực thiết bị | MFA/RBAC | audit log")
            print("DASHBOARD: React/TypeScript | thiết bị | cảnh báo | firewall | phiên chia sẻ")
            print()
            print("BẮT BUỘC: người dùng tự cấp quyền chia sẻ màn hình qua hệ điều hành.")
            print("Không quét toàn bộ sandbox ứng dụng iOS; không có antivirus nào bảo đảm 100%.")
            print("Mục này quản lý workspace; chưa tự cài APK, cấp quyền iOS hay triển khai VPS.")
        elif choice == "5":
            title("ĐỒNG BỘ MÃ NGUỒN HRB FIREWALL")
            print("Chỉ cập nhật thư mục hrb-firewall; không tải model AI hoặc sửa AI Room.")
            print("Các file .env, database và môi trường ảo cục bộ được giữ nguyên.")
            try:
                sync_hrb_firewall_source(workspace)
            except Exception as exc:
                print(f"[LỖI] Đồng bộ thất bại: {type(exc).__name__}: {exc}")
        elif choice == "4":
            if not workspace.exists():
                print(f"Chưa có thư mục. Chọn mục 2 để khởi tạo: {workspace}")
            else:
                opener = shutil.which("termux-open")
                if opener:
                    try:
                        subprocess.Popen([opener, str(workspace)])
                        print("Đã yêu cầu Termux mở thư mục HRB Firewall.")
                    except OSError as exc:
                        print(f"Không mở được thư mục: {exc}")
                else:
                    print(f"Đường dẫn thư mục: {workspace}")
        else:
            print("Lựa chọn không hợp lệ.")


def wait_key() -> None:
    try:
        input("\nNhấn Enter để quay lại...")
    except (EOFError, KeyboardInterrupt):
        pass


def main() -> int:
    actions = {"1": show_device, "2": show_projects, "3": run_room,
               "4": show_github_status, "5": show_home_files, "6": show_tools, "7": show_hrb_firewall}
    while True:
        print()
        print(color("╔══════════════════════════════════════╗", "35"))
        print(color("║          HRB CONTROL CENTER          ║", "1;35"))
        print(color("║       TERMUX • NHẸ • THEO NHU CẦU    ║", "35"))
        print(color("╚══════════════════════════════════════╝", "35"))
        print("1. Tổng quan điện thoại (RAM / Swap / bộ nhớ / pin)")
        print("2. Kiểm tra dự án và AI offline")
        print("3. Mở AI Room")
        print("4. Kiểm tra GitHub/Git cục bộ (chỉ đọc)")
        print("5. Xem thư mục Home")
        print("6. Kiểm tra công cụ Termux")
        print("7. HRB Firewall (Deep Scan / Multi Admin / Android / iOS / Server)")
        print("0. Thoát")
        try:
            choice = input("\nChọn chức năng: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nĐã thoát.")
            return 0
        if choice == "0":
            print("Đã thoát HRB Control Center.")
            return 0
        action = actions.get(choice)
        if action is None:
            print("Lựa chọn không hợp lệ.")
            continue
        try:
            action()
        except KeyboardInterrupt:
            print("\nĐã hủy thao tác.")
        except Exception as exc:
            print(f"\nChức năng gặp lỗi: {type(exc).__name__}: {exc}")
        wait_key()


if __name__ == "__main__":
    raise SystemExit(main())
