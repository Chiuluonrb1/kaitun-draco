from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

# =========================================================
# KAITUN DRACO AI ROOM - BUDGET MANAGER V2
# Khong goi API. Khong nap tien. Khong tu dong gia han.
# =========================================================

ROOM_DIR = Path.home() / "kaitun-draco-room"
DB_PATH = Path(
    os.environ.get(
        "KDR_ROOM_DB",
        str(ROOM_DIR / "data" / "room.sqlite3")
    )
)

TOTAL_BUDGET_VND = 100_000
SAFETY_RESERVE_VND = 15_000
INTERNAL_LIMIT_VND = TOTAL_BUDGET_VND - SAFETY_RESERVE_VND

# Ty gia du phong de tinh ngan sach.
# Day KHONG phai bao gia ty gia truc tiep.
DEFAULT_USD_TO_VND = 27_000

WARNING_70 = 0.70
WARNING_90 = 0.90


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _month() -> str:
    return datetime.now().strftime("%Y-%m")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(DB_PATH),
        timeout=30,
        isolation_level=None
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def initialize() -> None:
    with _connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS budget_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                total_limit_vnd REAL NOT NULL,
                internal_limit_vnd REAL NOT NULL,
                safety_reserve_vnd REAL NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_prices (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_usd_per_million REAL NOT NULL,
                output_usd_per_million REAL NOT NULL,
                usd_to_vnd REAL NOT NULL,
                verified_at TEXT NOT NULL,
                PRIMARY KEY (provider, model)
            );

            CREATE TABLE IF NOT EXISTS api_reservations (
                reservation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                month TEXT NOT NULL,
                estimated_input_tokens INTEGER NOT NULL,
                estimated_output_tokens INTEGER NOT NULL,
                reserved_vnd REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reservation_id TEXT NOT NULL UNIQUE,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                month TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_vnd REAL NOT NULL,
                reserved_vnd REAL NOT NULL,
                over_reservation INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_usage_month
            ON api_usage(month);

            CREATE INDEX IF NOT EXISTS idx_usage_provider_month
            ON api_usage(provider, month);
        """)

        conn.execute("""
            INSERT OR IGNORE INTO budget_settings
            (id, total_limit_vnd, internal_limit_vnd,
             safety_reserve_vnd, updated_at)
            VALUES (1, ?, ?, ?, ?)
        """, (
            TOTAL_BUDGET_VND,
            INTERNAL_LIMIT_VND,
            SAFETY_RESERVE_VND,
            _now()
        ))


def configure_price(
    provider: str,
    model: str,
    input_usd_per_million: float,
    output_usd_per_million: float,
    usd_to_vnd: float = DEFAULT_USD_TO_VND
) -> None:
    if not provider.strip() or not model.strip():
        raise ValueError("Provider/model khong duoc de trong.")

    values = (
        input_usd_per_million,
        output_usd_per_million,
        usd_to_vnd
    )

    if any(float(x) < 0 for x in values):
        raise ValueError("Gia tien khong duoc am.")

    if usd_to_vnd <= 0:
        raise ValueError("Ty gia phai lon hon 0.")

    with _connect() as conn:
        conn.execute("""
            INSERT INTO api_prices
            (provider, model, input_usd_per_million,
             output_usd_per_million, usd_to_vnd, verified_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider, model) DO UPDATE SET
                input_usd_per_million = excluded.input_usd_per_million,
                output_usd_per_million = excluded.output_usd_per_million,
                usd_to_vnd = excluded.usd_to_vnd,
                verified_at = excluded.verified_at
        """, (
            provider.lower(),
            model,
            float(input_usd_per_million),
            float(output_usd_per_million),
            float(usd_to_vnd),
            _now()
        ))


def _get_price(
    conn: sqlite3.Connection,
    provider: str,
    model: str
) -> sqlite3.Row:
    row = conn.execute("""
        SELECT * FROM api_prices
        WHERE provider = ? AND model = ?
    """, (provider.lower(), model)).fetchone()

    if row is None:
        raise RuntimeError(
            f"CHUA CO BANG GIA DA CAU HINH: "
            f"{provider}/{model}. TU CHOI GOI API."
        )

    return row


def _cost_from_price(
    price: sqlite3.Row,
    input_tokens: int,
    output_tokens: int
) -> float:
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("So token khong duoc am.")

    input_usd = (
        input_tokens * price["input_usd_per_million"] / 1_000_000
    )
    output_usd = (
        output_tokens * price["output_usd_per_million"] / 1_000_000
    )

    return (input_usd + output_usd) * price["usd_to_vnd"]


def calculate_cost(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int
) -> float:
    with _connect() as conn:
        price = _get_price(conn, provider, model)
        return _cost_from_price(
            price,
            int(input_tokens),
            int(output_tokens)
        )


def _month_totals(conn: sqlite3.Connection, month: str) -> dict:
    spent = conn.execute("""
        SELECT COALESCE(SUM(cost_vnd), 0)
        FROM api_usage WHERE month = ?
    """, (month,)).fetchone()[0]

    # Tinh ca reservation cu chua duoc ket thuc.
    # Khong tu dong xoa reservation khi qua thang.
    reserved = conn.execute("""
        SELECT COALESCE(SUM(reserved_vnd), 0)
        FROM api_reservations
    """).fetchone()[0]

    return {
        "spent_vnd": float(spent),
        "reserved_vnd": float(reserved)
    }


def reserve_call(
    provider: str,
    model: str,
    input_tokens: int,
    max_output_tokens: int
) -> dict[str, Any]:
    input_tokens = int(input_tokens)
    max_output_tokens = int(max_output_tokens)

    if input_tokens < 0 or max_output_tokens < 0:
        raise ValueError("So token du kien khong duoc am.")

    month = _month()
    reservation_id = str(uuid.uuid4())

    conn = _connect()

    try:
        conn.execute("BEGIN IMMEDIATE")

        settings = conn.execute("""
            SELECT * FROM budget_settings WHERE id = 1
        """).fetchone()

        if settings is None:
            raise RuntimeError("Chua khoi tao budget.")

        price = _get_price(conn, provider, model)

        estimate = _cost_from_price(
            price,
            input_tokens,
            max_output_tokens
        )

        totals = _month_totals(conn, month)

        projected = (
            totals["spent_vnd"]
            + totals["reserved_vnd"]
            + estimate
        )

        internal_limit = float(settings["internal_limit_vnd"])

        if projected > internal_limit:
            raise RuntimeError(
                "TU CHOI GOI API: vuot han muc noi bo. "
                f"Dang dung va giu cho: "
                f"{totals['spent_vnd'] + totals['reserved_vnd']:.2f} VND; "
                f"du kien them: {estimate:.2f} VND; "
                f"han muc: {internal_limit:.2f} VND."
            )

        conn.execute("""
            INSERT INTO api_reservations
            (reservation_id, provider, model, month,
             estimated_input_tokens, estimated_output_tokens,
             reserved_vnd, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            reservation_id,
            provider.lower(),
            model,
            month,
            input_tokens,
            max_output_tokens,
            estimate,
            _now()
        ))

        conn.commit()

        return {
            "reservation_id": reservation_id,
            "provider": provider.lower(),
            "model": model,
            "reserved_vnd": estimate,
            "month": month
        }

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def settle_call(
    reservation_id: str,
    actual_input_tokens: int,
    actual_output_tokens: int
) -> dict[str, Any]:
    actual_input_tokens = int(actual_input_tokens)
    actual_output_tokens = int(actual_output_tokens)

    if actual_input_tokens < 0 or actual_output_tokens < 0:
        raise ValueError("So token thuc te khong duoc am.")

    conn = _connect()

    try:
        conn.execute("BEGIN IMMEDIATE")

        reservation = conn.execute("""
            SELECT * FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,)).fetchone()

        if reservation is None:
            raise RuntimeError(
                "Khong tim thay reservation. "
                "Khong duoc tu y ghi nhan chi phi."
            )

        price = _get_price(
            conn,
            reservation["provider"],
            reservation["model"]
        )

        actual_cost = _cost_from_price(
            price,
            actual_input_tokens,
            actual_output_tokens
        )

        reserved = float(reservation["reserved_vnd"])
        exceeded = actual_cost > reserved

        # Ghi nhan chi phi thuc te truoc khi xoa reservation.
        # Neu vuot du kien van ghi nhan, khong lam mat chi phi.
        conn.execute("""
            INSERT INTO api_usage
            (reservation_id, provider, model, month,
             input_tokens, output_tokens, cost_vnd,
             reserved_vnd, over_reservation, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            reservation_id,
            reservation["provider"],
            reservation["model"],
            reservation["month"],
            actual_input_tokens,
            actual_output_tokens,
            actual_cost,
            reserved,
            1 if exceeded else 0,
            _now()
        ))

        conn.execute("""
            DELETE FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,))

        conn.commit()

        return {
            "actual_cost_vnd": actual_cost,
            "reserved_vnd": reserved,
            "exceeded_reservation": exceeded,
            "warning": (
                "CHI PHI THUC TE VUOT DU TRU"
                if exceeded else None
            )
        }

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def cancel_reservation(reservation_id: str) -> bool:
    """
    Chi goi ham nay khi chac chan request chua duoc gui
    hoac nha cung cap xac nhan request khong bi tinh phi.
    Neu timeout/khong ro ket qua, KHONG duoc huy reservation.
    """
    with _connect() as conn:
        result = conn.execute("""
            DELETE FROM api_reservations
            WHERE reservation_id = ?
        """, (reservation_id,))

        return result.rowcount > 0


def get_status() -> dict[str, Any]:
    month = _month()

    with _connect() as conn:
        settings = conn.execute("""
            SELECT * FROM budget_settings WHERE id = 1
        """).fetchone()

        totals = _month_totals(conn, month)

        by_provider = conn.execute("""
            SELECT provider, SUM(cost_vnd) AS spent_vnd
            FROM api_usage
            WHERE month = ?
            GROUP BY provider
        """, (month,)).fetchall()

        provider_spend = {
            row["provider"]: float(row["spent_vnd"] or 0)
            for row in by_provider
        }

        total_limit = float(settings["total_limit_vnd"])
        internal_limit = float(settings["internal_limit_vnd"])
        spent = totals["spent_vnd"]
        reserved = totals["reserved_vnd"]

        committed = spent + reserved
        remaining_internal = internal_limit - committed
        remaining_total = total_limit - committed
        ratio = committed / internal_limit if internal_limit else 1

        if ratio >= WARNING_90:
            warning = "CANH BAO 90%: SAP DAT HAN MUC NOI BO."
        elif ratio >= WARNING_70:
            warning = "CANH BAO 70%: DA SU DUNG PHAN LON NGAN SACH."
        else:
            warning = None

        if remaining_internal < 0:
            warning = "VUOT HAN MUC NOI BO. TAM DUNG GOI API."

        return {
            "month": month,
            "total_limit_vnd": total_limit,
            "internal_limit_vnd": internal_limit,
            "safety_reserve_vnd": float(
                settings["safety_reserve_vnd"]
            ),
            "spent_vnd": spent,
            "reserved_vnd": reserved,
            "committed_vnd": committed,
            "remaining_internal_vnd": remaining_internal,
            "remaining_total_vnd": remaining_total,
            "provider_spend_vnd": provider_spend,
            "warning": warning
        }


def set_limit(
    total_limit_vnd: float,
    safety_reserve_vnd: float = SAFETY_RESERVE_VND
) -> None:
    total_limit_vnd = float(total_limit_vnd)
    safety_reserve_vnd = float(safety_reserve_vnd)

    if total_limit_vnd <= 0:
        raise ValueError("Tong ngan sach phai lon hon 0.")

    if safety_reserve_vnd < 0 or safety_reserve_vnd >= total_limit_vnd:
        raise ValueError("Muc du phong khong hop le.")

    internal = total_limit_vnd - safety_reserve_vnd

    with _connect() as conn:
        conn.execute("""
            UPDATE budget_settings
            SET total_limit_vnd = ?,
                internal_limit_vnd = ?,
                safety_reserve_vnd = ?,
                updated_at = ?
            WHERE id = 1
        """, (
            total_limit_vnd,
            internal,
            safety_reserve_vnd,
            _now()
        ))


initialize()


if __name__ == "__main__":
    import json
    print(json.dumps(get_status(), ensure_ascii=False, indent=2))
