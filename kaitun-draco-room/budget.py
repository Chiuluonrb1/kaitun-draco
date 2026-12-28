import math
import sqlite3
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from datetime import datetime


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "room.sqlite3"

DEFAULT_BUDGET_VND = 85_000
MONEY_QUANTUM = Decimal("0.000001")


def _now():
    return datetime.now().astimezone().isoformat()


def _decimal(value, name):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{name} không hợp lệ")

    if not result.is_finite():
        raise ValueError(f"{name} phải là số hữu hạn")

    return result


def _tokens(value, name):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} phải là số nguyên")

    if value < 0 or value > 10_000_000:
        raise ValueError(f"{name} nằm ngoài giới hạn cho phép")

    return value


def _provider_model(provider, model):
    provider = str(provider).strip().lower()
    model = str(model).strip()

    if not provider or not model:
        raise ValueError("Provider và model không được để trống")

    if len(provider) > 64 or len(model) > 128:
        raise ValueError("Tên provider hoặc model quá dài")

    return provider, model


class ClosingConnection(sqlite3.Connection):
    """Commit/rollback on context exit, then always close the SQLite handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect():
    conn = sqlite3.connect(
        DB_PATH, timeout=30, factory=ClosingConnection
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def current_month():
    return datetime.now().astimezone().strftime("%Y-%m")


def _columns(conn, table):
    return {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table})")
    }


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS budget_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                monthly_limit_vnd INTEGER NOT NULL
            )
        """)

        settings_columns = _columns(conn, "budget_settings")
        if "monthly_limit_vnd" not in settings_columns:
            conn.execute(
                "ALTER TABLE budget_settings ADD COLUMN "
                "monthly_limit_vnd INTEGER NOT NULL DEFAULT 85000"
            )
            settings_columns = _columns(conn, "budget_settings")
            if "internal_limit_vnd" in settings_columns:
                conn.execute("""
                    UPDATE budget_settings
                    SET monthly_limit_vnd =
                        MIN(85000, MAX(1, COALESCE(internal_limit_vnd, 85000)))
                """)
        elif "internal_limit_vnd" in settings_columns:
            conn.execute("""
                UPDATE budget_settings
                SET monthly_limit_vnd =
                    MIN(85000, MAX(1, monthly_limit_vnd),
                        MAX(1, COALESCE(internal_limit_vnd, 85000)))
            """)

        conn.execute("""
            INSERT OR IGNORE INTO budget_settings
            (id, monthly_limit_vnd)
            VALUES (1, ?)
        """, (DEFAULT_BUDGET_VND,))

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_prices (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_usd_per_million REAL NOT NULL,
                output_usd_per_million REAL NOT NULL,
                usd_to_vnd REAL NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (provider, model)
            )
        """)
        price_columns = _columns(conn, "api_prices")
        if "updated_at" not in price_columns:
            conn.execute("ALTER TABLE api_prices ADD COLUMN updated_at TEXT")
            if "verified_at" in price_columns:
                conn.execute("""
                    UPDATE api_prices SET updated_at = verified_at
                    WHERE updated_at IS NULL
                """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_vnd REAL NOT NULL,
                month TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_reservations (
                reservation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                reserved_vnd REAL NOT NULL,
                month TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        # Migration cộng thêm, không xóa hoặc thay bảng cũ.
        existing = _columns(conn, "api_reservations")

        additions = {
            "input_price_snapshot": "REAL",
            "output_price_snapshot": "REAL",
            "exchange_rate_snapshot": "REAL",
            "state": "TEXT NOT NULL DEFAULT 'reserved'",
        }

        for name, definition in additions.items():
            if name not in existing:
                conn.execute(
                    f"ALTER TABLE api_reservations "
                    f"ADD COLUMN {name} {definition}"
                )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_call_ledger (
                reservation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                state TEXT NOT NULL,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cost_vnd REAL,
                updated_at TEXT NOT NULL
            )
        """)

        # Phiếu còn ở trạng thái submitted sau khi ứng dụng khởi động lại
        # phải được giữ tiền và đánh dấu unknown, không tự giải phóng.
        conn.execute("""
            UPDATE api_reservations
            SET state = 'unknown'
            WHERE state = 'submitted'
        """)
        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'unknown', updated_at = ?
            WHERE state = 'submitted'
        """, (_now(),))

        # Lưu trạng thái ban đầu cho các phiếu cũ.
        rows = conn.execute("""
            SELECT * FROM api_reservations
        """).fetchall()

        for row in rows:
            price = conn.execute("""
                SELECT input_usd_per_million,
                       output_usd_per_million,
                       usd_to_vnd
                FROM api_prices
                WHERE provider = ? AND model = ?
            """, (row["provider"], row["model"])).fetchone()

            if price is not None:
                conn.execute("""
                    UPDATE api_reservations
                    SET input_price_snapshot =
                            COALESCE(input_price_snapshot, ?),
                        output_price_snapshot =
                            COALESCE(output_price_snapshot, ?),
                        exchange_rate_snapshot =
                            COALESCE(exchange_rate_snapshot, ?)
                    WHERE reservation_id = ?
                """, (
                    price["input_usd_per_million"],
                    price["output_usd_per_million"],
                    price["usd_to_vnd"],
                    row["reservation_id"],
                ))

            conn.execute("""
                INSERT OR IGNORE INTO api_call_ledger
                (reservation_id, provider, model, state, updated_at)
                VALUES (?, ?, ?, ?, ?)
            """, (
                row["reservation_id"],
                row["provider"],
                row["model"],
                row["state"] or "reserved",
                _now(),
            ))


def get_limit():
    with connect() as conn:
        row = conn.execute("""
            SELECT monthly_limit_vnd
            FROM budget_settings WHERE id = 1
        """).fetchone()

    if row is None:
        raise RuntimeError("Chưa khởi tạo ngân sách")

    return int(row["monthly_limit_vnd"])


def set_limit(amount):
    if isinstance(amount, bool):
        raise ValueError("Ngân sách không hợp lệ")

    try:
        amount = int(amount)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Ngân sách phải là số nguyên")

    if amount < 1 or amount > 85_000:
        raise ValueError("Hạn mức sử dụng tối đa là 85.000đ; 15.000đ còn lại được giữ dự phòng.")

    with connect() as conn:
        conn.execute("""
            UPDATE budget_settings
            SET monthly_limit_vnd = ?
            WHERE id = 1
        """, (amount,))


def configure_price(
    provider,
    model,
    input_usd_per_million,
    output_usd_per_million,
    usd_to_vnd,
):
    provider, model = _provider_model(provider, model)

    input_price = _decimal(
        input_usd_per_million, "Giá input"
    )
    output_price = _decimal(
        output_usd_per_million, "Giá output"
    )
    exchange_rate = _decimal(usd_to_vnd, "Tỷ giá")

    if input_price < 0 or output_price < 0:
        raise ValueError("Giá không được âm")

    if exchange_rate <= 0:
        raise ValueError("Tỷ giá phải lớn hơn 0")

    columns_conn = connect()
    try:
        columns = _columns(columns_conn, "api_prices")
        names = [
            "provider", "model", "input_usd_per_million",
            "output_usd_per_million", "usd_to_vnd"
        ]
        values = [
            provider, model, float(input_price),
            float(output_price), float(exchange_rate)
        ]
        if "updated_at" in columns:
            names.append("updated_at")
            values.append(_now())
        if "verified_at" in columns:
            names.append("verified_at")
            values.append(_now())
        updates = [
            "input_usd_per_million = excluded.input_usd_per_million",
            "output_usd_per_million = excluded.output_usd_per_million",
            "usd_to_vnd = excluded.usd_to_vnd",
        ]
        if "updated_at" in columns:
            updates.append("updated_at = excluded.updated_at")
        if "verified_at" in columns:
            updates.append("verified_at = excluded.verified_at")
        sql = (
            "INSERT INTO api_prices (" + ", ".join(names) + ") "
            "VALUES (" + ", ".join("?" for _ in names) + ") "
            "ON CONFLICT(provider, model) DO UPDATE SET "
            + ", ".join(updates)
        )
        columns_conn.execute(sql, values)
        columns_conn.commit()
    finally:
        columns_conn.close()


def _cost_from_prices(
    input_price,
    output_price,
    exchange_rate,
    input_tokens,
    output_tokens,
):
    input_cost = (
        Decimal(str(input_price))
        * Decimal(input_tokens)
        / Decimal(1_000_000)
    )

    output_cost = (
        Decimal(str(output_price))
        * Decimal(output_tokens)
        / Decimal(1_000_000)
    )

    total = (input_cost + output_cost) * Decimal(
        str(exchange_rate)
    )

    return total.quantize(
        MONEY_QUANTUM,
        rounding=ROUND_HALF_UP,
    )


def calculate_cost(provider, model, input_tokens, output_tokens):
    provider, model = _provider_model(provider, model)
    input_tokens = _tokens(input_tokens, "Input tokens")
    output_tokens = _tokens(output_tokens, "Output tokens")

    with connect() as conn:
        row = conn.execute("""
            SELECT input_usd_per_million,
                   output_usd_per_million,
                   usd_to_vnd
            FROM api_prices
            WHERE provider = ? AND model = ?
        """, (provider, model)).fetchone()

    if row is None:
        raise RuntimeError(
            "CHUA CO BANG GIA DA XAC MINH. TU CHOI GOI API."
        )

    return float(_cost_from_prices(
        row["input_usd_per_million"],
        row["output_usd_per_million"],
        row["usd_to_vnd"],
        input_tokens,
        output_tokens,
    ))


def reserve_call(
    provider,
    model,
    max_input_tokens,
    max_output_tokens,
):
    provider, model = _provider_model(provider, model)
    max_input_tokens = _tokens(
        max_input_tokens, "Input token limit"
    )
    max_output_tokens = _tokens(
        max_output_tokens, "Output token limit"
    )

    reservation_id = str(uuid.uuid4())
    month = current_month()

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        price = conn.execute("""
            SELECT input_usd_per_million,
                   output_usd_per_million,
                   usd_to_vnd
            FROM api_prices
            WHERE provider = ? AND model = ?
        """, (provider, model)).fetchone()

        if price is None:
            raise RuntimeError(
                "CHUA CO BANG GIA DA XAC MINH. TU CHOI GOI API."
            )

        reserve = _cost_from_prices(
            price["input_usd_per_million"],
            price["output_usd_per_million"],
            price["usd_to_vnd"],
            max_input_tokens,
            max_output_tokens,
        )

        limit_row = conn.execute("""
            SELECT monthly_limit_vnd
            FROM budget_settings WHERE id = 1
        """).fetchone()

        spent = Decimal(str(conn.execute("""
            SELECT COALESCE(SUM(cost_vnd), 0)
            FROM api_usage WHERE month = ?
        """, (month,)).fetchone()[0]))

        reserved = Decimal(str(conn.execute("""
            SELECT COALESCE(SUM(reserved_vnd), 0)
            FROM api_reservations WHERE month = ?
        """, (month,)).fetchone()[0]))

        limit_vnd = Decimal(
            str(limit_row["monthly_limit_vnd"])
        )

        if spent + reserved + reserve > limit_vnd:
            raise RuntimeError(
                "VUOT NGAN SACH. TU CHOI GOI API."
            )

        reservation_columns = _columns(conn, "api_reservations")
        reservation_values = {
            "reservation_id": reservation_id,
            "provider": provider,
            "model": model,
            "reserved_vnd": float(reserve),
            "month": month,
            "created_at": _now(),
            "input_price_snapshot": price["input_usd_per_million"],
            "output_price_snapshot": price["output_usd_per_million"],
            "exchange_rate_snapshot": price["usd_to_vnd"],
            "state": "reserved",
            "estimated_input_tokens": max_input_tokens,
            "estimated_output_tokens": max_output_tokens,
        }
        reservation_names = [
            name for name in reservation_values
            if name in reservation_columns
        ]
        conn.execute(
            "INSERT INTO api_reservations (" +
            ", ".join(reservation_names) + ") VALUES (" +
            ", ".join("?" for _ in reservation_names) + ")",
            [reservation_values[name] for name in reservation_names],
        )

        conn.execute("""
            INSERT INTO api_call_ledger (
                reservation_id, provider, model,
                state, updated_at
            )
            VALUES (?, ?, ?, 'reserved', ?)
        """, (reservation_id, provider, model, _now()))

    return reservation_id


def mark_submitted(reservation_id):
    """Gọi ngay trước khi gửi yêu cầu tới nhà cung cấp."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            UPDATE api_reservations
            SET state = 'submitted'
            WHERE reservation_id = ? AND state = 'reserved'
        """, (reservation_id,))

        if cursor.rowcount != 1:
            raise RuntimeError(
                "Không thể chuyển phiếu sang trạng thái submitted"
            )

        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'submitted', updated_at = ?
            WHERE reservation_id = ?
        """, (_now(), reservation_id))


def mark_unknown(reservation_id):
    """Giữ dự trù khi không xác định được API đã xử lý hay chưa."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            UPDATE api_reservations
            SET state = 'unknown'
            WHERE reservation_id = ? AND state = 'submitted'
        """, (reservation_id,))

        if cursor.rowcount != 1:
            raise RuntimeError(
                "Không thể chuyển phiếu sang trạng thái unknown"
            )

        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'unknown', updated_at = ?
            WHERE reservation_id = ?
        """, (_now(), reservation_id))


def settle_call(reservation_id, input_tokens, output_tokens):
    input_tokens = _tokens(input_tokens, "Input tokens")
    output_tokens = _tokens(output_tokens, "Output tokens")

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        reservation = conn.execute("""
            SELECT * FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,)).fetchone()

        if reservation is None:
            previous = conn.execute("""
                SELECT state, cost_vnd
                FROM api_call_ledger
                WHERE reservation_id = ?
            """, (reservation_id,)).fetchone()

            if previous is not None and previous["state"] == "settled":
                return float(previous["cost_vnd"])

            raise RuntimeError("Không tìm thấy phiếu dự trù")

        if reservation["state"] not in ("submitted", "unknown"):
            raise RuntimeError(
                "Phiếu chưa được đánh dấu đã gửi API"
            )

        if (
            reservation["input_price_snapshot"] is None
            or reservation["output_price_snapshot"] is None
            or reservation["exchange_rate_snapshot"] is None
        ):
            raise RuntimeError(
                "Phiếu cũ thiếu bản chụp giá. Cần kiểm tra thủ công."
            )

        cost = _cost_from_prices(
            reservation["input_price_snapshot"],
            reservation["output_price_snapshot"],
            reservation["exchange_rate_snapshot"],
            input_tokens,
            output_tokens,
        )

        usage_columns = _columns(conn, "api_usage")
        usage_values = {
            "reservation_id": reservation_id,
            "provider": reservation["provider"],
            "model": reservation["model"],
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_vnd": float(cost),
            "month": reservation["month"],
            "created_at": _now(),
            "reserved_vnd": float(reservation["reserved_vnd"]),
            "over_reservation": int(cost > Decimal(str(reservation["reserved_vnd"]))),
        }
        usage_names = [name for name in usage_values if name in usage_columns]
        conn.execute(
            "INSERT INTO api_usage (" + ", ".join(usage_names) +
            ") VALUES (" + ", ".join("?" for _ in usage_names) + ")",
            [usage_values[name] for name in usage_names],
        )

        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'settled',
                input_tokens = ?,
                output_tokens = ?,
                cost_vnd = ?,
                updated_at = ?
            WHERE reservation_id = ?
        """, (
            input_tokens,
            output_tokens,
            float(cost),
            _now(),
            reservation_id,
        ))

        conn.execute("""
            DELETE FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,))

    # Ghi nhận chi phí thực tế dù vượt dự trù; reserve_call() sẽ chặn
    # các lượt tiếp theo nếu tổng chi phí + khoản đang giữ đã vượt hạn mức.
    return float(cost)


def cancel_reservation(reservation_id):
    """Chỉ hủy phiếu khi chắc chắn yêu cầu chưa được gửi."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute("""
            SELECT state FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,)).fetchone()

        if row is None:
            return False

        if row["state"] != "reserved":
            raise RuntimeError(
                "Không thể hủy phiếu đã gửi hoặc chưa rõ kết quả API"
            )

        conn.execute("""
            DELETE FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,))

        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'cancelled', updated_at = ?
            WHERE reservation_id = ?
        """, (_now(), reservation_id))

    return True


def release_rejected_call(reservation_id, http_status):
    """Release a reservation only for an explicit provider-side HTTP rejection."""
    if isinstance(http_status, bool) or not isinstance(http_status, int):
        raise ValueError("HTTP status không hợp lệ")
    if http_status not in (400, 401, 403, 404, 413, 422, 429):
        raise ValueError("Chỉ được giải phóng khi nhà cung cấp trả lỗi từ chối rõ ràng")

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""
            SELECT state FROM api_reservations WHERE reservation_id = ?
        """, (reservation_id,)).fetchone()
        if row is None:
            return False
        if row["state"] not in ("submitted", "unknown"):
            raise RuntimeError("Phiếu không ở trạng thái có thể giải phóng")
        conn.execute("""
            DELETE FROM api_reservations WHERE reservation_id = ?
        """, (reservation_id,))
        conn.execute("""
            UPDATE api_call_ledger
            SET state = 'rejected', updated_at = ?
            WHERE reservation_id = ?
        """, (_now(), reservation_id))
    return True


def get_status():
    month = current_month()

    with connect() as conn:
        spent = conn.execute("""
            SELECT COALESCE(SUM(cost_vnd), 0)
            FROM api_usage WHERE month = ?
        """, (month,)).fetchone()[0]

        reserved = conn.execute("""
            SELECT COALESCE(SUM(reserved_vnd), 0)
            FROM api_reservations WHERE month = ?
        """, (month,)).fetchone()[0]

        unknown = conn.execute("""
            SELECT COUNT(*)
            FROM api_reservations
            WHERE month = ? AND state = 'unknown'
        """, (month,)).fetchone()[0]

    limit_vnd = get_limit()
    spent = float(spent)
    reserved = float(reserved)
    remaining = limit_vnd - spent - reserved

    return {
        "month": month,
        "limit_vnd": limit_vnd,
        "spent_vnd": round(spent, 2),
        "reserved_vnd": round(reserved, 2),
        "remaining_vnd": round(max(0, remaining), 2),
        "over_budget": remaining < 0,
        "unknown_reservations": int(unknown),
    }


initialize()
