from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import budget


class BudgetMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        budget.DB_PATH = Path(self.temp.name) / "room.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def _configure(self):
        budget.initialize()
        budget.configure_price("openai", "test-model", 0.10, 0.50, 30000)

    def test_context_manager_closes_sqlite_connection(self):
        budget.initialize()
        connection = None
        with budget.connect() as connection:
            connection.execute("SELECT 1")
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")

    def test_new_database_reserve_submit_and_settle(self):
        self._configure()
        reservation = budget.reserve_call(
            "openai", "test-model", 1000, 500
        )
        self.assertGreater(budget.get_status()["reserved_vnd"], 0)
        budget.mark_submitted(reservation)
        cost = budget.settle_call(reservation, 300, 120)
        self.assertGreaterEqual(cost, 0)
        status = budget.get_status()
        self.assertEqual(status["reserved_vnd"], 0)
        self.assertGreater(status["spent_vnd"], 0)
        self.assertEqual(
            budget.settle_call(reservation, 300, 120), cost
        )

    def test_hard_cap_leaves_safety_reserve(self):
        self._configure()
        with self.assertRaises(ValueError):
            budget.set_limit(100000)
        self.assertEqual(budget.get_limit(), 85000)

    def test_unknown_submission_is_held_after_restart(self):
        self._configure()
        reservation = budget.reserve_call(
            "openai", "test-model", 1000, 500
        )
        budget.mark_submitted(reservation)
        budget.initialize()
        status = budget.get_status()
        self.assertEqual(status["unknown_reservations"], 1)
        self.assertGreater(status["reserved_vnd"], 0)

    def test_explicit_http_rejection_releases_reservation(self):
        self._configure()
        reservation = budget.reserve_call(
            "openai", "test-model", 1000, 500
        )
        budget.mark_submitted(reservation)
        self.assertTrue(budget.release_rejected_call(reservation, 401))
        self.assertEqual(budget.get_status()["reserved_vnd"], 0)

    def test_actual_cost_over_reservation_is_recorded_and_blocks_next_call(self):
        self._configure()
        budget.set_limit(1000)
        reservation = budget.reserve_call(
            "openai", "test-model", 0, 1
        )
        reserved_before = budget.get_status()["reserved_vnd"]
        budget.mark_submitted(reservation)

        # Simulate provider-reported usage much higher than the reservation.
        actual_cost = budget.settle_call(reservation, 0, 100_000)
        self.assertGreater(actual_cost, reserved_before)
        self.assertGreater(actual_cost, 1000)

        status = budget.get_status()
        self.assertTrue(status["over_budget"])
        self.assertEqual(status["reserved_vnd"], 0)
        with budget.connect() as conn:
            ledger = conn.execute(
                "SELECT state, cost_vnd FROM api_call_ledger "
                "WHERE reservation_id = ?", (reservation,)
            ).fetchone()
        self.assertEqual(ledger["state"], "settled")
        self.assertAlmostEqual(ledger["cost_vnd"], actual_cost)

        # The legacy api_usage schema intentionally has no reservation_id.
        # Verify the actual charge through the durable call ledger instead.
        with budget.connect() as conn:
            usage = conn.execute(
                "SELECT cost_vnd FROM api_usage WHERE month = ? "
                "AND provider = ? AND model = ?",
                (budget.current_month(), "openai", "test-model"),
            ).fetchone()
        self.assertAlmostEqual(usage["cost_vnd"], actual_cost)

        # Actual overage is recorded; subsequent requests must be rejected.
        with self.assertRaisesRegex(RuntimeError, "VUOT NGAN SACH"):
            budget.reserve_call("openai", "test-model", 0, 1)

    def test_migrates_legacy_budget_v2_schema_without_dropping_rows(self):
        db = sqlite3.connect(budget.DB_PATH)
        db.executescript("""
            CREATE TABLE budget_settings (
                id INTEGER PRIMARY KEY,
                total_limit_vnd REAL NOT NULL,
                internal_limit_vnd REAL NOT NULL,
                safety_reserve_vnd REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO budget_settings VALUES (1, 100000, 85000, 15000, 'old');

            CREATE TABLE api_prices (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_usd_per_million REAL NOT NULL,
                output_usd_per_million REAL NOT NULL,
                usd_to_vnd REAL NOT NULL,
                verified_at TEXT NOT NULL,
                PRIMARY KEY(provider, model)
            );
            INSERT INTO api_prices VALUES ('openai', 'test-model', 0.1, 0.5, 30000, 'old');

            CREATE TABLE api_reservations (
                reservation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                month TEXT NOT NULL,
                estimated_input_tokens INTEGER NOT NULL,
                estimated_output_tokens INTEGER NOT NULL,
                reserved_vnd REAL NOT NULL,
                created_at TEXT NOT NULL
            );
            INSERT INTO api_reservations VALUES
                ('legacy-hold', 'openai', 'test-model', '2026-12',
                 500, 500, 123.0, 'old');

            CREATE TABLE api_usage (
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
            CREATE INDEX idx_usage_month ON api_usage(month);
            CREATE INDEX idx_usage_provider_month ON api_usage(provider, month);
        """)
        db.commit()
        db.close()

        budget.initialize()
        self.assertEqual(budget.get_limit(), 85000)
        with budget.connect() as conn:
            old_hold = conn.execute(
                "SELECT reserved_vnd FROM api_reservations "
                "WHERE reservation_id='legacy-hold'"
            ).fetchone()
        self.assertEqual(float(old_hold["reserved_vnd"]), 123.0)

        reservation = budget.reserve_call(
            "openai", "test-model", 1000, 500
        )
        budget.mark_submitted(reservation)
        cost = budget.settle_call(reservation, 100, 50)
        self.assertGreaterEqual(cost, 0)
        with budget.connect() as conn:
            usage_count = conn.execute(
                "SELECT COUNT(*) FROM api_usage"
            ).fetchone()[0]
        self.assertEqual(usage_count, 1)


class AIResponseParsingTests(unittest.TestCase):
    def test_storage_context_manager_closes_sqlite_connection(self):
        import storage

        original_path = storage.DB_PATH
        with tempfile.TemporaryDirectory() as temp:
            storage.DB_PATH = Path(temp) / "room.sqlite3"
            try:
                connection = None
                with storage.connect() as connection:
                    connection.execute("SELECT 1")
                with self.assertRaises(sqlite3.ProgrammingError):
                    connection.execute("SELECT 1")
            finally:
                storage.DB_PATH = original_path

    def test_worker_stops_before_second_provider_after_shutdown(self):
        import queue
        import threading
        import room
        from unittest.mock import patch

        original_queue = room.task_queue
        original_stop = room.stop_event
        room.task_queue = queue.Queue()
        room.stop_event = threading.Event()
        room.task_queue.put("Tin nhắn kiểm tra")
        room.task_queue.put(None)

        def finish_first_provider():
            room.stop_event.set()
            return ("GPT OK", 0.01)

        try:
            with patch.object(
                room, "ask_chatgpt", side_effect=finish_first_provider
            ) as gpt, patch.object(room, "ask_gemini") as gemini, patch.object(
                room, "add_message"
            ):
                room._ai_worker()
                gpt.assert_called_once_with()
                gemini.assert_not_called()
        finally:
            room.task_queue = original_queue
            room.stop_event = original_stop

    def test_worker_calls_chatgpt_and_gemini_once_each(self):
        import queue
        import threading
        import room
        from unittest.mock import patch

        original_queue = room.task_queue
        original_stop = room.stop_event
        room.task_queue = queue.Queue()
        room.stop_event = threading.Event()
        room.task_queue.put("Tin nhắn kiểm tra")
        room.task_queue.put(None)
        try:
            with patch.object(room, "ask_chatgpt", return_value=("GPT OK", 0.01)) as gpt, \
                 patch.object(room, "ask_gemini", return_value=("Gemini OK", 0.02)) as gemini, \
                 patch.object(room, "_review_and_revise"), \
                 patch.object(room, "add_message"):
                room._ai_worker()
                gpt.assert_called_once_with()
                gemini.assert_called_once_with()
        finally:
            room.task_queue = original_queue
            room.stop_event = original_stop

    def test_openai_responses_api_text_and_usage(self):
        import room
        text, input_tokens, output_tokens = room._extract_openai({
            "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": "Chào Đại ca"}],
            }],
            "usage": {"input_tokens": 80, "output_tokens": 25},
        })
        self.assertEqual(text, "Chào Đại ca")
        self.assertEqual((input_tokens, output_tokens), (80, 25))


    def test_txt_export_writes_selected_ai_content_safely(self):
        import room
        import storage
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "room.sqlite3"
            fake_room = Path(temp) / "room.py"
            with patch.object(room, "__file__", str(fake_room)), \
                 patch.object(storage, "DB_PATH", db_path):
                storage.initialize()
                storage.save_message("YOU", "Nội dung của Đại ca")
                storage.save_message("GPT", "Ý kiến ChatGPT")
                storage.save_message("GEMINI", "Ý kiến Gemini")
                result = room.save_text_file("both ../ban_tong_hop")
                self.assertIn("ban_tong_hop.txt", result)
                target = Path(temp) / "exports" / "ban_tong_hop.txt"
                saved = target.read_text(encoding="utf-8")
                self.assertIn("Ý kiến ChatGPT", saved)
                self.assertIn("Ý kiến Gemini", saved)
                self.assertIn("\nÝ kiến ChatGPT\n", saved)
                self.assertIn("\nÝ kiến Gemini\n", saved)
                self.assertNotIn("\nÝ kiến Đại ca", saved)
                self.assertNotIn("Nội dung của Đại ca", saved)

    def test_gemini_total_token_fallback_does_not_double_count_thinking(self):
        import room

        text, input_tokens, output_tokens = room._extract_gemini({
            "candidates": [{
                "content": {"parts": [{"text": "Xin chào"}]}
            }],
            "usageMetadata": {
                "promptTokenCount": 90,
                "thoughtsTokenCount": 12,
                "totalTokenCount": 132,
            },
        })
        self.assertEqual(text, "Xin chào")
        self.assertEqual((input_tokens, output_tokens), (90, 42))

    def test_gemini_includes_thinking_tokens_in_billed_output(self):
        import room
        text, input_tokens, output_tokens = room._extract_gemini({
            "candidates": [{
                "content": {"parts": [{"text": "Xin chào"}]}
            }],
            "usageMetadata": {
                "promptTokenCount": 90,
                "candidatesTokenCount": 30,
                "thoughtsTokenCount": 12,
                "totalTokenCount": 132,
            },
        })
        self.assertEqual(text, "Xin chào")
        self.assertEqual((input_tokens, output_tokens), (90, 42))


class ToolEnabledAgentTaskTests(unittest.TestCase):
    def test_agent_task_uses_server_side_key_and_selected_provider_model(self):
        import room

        with patch.object(room.secrets_store, "load_keys", return_value={
            "openai": "server-side-test-key"
        }), patch.object(room, "_run_provider_with_tools",
                         return_value=("Đã kiểm tra repo.", 0.01)) as run:
            result = room.ask_provider_task("openai", "Rà soát module.")
        self.assertEqual(result, ("Đã kiểm tra repo.", 0.01))
        run.assert_called_once_with(
            "openai", "server-side-test-key", room.OPENAI_MODEL,
            task_prompt="Rà soát module."
        )

    def test_agent_task_rejects_empty_or_oversized_prompt(self):
        import room

        with self.assertRaisesRegex(ValueError, "rỗng hoặc vượt"):
            room.ask_provider_task("gemini", " ")
        with self.assertRaisesRegex(ValueError, "rỗng hoặc vượt"):
            room.ask_provider_task("gemini", "x" * 12001)

    def test_agent_task_rejects_unsupported_provider(self):
        import room

        with self.assertRaisesRegex(ValueError, "không được hỗ trợ"):
            room.ask_provider_task("unknown", "Rà soát.")


class CollaborativeCodeReviewTests(unittest.TestCase):
    def test_repository_task_detection_is_explicit(self):
        import room

        self.assertTrue(room._is_repository_task("Rà soát code trong repo"))
        self.assertTrue(room._is_repository_task("Sửa lỗi GitHub branch"))
        self.assertFalse(room._is_repository_task("Giải thích định luật Newton"))
        self.assertFalse(room._is_repository_task("Hãy decode đoạn văn này và report kết quả"))

    def test_gemini_repairs_only_after_gpt_confirms_finding(self):
        import room

        responses = [
            "[CẦN SỬA] room.py dòng 10 có lỗi thật.",
            "[XÁC NHẬN LỖI] Đã đọc file và xác nhận.",
            "[ĐÃ SỬA] Commit abc123, Bridge báo test thành công.",
            "[ĐÃ XÁC MINH] Đã đọc commit và patch đúng.",
            "[ĐỒNG Ý] Đã kiểm tra độc lập bản Gemini, không có lỗi.",
        ]
        with (
            patch.object(room, "_agent_task", side_effect=responses) as agent,
            patch.object(room, "add_message") as add,
        ):
            room._collaborative_code_review(
                "Sửa lỗi code trong repo.", "Bản GPT", "Bản Gemini"
            )

        self.assertEqual(agent.call_count, 5)
        self.assertIn("Lỗi đã được tác giả xác nhận", agent.call_args_list[2].args[1])
        self.assertIn("Đọc trạng thái mới nhất bằng GitHub tools", agent.call_args_list[3].args[1])
        self.assertGreaterEqual(add.call_count, 4)

    def test_interrupt_after_review_prevents_verification_and_any_patch(self):
        import room
        import threading

        original_interrupt = room.debate_interrupt
        original_stop = room.stop_event
        room.debate_interrupt = threading.Event()
        room.stop_event = threading.Event()

        def interrupt_after_review(provider, instruction):
            room.debate_interrupt.set()
            return "[CẦN SỬA] Có lỗi."

        try:
            with (
                patch.object(room, "_agent_task", side_effect=interrupt_after_review) as agent,
                patch.object(room, "add_message"),
            ):
                room._collaborative_code_review(
                    "Sửa code repo.", "Bản GPT", "Bản Gemini"
                )
            self.assertEqual(agent.call_count, 1)
        finally:
            room.debate_interrupt = original_interrupt
            room.stop_event = original_stop

    def test_reviewer_does_not_patch_when_author_disagrees(self):
        import room

        responses = [
            "[CẦN SỬA] Có thể có lỗi.",
            "[PHẢN ĐỐI] Đọc file thực tế cho thấy không phải lỗi.",
            "[ĐỒNG Ý] Không có lỗi.",
        ]
        with patch.object(room, "_agent_task", side_effect=responses) as agent:
            room._collaborative_code_review(
                "Kiểm tra code repo.", "Bản GPT", "Bản Gemini"
            )

        self.assertEqual(agent.call_count, 3)
        self.assertFalse(any(
            "được trực tiếp sửa" in call.args[1]
            for call in agent.call_args_list
        ))


    def test_author_repair_gets_independent_recheck_and_next_bounded_round(self):
        import room

        responses = [
            "[CẦN SỬA] Có lỗi A.",
            "[XÁC NHẬN LỖI] Lỗi A đúng.",
            "[ĐÃ SỬA] Commit A.",
            "[CẦN SỬA] Vẫn còn lỗi B.",
            "[XÁC NHẬN LỖI] Lỗi B đúng.",
            "[ĐÃ SỬA] Commit B.",
            "[CẦN SỬA] Bản sửa B vẫn còn lỗi C.",
            "[ĐỒNG Ý] Đã rà soát lại, không còn lỗi.",
            "[ĐỒNG Ý] Đã rà soát bản Gemini, không có lỗi.",
        ]
        with (
            patch.object(room, "_agent_task", side_effect=responses) as agent,
            patch.object(room, "add_message") as add,
        ):
            room._collaborative_code_review(
                "Sửa lỗi code repo.", "Bản GPT", "Bản Gemini", max_rounds=2
            )

        self.assertEqual(agent.call_count, 9)
        self.assertIn("Kiểm tra lại trạng thái mới nhất", agent.call_args_list[6].args[1])
        self.assertIn("VÒNG 2/2", agent.call_args_list[7].args[1])
        self.assertTrue(any(
            "Kiểm tra độc lập sau sửa bổ sung" in call.args[1]
            for call in add.call_args_list
        ))

    def test_collaborative_review_rejects_invalid_round_limits(self):
        import room

        for value in (0, 3, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                room._collaborative_code_review(
                    "Sửa code repo.", "Bản GPT", "Bản Gemini", max_rounds=value
                )

class GPTGeminiDebateTests(unittest.TestCase):
    def test_gemini_agreement_requires_explicit_marker(self):
        import room
        self.assertTrue(room._gemini_agrees("[ĐỒNG Ý] Đã kiểm tra đủ."))
        self.assertFalse(room._gemini_agrees("Tôi đồng ý một phần."))
        self.assertFalse(room._gemini_agrees("[CẦN SỬA] Còn thiếu nguồn."))

    def test_both_ai_answer_independently_and_cross_review(self):
        import room
        direct_results = [
            ("[CẦN SỬA] GPT cần nêu rõ giới hạn.", 0.02),
            ("Bản GPT đã sửa.", 0.03),
            ("[ĐỒNG Ý] Bản sửa đã đúng.", 0.02),
            ("[ĐỒNG Ý] Câu trả lời Gemini đã đúng.", 0.02),
        ]
        with patch.object(room, "ask_chatgpt", return_value=("Bản GPT.", 0.01)) as gpt, \
             patch.object(room, "ask_gemini", return_value=("Bản Gemini.", 0.01)) as gemini, \
             patch.object(room, "_ask_direct_text", side_effect=direct_results) as direct, \
             patch.object(room, "add_message") as add:
            room.run_group_turn("Hãy giải thích vấn đề.", max_rounds=1)
        gpt.assert_called_once_with()
        gemini.assert_called_once_with()
        self.assertEqual(direct.call_count, 4)
        senders = [call.args[0] for call in add.call_args_list]
        self.assertEqual(senders[:3], ["GPT", "GEMINI", "GEMINI"])
        self.assertIn("Phản biện", add.call_args_list[2].args[1])
        self.assertEqual(senders[-1], "GPT")

    def test_both_ai_can_raise_disagreement_and_revise(self):
        import room
        direct_results = [
            ("[CẦN SỬA] GPT còn thiếu bằng chứng.", 0.02),
            ("GPT sửa lần một.", 0.03),
            ("[CẦN SỬA] Vẫn còn điểm chưa chắc.", 0.02),
            ("[CẦN SỬA] Gemini chưa nêu điều kiện.", 0.02),
            ("Gemini sửa lần một.", 0.03),
            ("[CẦN SỬA] Cần kiểm chứng thêm.", 0.02),
        ]
        with patch.object(room, "ask_chatgpt", return_value=("Bản GPT.", 0.01)), \
             patch.object(room, "ask_gemini", return_value=("Bản Gemini.", 0.01)), \
             patch.object(room, "_ask_direct_text", side_effect=direct_results), \
             patch.object(room, "add_message") as add:
            room.run_group_turn("Câu hỏi kiểm tra.", max_rounds=1)
        messages = [call.args[1] for call in add.call_args_list]
        self.assertTrue(any("Vẫn còn điểm chưa thống nhất" in item for item in messages))
        self.assertTrue(any("Phản biện câu trả lời của GEMINI" in item for item in messages))

    def test_new_user_interrupt_stops_the_current_cross_review(self):
        import room
        import threading

        original_interrupt = room.debate_interrupt
        room.debate_interrupt = threading.Event()

        def interrupt_during_review(*args, **kwargs):
            room.debate_interrupt.set()
            return "[CẦN SỬA] Cần kiểm tra thêm.", 0.01

        try:
            with patch.object(room, "ask_chatgpt", return_value=("Bản GPT.", 0.01)), \
                 patch.object(room, "ask_gemini", return_value=("Bản Gemini.", 0.01)), \
                 patch.object(room, "_ask_direct_text", side_effect=interrupt_during_review) as direct, \
                 patch.object(room, "add_message") as add:
                room.run_group_turn("Yêu cầu ban đầu.", max_rounds=3)
            direct.assert_called_once()
            self.assertFalse(room.debate_active.is_set())
            self.assertFalse(room.debate_interrupt.is_set())
            self.assertFalse(any("Phản biện câu trả lời" in call.args[1]
                                 for call in add.call_args_list))
        finally:
            room.debate_interrupt = original_interrupt

    def test_new_user_message_sets_interrupt_and_is_queued_as_next_priority(self):
        import queue
        import room
        import threading
        from types import SimpleNamespace

        old_box, old_queue = room.chat_box, room.task_queue
        old_active, old_interrupt = room.debate_active, room.debate_interrupt
        room.chat_box = SimpleNamespace(text="Yêu cầu mới của Đại ca")
        room.task_queue = queue.Queue()
        room.debate_active = threading.Event()
        room.debate_active.set()
        room.debate_interrupt = threading.Event()
        try:
            with patch.object(room, "add_message") as add:
                room.send_message()
            self.assertTrue(room.debate_interrupt.is_set())
            self.assertEqual(room.task_queue.get_nowait(), "Yêu cầu mới của Đại ca")
            senders = [call.args[0] for call in add.call_args_list]
            self.assertEqual(senders, ["YOU", "GPT"])
            self.assertIn("tạm dừng", add.call_args_list[1].args[1])
        finally:
            room.chat_box, room.task_queue = old_box, old_queue
            room.debate_active, room.debate_interrupt = old_active, old_interrupt

    def test_debate_repeats_correction_until_explicit_agreement(self):
        import room
        direct_results = [
            ("[CẦN SỬA] GPT còn thiếu điều kiện thứ nhất.", 0.02),
            ("GPT sửa vòng một.", 0.03),
            ("[CẦN SỬA] Vẫn còn thiếu điều kiện thứ hai.", 0.02),
            ("GPT sửa vòng hai.", 0.03),
            ("[ĐỒNG Ý] Bản GPT đã đủ và đúng.", 0.02),
            ("[ĐỒNG Ý] Bản Gemini đã đúng.", 0.02),
        ]
        with patch.object(room, "ask_chatgpt", return_value=("Bản GPT.", 0.01)), \
             patch.object(room, "ask_gemini", return_value=("Bản Gemini.", 0.01)), \
             patch.object(room, "_ask_direct_text", side_effect=direct_results) as direct, \
             patch.object(room, "add_message") as add:
            room.run_group_turn("Câu hỏi cần kiểm tra.", max_rounds=3)
        self.assertEqual(direct.call_count, 6)
        revisions = [
            call.args[1] for call in add.call_args_list
            if call.args[0] == "GPT" and "sửa vòng" in call.args[1]
        ]
        self.assertEqual(revisions, ["GPT sửa vòng một.", "GPT sửa vòng hai."])
        self.assertFalse(any("Vẫn còn điểm chưa thống nhất" in call.args[1]
                             for call in add.call_args_list))


    def test_file_block_parser_extracts_filename_and_content(self):
        import room
        answer = "Đây là file.\n<<FILE: hello.py>>\nprint('xin chào')\n<<END FILE>>\nXong."
        visible, files = room._extract_file_blocks(answer)
        self.assertEqual(files, [("hello.py", "print('xin chào')")])
        self.assertEqual(visible, "Đây là file.\n\nXong.")


    def test_group_turn_uses_local_fallback_when_cloud_provider_fails(self):
        import room

        with patch.object(room, "ask_chatgpt", side_effect=RuntimeError("cloud unavailable")), \
             patch.object(room, "ask_gemini", return_value=("Gemini cloud.", 0.01)), \
             patch.object(room.offline_ai, "ask", return_value=("GPT local.", 0.2)) as local, \
             patch.object(room, "_review_and_revise") as review, \
             patch.object(room, "add_message") as add:
            room.run_group_turn("Câu hỏi kiểm tra.")
        local.assert_called_once_with("openai")
        review.assert_not_called()
        senders = [call.args[0] for call in add.call_args_list]
        self.assertIn("GPT_LOCAL", senders)
        self.assertIn("GEMINI", senders)
        self.assertTrue(any("Bỏ qua phản biện chéo" in call.args[1] for call in add.call_args_list))

    def test_group_turn_stops_before_calling_gemini_after_exit(self):
        import room
        import threading

        original_stop = room.stop_event
        room.stop_event = threading.Event()

        def finish_gpt():
            room.stop_event.set()
            return ("GPT đã trả lời.", 0.01)

        try:
            with patch.object(room, "ask_chatgpt", side_effect=finish_gpt) as gpt, \
                 patch.object(room, "ask_gemini") as gemini, \
                 patch.object(room, "add_message") as add:
                room.run_group_turn("Câu hỏi kiểm tra.")
            gpt.assert_called_once_with()
            gemini.assert_not_called()
            self.assertTrue(any(call.args[0] == "GPT" for call in add.call_args_list))
        finally:
            room.stop_event = original_stop

    def test_review_stops_before_revision_after_exit(self):
        import room
        import threading

        original_stop = room.stop_event
        room.stop_event = threading.Event()

        def finish_review(*args):
            room.stop_event.set()
            return "[CẦN SỬA] Cần kiểm tra thêm."

        try:
            with patch.object(room, "_review_one_answer", side_effect=finish_review), \
                 patch.object(room, "_ask_direct_text") as direct, \
                 patch.object(room, "add_message"):
                result = room._review_and_revise("GEMINI", "GPT", "Câu hỏi.", "Bản GPT.")
            self.assertEqual(result, "Bản GPT.")
            direct.assert_not_called()
        finally:
            room.stop_event = original_stop


class RoomCommandAndFileTests(unittest.TestCase):
    def test_lichsu_command_shows_saved_history(self):
        import room
        with patch.object(room.storage, "count_messages", return_value=4), \
             patch.object(room.storage, "get_history", return_value=[
                 {"sender": "YOU", "content": "Xin chào", "created_at": "2026-12-29T09:00:00+00:00"}
             ]), patch.object(room, "add_message") as add:
            self.assertTrue(room.handle_command("/lichsu"))
        self.assertIn("Tổng đã lưu: 4 tin", add.call_args.args[1])
        self.assertIn("Xin chào", add.call_args.args[1])

    def test_docx_upload_detects_and_extracts_text(self):
        import io
        import zipfile
        import room

        xml = (
            b'<w:document xmlns:w="urn:word"><w:body><w:p>'
            b'<w:r><w:t>Xin chao DOCX</w:t></w:r>'
            b'</w:p></w:body></w:document>'
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", xml)
        raw = buffer.getvalue()
        self.assertEqual(room._detect_upload_type(raw), ("docx", ".docx"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.docx"
            path.write_bytes(raw)
            self.assertIn("Xin chao DOCX", room._extract_upload_text(path, "docx"))

    def test_xlsx_upload_detects_and_extracts_shared_string_cells(self):
        import io
        import zipfile
        import room

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "xl/workbook.xml",
                b'<workbook xmlns="urn:spreadsheet"><sheets/></workbook>',
            )
            archive.writestr(
                "xl/sharedStrings.xml",
                b'<sst xmlns="urn:spreadsheet"><si><t>Xin chao XLSX</t></si></sst>',
            )
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                b'<worksheet xmlns="urn:spreadsheet"><sheetData><row>'
                b'<c t="s"><v>0</v></c></row></sheetData></worksheet>',
            )
        raw = buffer.getvalue()
        self.assertEqual(room._detect_upload_type(raw), ("xlsx", ".xlsx"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.xlsx"
            path.write_bytes(raw)
            self.assertIn("Xin chao XLSX", room._extract_upload_text(path, "xlsx"))

    def test_office_archive_rejects_oversized_xml_before_parsing(self):
        import io
        import zipfile
        import room

        payload = b"x" * (room.MAX_OFFICE_XML_MEMBER_BYTES + 1)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", payload)

        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
            with self.assertRaisesRegex(RuntimeError, "12 MB"):
                room._validate_office_archive(archive)

    def test_file_command_opens_android_picker(self):
        import room
        with patch.object(room, "pick_and_attach_file") as picker:
            self.assertTrue(room.handle_command("/file"))
        picker.assert_called_once_with()

    def test_generated_text_file_is_saved_in_downloads(self):
        import room
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / "storage" / "downloads").mkdir(parents=True)
            with patch.object(room.Path, "home", return_value=home), patch.object(room, "add_message") as add:
                visible = room._save_generated_files(
                    "Đây là file.\n<<FILE: hello.py>>\nprint('xin chào')\n<<END FILE>>",
                    "GPT",
                )
            target = home / "storage" / "downloads" / "AI-Room" / "hello.py"
            self.assertEqual(visible, "Đây là file.")
            self.assertEqual(target.read_text(encoding="utf-8"), "print('xin chào')")
            add.assert_called_once()
            self.assertEqual(add.call_args.args[0], "FILE_OUT")

    def test_shell_installer_creates_slash_functions(self):
        import room
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(room.Path, "home", return_value=Path(temp)), patch("builtins.print"):
                room.install_shell_commands()
            profile = (Path(temp) / ".bash_profile").read_text(encoding="utf-8")
            self.assertIn("/menu() {", profile)
            self.assertIn("/chat() {", profile)
            self.assertIn("/lichsu() {", profile)


class VietnameseUnicodeAndChatDisplayTests(unittest.TestCase):
    def test_vietnamese_text_survives_sqlite_render_and_txt_export(self):
        import room
        import storage
        from unittest.mock import patch

        sample = (
            "Tiếng Việt: á à ả ã ạ; ă â ê ô ơ ư; "
            "Đặng Thị Ánh; ĐẠI CA; Trường học – Việt Nam."
        )
        decomposed = "Tiếng Việt: á à ả ã ạ; ă â ê ô ơ ư."
        expected = __import__("unicodedata").normalize("NFC", decomposed)

        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "room.sqlite3"
            fake_room = Path(temp) / "room.py"
            with patch.object(room, "__file__", str(fake_room)), \
                 patch.object(storage, "DB_PATH", db_path):
                storage.initialize()
                storage.save_message("YOU", decomposed)
                storage.save_message("GPT", sample)
                storage.save_message("SYSTEM", "Đã lưu lịch sử tiếng Việt.")

                history = storage.get_history()
                self.assertEqual(history[0]["content"], expected)
                self.assertEqual(history[1]["content"], sample)

                old_messages = room.messages
                try:
                    room.messages = [
                        {"sender": "YOU", "content": sample, "created_at": "2026-12-28T12:00:00+07:00"},
                        {"sender": "GPT", "content": sample, "created_at": "2026-12-28T12:00:01+07:00"},
                        {"sender": "GEMINI", "content": sample, "created_at": "2026-12-28T12:00:02+07:00"},
                        {"sender": "SYSTEM", "content": "Đã lưu lịch sử tiếng Việt.", "created_at": "2026-12-28T12:00:03+07:00"},
                    ]
                    rendered = "".join(text for _, text in room.render_messages())
                    self.assertIn("Đại ca có việc cần nhờ", rendered)
                    self.assertIn("ChatGPT", rendered)
                    self.assertIn("Gemini", rendered)
                    self.assertIn("ĐẠI CA", rendered)
                    self.assertIn("ă â ê ô ơ ư", rendered)
                    self.assertIn("• Đã lưu lịch sử tiếng Việt.", rendered)
                    self.assertNotIn("HỆ THỐNG", rendered)
                    self.assertNotIn("SYSTEM:", rendered)
                finally:
                    room.messages = old_messages

                room.save_text_file("all tieng_viet")
                target = Path(temp) / "exports" / "tieng_viet.txt"
                saved_bytes = target.read_bytes()
                saved = saved_bytes.decode("utf-8", errors="strict")
                self.assertIn("Đặng Thị Ánh", saved)
                self.assertIn("ă â ê ô ơ ư", saved)
                self.assertIn("•", saved)
                self.assertNotIn("HỆ THỐNG:", saved)
                self.assertNotIn("�", saved)


    def test_input_command_explains_telex_limitation_and_safe_workaround(self):
        import room
        from unittest.mock import patch

        notices = []
        with patch.object(room, "add_message", side_effect=lambda sender, content: notices.append((sender, content))):
            self.assertTrue(room.handle_command("/input"))

        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0][0], "SYSTEM")
        self.assertIn("replaceText", notices[0][1])
        self.assertIn("Text Input View và termux-dialog cũng không khắc phục", notices[0][1])
        self.assertIn("AI Room không tự thay 'ee' thành 'ê'", notices[0][1])
        self.assertIn("sao chép đoạn đã hoàn chỉnh", notices[0][1])

    def test_ai_answers_capitalize_first_unicode_letter(self):
        import room
        self.assertEqual(room.capitalize_first_letter("xin chào đại ca"), "Xin chào đại ca")
        self.assertEqual(room.capitalize_first_letter("đặng thị ánh"), "Đặng thị ánh")
        self.assertEqual(room.capitalize_first_letter("  tiếng Việt"), "  Tiếng Việt")
        self.assertEqual(room.capitalize_first_letter("123 tiếng Việt"), "123 Tiếng Việt")

    def test_ai_responses_render_in_separate_wrapped_boxes_with_spacing(self):
        import room
        old_messages = room.messages
        try:
            room.messages = [
                {"sender": "YOU", "content": "đại ca gửi tiếng Việt: á à ả ã ạ; ă â ê ô ơ ư.", "created_at": "2026-12-28T12:00:00+07:00"},
                {"sender": "GPT", "content": "xin chào đại ca, đây là câu trả lời có dấu tiếng Việt.", "created_at": "2026-12-28T12:00:01+07:00"},
                {"sender": "GEMINI", "content": "đồng ý, đây là câu trả lời riêng của Gemini.", "created_at": "2026-12-28T12:00:02+07:00"},
            ]
            rendered = "".join(text for _, text in room.render_messages())
            self.assertIn("Đại ca có việc cần nhờ", rendered)
            self.assertIn("ChatGPT", rendered)
            self.assertIn("Gemini", rendered)
            self.assertIn("┌", rendered)
            self.assertIn("└", rendered)
            self.assertIn("Xin chào đại ca", rendered)
            self.assertIn("Đồng ý, đây là câu trả lời riêng", rendered)
            normalized = " ".join(rendered.split())
            self.assertIn("ă â ê ô ơ ư", normalized)
            self.assertIn("\n\n\n", rendered)
        finally:
            room.messages = old_messages


class GitHubBridgeSafetyTests(unittest.TestCase):
    def test_bridge_allowlist_includes_all_regression_test_modules(self):
        import github_bridge

        self.assertIn("tests/test_budget_and_ai.py", github_bridge.ALLOWED_FILES)
        self.assertIn("tests/test_offline_startup_diagnostics.py", github_bridge.ALLOWED_FILES)
        self.assertIn("tests/test_setup_github_clipboard.py", github_bridge.ALLOWED_FILES)

    def test_bridge_allows_only_fixed_project_files(self):
        import github_bridge

        result = github_bridge.validate_patch({
            "room.py": "VALUE = 'Tiếng Việt'\n",
            "tests/test_budget_and_ai.py": "import unittest\n",
        })
        self.assertEqual(
            set(result),
            {
                "kaitun-draco-room/room.py",
                "kaitun-draco-room/tests/test_budget_and_ai.py",
            },
        )

    def test_bridge_rejects_main_or_unlisted_paths(self):
        import github_bridge

        with self.assertRaisesRegex(ValueError, "ngoai danh sach"):
            github_bridge.validate_patch({"../main/room.py": "pass\n"})

    def test_bridge_rejects_secret_like_content(self):
        import github_bridge

        with self.assertRaisesRegex(ValueError, "secret"):
            github_bridge.validate_patch({
                "room.py": "TOKEN = 'ghp_" + ("A" * 30) + "'\n"
            })

    def test_bridge_rejects_invalid_python_before_network(self):
        import github_bridge

        with self.assertRaises(SyntaxError):
            github_bridge.validate_patch({"room.py": "def broken(:\n"})

    def test_setup_github_requires_fine_grained_token_prefix(self):
        import setup_github
        with self.assertRaisesRegex(ValueError, "github_pat_"):
            setup_github.validate_token("ghp_" + ("A" * 40))

    def test_setup_github_atomic_save_uses_private_permissions(self):
        import setup_github
        import stat

        previous = setup_github.TOKEN_FILE
        try:
            with tempfile.TemporaryDirectory() as temp:
                setup_github.TOKEN_FILE = Path(temp) / ".config" / "github_token"
                token = "github_pat_" + ("A" * 40)
                setup_github.save_token(token)
                self.assertEqual(setup_github.TOKEN_FILE.read_text(encoding="utf-8"), token + "\n")
                mode = stat.S_IMODE(setup_github.TOKEN_FILE.stat().st_mode)
                self.assertEqual(mode, 0o600)
        finally:
            setup_github.TOKEN_FILE = previous

    def test_bridge_rejects_private_key_and_slack_tokens(self):
        import github_bridge
        with self.assertRaisesRegex(ValueError, "secret"):
            github_bridge.validate_patch({
                "room.py": "KEY = 'xoxb-" + ("A" * 20) + "'\\n"
            })
        with self.assertRaisesRegex(ValueError, "secret"):
            github_bridge.validate_patch({
                "room.py": "-----BEGIN PRIVATE KEY-----\\n"
            })

    def test_bridge_rejects_fine_grained_token_in_patch(self):
        import github_bridge
        with self.assertRaisesRegex(ValueError, "secret"):
            github_bridge.validate_patch({
                "room.py": "TOKEN = 'github_pat_" + ("A" * 40) + "'\\n"
            })

    def test_bridge_reader_returns_only_requested_lines(self):
        import base64
        import github_bridge

        raw = "line one\nline two\nline three\n".encode("utf-8")
        with (
            patch.object(github_bridge, "verify_connection", return_value="a" * 40),
            patch.object(github_bridge, "_api", return_value={
                "type": "file", "encoding": "base64",
                "content": base64.b64encode(raw).decode("ascii"),
            }),
        ):
            result = github_bridge.read_allowed_file("room.py", 2, 3)

        self.assertEqual(result, "line two\nline three")

    def test_bridge_edit_rejects_ambiguous_old_context(self):
        import github_bridge

        with (
            patch.object(github_bridge, "verify_connection", return_value="a" * 40),
            patch.object(github_bridge, "_read_branch_snapshot", return_value={
                "room.py": b"value = 1\nvalue = 1\n",
            }),
            patch.object(github_bridge, "commit_files") as commit,
        ):
            with self.assertRaisesRegex(ValueError, "dung mot lan"):
                github_bridge.edit_and_commit(
                    [{"path": "room.py", "old": "value = 1", "new": "value = 2"}],
                    "test",
                )
        commit.assert_not_called()

    def test_bridge_edit_commits_exact_replacement_against_expected_head(self):
        import github_bridge

        with (
            patch.object(github_bridge, "verify_connection", return_value="b" * 40),
            patch.object(github_bridge, "_read_branch_snapshot", return_value={
                "room.py": b"value = 1\n",
            }),
            patch.object(github_bridge, "commit_files", return_value="c" * 40) as commit,
        ):
            sha = github_bridge.edit_and_commit(
                [{"path": "room.py", "old": "value = 1", "new": "value = 2"}],
                "test exact edit",
            )

        self.assertEqual(sha, "c" * 40)
        commit.assert_called_once_with(
            {"room.py": "value = 2\n"},
            "test exact edit",
            expected_head="b" * 40,
        )

    def test_bridge_reader_rejects_invalid_line_ranges(self):
        import github_bridge
        with self.assertRaisesRegex(ValueError, "Pham vi doc file"):
            github_bridge.read_allowed_file("room.py", 1, 1000)

    def test_bridge_edit_rejects_unlisted_path_before_network(self):
        import github_bridge
        with self.assertRaisesRegex(ValueError, "ngoai danh sach"):
            github_bridge.edit_and_commit(
                [{"path": "../main/README.md", "old": "x", "new": "y"}],
                "test",
            )

    def test_bridge_reader_rejects_unlisted_paths_before_network(self):
        import github_bridge
        with self.assertRaisesRegex(ValueError, "ngoai danh sach"):
            github_bridge.read_allowed_file("../main/README.md")

    def test_openai_tool_loop_executes_github_function_and_returns_final_text(self):
        import room

        first = ({
            "output": [
                {"type": "reasoning", "id": "reason-1", "summary": []},
                {
                    "type": "function_call",
                    "name": "github_list_files",
                    "arguments": "{}",
                    "call_id": "call-1",
                },
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }, 100)
        second = ({
            "output_text": "Đã kiểm tra xong.",
            "usage": {"input_tokens": 20, "output_tokens": 8},
        }, 100)
        with (
            patch.object(room, "_conversation", return_value=[{"role": "user", "content": "Rà repo"}]),
            patch.object(room, "_post_json", side_effect=[first, second]) as post,
            patch.object(room, "_execute_github_tool", return_value={"files": ["room.py"]}) as execute,
            patch.object(room.budget, "reserve_call", return_value="reservation"),
            patch.object(room.budget, "mark_submitted"),
            patch.object(room.budget, "settle_call", return_value=0.25),
        ):
            answer, cost = room._run_provider_with_tools("openai", "test-key", "test-model")

        self.assertEqual(answer, "Đã kiểm tra xong.")
        self.assertEqual(cost, 0.5)
        execute.assert_called_once_with("github_list_files", {})
        self.assertEqual(post.call_count, 2)
        second_payload = post.call_args_list[1].args[2]
        self.assertEqual(second_payload["input"][1]["type"], "reasoning")
        self.assertEqual(second_payload["input"][-1]["type"], "function_call_output")
        self.assertIn("room.py", second_payload["input"][-1]["output"])

    def test_gemini_tool_loop_sends_function_response_and_returns_text(self):
        import room

        first = ({
            "candidates": [{"content": {
                "role": "model",
                "parts": [{"functionCall": {"name": "github_list_files", "args": {}, "id": "gem-call-1"}}],
            }}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        }, 100)
        second = ({
            "candidates": [{"content": {
                "role": "model", "parts": [{"text": "Đã đọc xong."}],
            }}],
            "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 8},
        }, 100)
        with (
            patch.object(room, "_conversation", return_value=[{"role": "user", "parts": [{"text": "Rà repo"}]}]),
            patch.object(room, "_post_json", side_effect=[first, second]) as post,
            patch.object(room, "_execute_github_tool", return_value={"files": ["room.py"]}) as execute,
            patch.object(room.budget, "reserve_call", return_value="reservation"),
            patch.object(room.budget, "mark_submitted"),
            patch.object(room.budget, "settle_call", return_value=0.15),
        ):
            answer, cost = room._run_provider_with_tools("gemini", "test-key", "test-model")

        self.assertEqual(answer, "Đã đọc xong.")
        self.assertEqual(cost, 0.30)
        execute.assert_called_once_with("github_list_files", {})
        second_payload = post.call_args_list[1].args[2]
        self.assertEqual(second_payload["contents"][-1]["role"], "user")
        self.assertIn("functionResponse", second_payload["contents"][-1]["parts"][0])
        self.assertEqual(second_payload["contents"][-1]["parts"][0]["functionResponse"]["id"], "gem-call-1")

    def test_tool_schemas_are_strict_for_openai_and_supported_for_gemini(self):
        import room

        openai_tools = room._openai_tool_config()
        self.assertTrue(openai_tools)
        self.assertTrue(all(item["strict"] for item in openai_tools))
        self.assertTrue(all(item["parameters"]["additionalProperties"] is False for item in openai_tools))

        def check_no_additional_properties(value):
            if isinstance(value, dict):
                self.assertNotIn("additionalProperties", value)
                for nested in value.values():
                    check_no_additional_properties(nested)
            elif isinstance(value, list):
                for nested in value:
                    check_no_additional_properties(nested)

        check_no_additional_properties(room._gemini_tool_config())

    def test_github_status_command_reports_only_fixed_branch(self):
        import github_bridge
        import room

        captured = []
        with (
            patch.object(github_bridge, "verify_connection", return_value="a" * 40),
            patch.object(room, "add_message", side_effect=lambda sender, content: captured.append((sender, content))),
        ):
            self.assertTrue(room.handle_command("/github"))

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][0], "SYSTEM")
        self.assertIn("bridge/kaitun-draco-room", captured[0][1])
        self.assertNotIn("main", captured[0][1])

    def test_github_status_command_hides_connection_error_details(self):
        import github_bridge
        import room

        captured = []
        with (
            patch.object(github_bridge, "verify_connection", side_effect=RuntimeError("secret detail")),
            patch.object(room, "add_message", side_effect=lambda sender, content: captured.append((sender, content))),
        ):
            self.assertTrue(room.handle_command("/github"))

        self.assertEqual(len(captured), 1)
        self.assertIn("python setup_github.py --replace", captured[0][1])
        self.assertNotIn("secret detail", captured[0][1])

    def test_github_tool_dispatch_rejects_unknown_tool(self):
        import room
        with self.assertRaisesRegex(ValueError, "khong duoc phep"):
            room._execute_github_tool("github_delete_repository", {})

    def test_github_tool_dispatch_requires_exact_arguments(self):
        import room
        with self.assertRaisesRegex(ValueError, "Tham so"):
            room._execute_github_tool("github_read_file", {"path": "room.py", "ref": "main"})

    def test_offline_checks_use_isolated_home_and_environment(self):
        import github_bridge
        import os
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            (root / "sample.py").write_text("VALUE = 1\\n", encoding="utf-8")
            calls = []

            def fake_run(command, **kwargs):
                calls.append((command, kwargs))
                return None

            with patch.object(github_bridge.subprocess, "run", side_effect=fake_run):
                github_bridge.run_offline_checks(root)

            self.assertEqual(len(calls), 2)
            for command, kwargs in calls:
                self.assertEqual(command[0], sys.executable)
                self.assertIn("-s", command)
                self.assertEqual(kwargs["env"]["HOME"], str(root / ".candidate-home"))
                self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
                self.assertNotIn("GITHUB_TOKEN", kwargs["env"])

    def test_candidate_checks_use_supplied_remote_snapshot(self):
        import github_bridge

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            (root / "budget.py").write_text("VALUE = 'local-stale'\n", encoding="utf-8")
            candidate_test = (
                "import unittest\nimport budget\n"
                "class SnapshotTests(unittest.TestCase):\n"
                "    def test_remote_snapshot(self):\n"
                "        self.assertEqual(budget.VALUE, 'remote-base')\n"
            )
            github_bridge.run_candidate_checks(
                {},
                project_root=root,
                source_files={
                    "budget.py": b"VALUE = 'remote-base'\n",
                    "tests/test_budget_and_ai.py": candidate_test.encode("utf-8"),
                },
            )

    def test_candidate_checks_overlay_candidate_source_and_tests(self):
        import github_bridge

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            (root / "budget.py").write_text("VALUE = 'old'\n", encoding="utf-8")
            (root / "tests" / "test_candidate.py").write_text(
                "import unittest\nimport budget\n"
                "class CandidateTests(unittest.TestCase):\n"
                "    def test_candidate_version(self):\n"
                "        self.assertEqual(budget.VALUE, 'old')\n",
                encoding="utf-8",
            )
            candidate_test = (
                "import unittest\nimport budget\n"
                "class CandidateTests(unittest.TestCase):\n"
                "    def test_candidate_version(self):\n"
                "        self.assertEqual(budget.VALUE, 'candidate')\n"
            )
            github_bridge.run_candidate_checks({
                "kaitun-draco-room/budget.py": b"VALUE = 'candidate'\n",
                "kaitun-draco-room/tests/test_budget_and_ai.py": candidate_test.encode("utf-8"),
            }, project_root=root)


class OfflineAIFallbackTests(unittest.TestCase):
    def test_local_endpoint_rejects_non_loopback_hosts(self):
        import offline_ai
        with patch.dict("os.environ", {
            "KDR_LOCAL_AI_URL": "http://example.com/v1/chat/completions"
        }):
            with self.assertRaisesRegex(RuntimeError, "chính điện thoại"):
                offline_ai._configuration()

    def test_local_endpoint_and_model_are_configurable(self):
        import offline_ai
        with patch.dict("os.environ", {
            "KDR_LOCAL_AI_URL": "http://127.0.0.1:9090/v1/chat/completions",
            "KDR_LOCAL_MODEL": "qwen-local",
            "KDR_LOCAL_TIMEOUT": "30",
        }):
            self.assertEqual(
                offline_ai._configuration(),
                ("http://127.0.0.1:9090/v1/chat/completions", "qwen-local", 30),
            )

    def test_local_default_timeout_allows_slow_mobile_inference(self):
        import offline_ai
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(offline_ai._configuration()[2], 240)

    def test_local_reply_uses_loopback_and_does_not_require_api_key(self):
        import offline_ai
        from unittest.mock import patch
        from io import BytesIO

        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, limit):
                return json.dumps({
                    "choices": [{
                        "message": {"content": "Xin chào Đại ca từ model cục bộ."}
                    }]
                }).encode("utf-8")

        with patch.dict("os.environ", {
            "KDR_LOCAL_AI_URL": "http://127.0.0.1:8080/v1/chat/completions",
            "KDR_LOCAL_MODEL": "test-local",
        }), patch.object(offline_ai, "_conversation", return_value=[
            {"role": "user", "content": "Xin chào"}
        ]), patch.object(offline_ai, "_ensure_local_server"), \
             patch.object(offline_ai.urllib.request, "urlopen", return_value=FakeResponse()) as urlopen:
            answer, elapsed = offline_ai.ask("openai")

        self.assertEqual(answer, "Xin chào Đại ca từ model cục bộ.")
        self.assertGreaterEqual(elapsed, 0)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8080/v1/chat/completions")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "test-local")
        self.assertEqual(payload["messages"][-1]["content"], "Xin chào")
        self.assertNotIn("Authorization", request.headers)

    def test_worker_uses_separate_local_personas_when_cloud_fails(self):
        import queue
        import threading
        import room

        original_queue = room.task_queue
        original_stop = room.stop_event
        room.task_queue = queue.Queue()
        room.stop_event = threading.Event()
        room.task_queue.put("Tin nhắn offline")
        room.task_queue.put(None)
        captured = []
        try:
            with patch.object(room, "ask_chatgpt", side_effect=RuntimeError("offline")), \
                 patch.object(room, "ask_gemini", side_effect=RuntimeError("offline")), \
                 patch.object(room.offline_ai, "ask", side_effect=[
                     ("Trả lời cục bộ GPT", 0.3),
                     ("Trả lời cục bộ Gemini", 0.4),
                 ]) as local_ask, \
                 patch.object(room, "add_message",
                              side_effect=lambda sender, content: captured.append((sender, content))):
                room._ai_worker()
            self.assertEqual(local_ask.call_args_list[0].args, ("openai",))
            self.assertEqual(local_ask.call_args_list[1].args, ("gemini",))
            self.assertIn(("GPT_LOCAL", "Trả lời cục bộ GPT"), captured)
            self.assertIn(("GEMINI_LOCAL", "Trả lời cục bộ Gemini"), captured)
        finally:
            room.task_queue = original_queue
            room.stop_event = original_stop


class OfflineInstallerTests(unittest.TestCase):
    def test_installer_script_exists_and_contains_safe_offline_defaults(self):
        script = ROOT / "setup_offline_termux.sh"
        self.assertTrue(script.is_file())
        text = script.read_text(encoding="utf-8")
        self.assertIn("Qwen3-0.6B-Q4_K_M.gguf", text)
        self.assertIn("llama-server", text)
        self.assertIn("pkg install -y llama-cpp", text)
        self.assertIn("llama-server", text)
        self.assertNotIn("cmake --build", text)
        self.assertIn("https://huggingface.co/SandLogicTechnologies/Qwen3-GGUF/resolve/main/", text)


    def test_termux_packaged_server_is_preferred_when_available(self):
        import offline_ai

        with tempfile.TemporaryDirectory() as temp:
            prefix = Path(temp)
            packaged = prefix / "bin" / "llama-server"
            packaged.parent.mkdir()
            packaged.write_text("binary-placeholder", encoding="utf-8")
            packaged.chmod(0o755)
            with patch.dict("os.environ", {"PREFIX": str(prefix)}, clear=True):
                self.assertEqual(offline_ai._default_server_binary(), packaged)

    def test_explicit_server_override_wins_over_termux_package(self):
        import offline_ai

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            override = root / "custom-server"
            override.write_text("binary-placeholder", encoding="utf-8")
            with patch.dict("os.environ", {
                "PREFIX": str(root / "prefix"),
                "KDR_LLAMA_SERVER_BIN": str(override),
            }, clear=True):
                self.assertEqual(offline_ai._default_server_binary(), override)

    def test_ensure_local_server_starts_llama_cpp_when_not_running(self):
        import offline_ai
        from unittest.mock import patch
        import os

        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            server = home / "llama-server"
            model = home / "model.gguf"
            server.write_text("binary-placeholder", encoding="utf-8")
            model.write_bytes(b"model-placeholder")
            log_dir = home / ".local" / "state" / "kaitun-draco-room"

            with patch.object(offline_ai.Path, "home", return_value=home), \
                 patch.dict("os.environ", {
                     "KDR_LLAMA_SERVER_BIN": str(server),
                     "KDR_LOCAL_MODEL_PATH": str(model),
                     "KDR_LOCAL_STARTUP_TIMEOUT": "10",
                 }), \
                 patch.object(offline_ai, "_is_server_healthy",
                              side_effect=[False, False, True]), \
                 patch.object(offline_ai.subprocess, "Popen") as popen, \
                 patch.object(offline_ai.time, "sleep"):
                offline_ai._ensure_local_server(
                    "http://127.0.0.1:8080/v1/chat/completions",
                    "test-local-model",
                    60,
                )

            args = popen.call_args.args[0]
            self.assertIn("--alias", args)
            self.assertIn("test-local-model", args)
            self.assertIn(str(model), args)
            self.assertTrue((log_dir / "llama-server.log").is_file())


class ShellCommandInstallTests(unittest.TestCase):
    def test_generated_shell_functions_pass_bash_syntax(self):
        import room
        import shutil
        import subprocess

        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not available on this platform")
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.object(room.Path, "home", return_value=home), patch("builtins.print"):
                room.install_shell_commands()
            for filename in (".bashrc", ".bash_profile"):
                subprocess.run([bash, "-n", str(home / filename)], check=True)


    def test_shell_commands_use_current_room_path_and_replace_stale_path(self):
        import room

        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            stale = "/data/data/com.termux/files/home/kaitun-draco-room/room.py"
            old_block = (
                "# >>> KAITUN DRACO AI ROOM COMMANDS >>>\n"
                f'/menu() {{ python "{stale}" --menu; }}\n'
                f'/chat() {{ python "{stale}" --chat; }}\n'
                f'/lichsu() {{ python "{stale}" --history; }}\n'
                "# <<< KAITUN DRACO AI ROOM COMMANDS <<<\n"
            )
            for filename in (".bashrc", ".bash_profile"):
                (home / filename).write_text(old_block + "echo startup\n", encoding="utf-8")

            with patch.object(room.Path, "home", return_value=home):
                room.install_shell_commands()

            expected = str(Path(room.__file__).resolve())
            for filename in (".bashrc", ".bash_profile"):
                content = (home / filename).read_text(encoding="utf-8")
                self.assertIn(expected, content)
                self.assertNotIn(stale, content)
                self.assertIn("echo startup", content)
                self.assertEqual(content.count("# >>> KAITUN DRACO AI ROOM COMMANDS >>>"), 1)


if __name__ == "__main__":
    unittest.main()


class ChatMessageDeletionTests(unittest.TestCase):
    def setUp(self):
        import storage
        self.storage = storage
        self.temp = tempfile.TemporaryDirectory()
        self.original_path = storage.DB_PATH
        storage.DB_PATH = Path(self.temp.name) / "room.sqlite3"
        storage.initialize()

    def tearDown(self):
        self.storage.DB_PATH = self.original_path
        self.temp.cleanup()

    def test_delete_latest_gpt_only_preserves_older_gpt_and_gemini(self):
        self.storage.save_message("GPT", "GPT cũ")
        self.storage.save_message("GEMINI", "Gemini mới")
        self.storage.save_message("GPT", "GPT mới")
        self.assertEqual(self.storage.delete_latest_message(("GPT", "GPT_LOCAL")), 1)
        rows = self.storage.get_history()
        self.assertEqual([row["content"] for row in rows], ["GPT cũ", "Gemini mới"])

    def test_delete_latest_gemini_local_alias(self):
        self.storage.save_message("GEMINI", "Gemini cloud cũ")
        self.storage.save_message("GEMINI_LOCAL", "Gemini local mới")
        self.assertEqual(self.storage.delete_latest_message(("GEMINI", "GEMINI_LOCAL")), 1)
        rows = self.storage.get_history()
        self.assertEqual([row["content"] for row in rows], ["Gemini cloud cũ"])

    def test_clear_history_removes_every_message(self):
        self.storage.save_message("YOU", "Xin chào")
        self.storage.save_message("GPT", "Chào Đại ca")
        self.assertEqual(self.storage.clear_history(), 2)
        self.assertEqual(self.storage.get_history(), [])


class VietnameseDialogInputTests(unittest.TestCase):
    def test_vietnamese_command_uses_native_dialog_and_preserves_accents(self):
        import room
        from unittest.mock import patch
        class FakeInput:
            text = "/tiengviet"
        original_box = room.chat_box
        original_app = room.app
        room.chat_box = FakeInput()
        room.app = None
        fake_result = type("Result", (), {
            "returncode": 0,
            "stdout": json.dumps({"code": 0, "text": "Đại ca cần trợ giúp ê ắ ừ"}),
        })()
        try:
            with patch.object(room.subprocess, "run", return_value=fake_result) as run:
                room._open_vietnamese_dialog()
                run.assert_called_once()
            self.assertEqual(room.chat_box.text, "Đại ca cần trợ giúp ê ắ ừ")
        finally:
            room.chat_box = original_box
            room.app = original_app


class TermuxSourceZipTests(unittest.TestCase):
    def test_filezip_includes_source_and_excludes_credentials_and_database(self):
        import zipfile
        import room

        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / "project").mkdir()
            (home / "project" / "sample.py").write_text("print('safe')", encoding="utf-8")
            (home / "project" / ".env").write_text("API_KEY=do-not-export", encoding="utf-8")
            (home / "project" / "github_token.txt").write_text("secret-token", encoding="utf-8")
            (home / "project" / "room.sqlite3").write_bytes(b"private-db")
            (home / "project" / "appsettings.json").write_text(
                '{"api_key": "this-is-a-private-secret-value"}', encoding="utf-8"
            )
            (home / "storage" / "downloads").mkdir(parents=True)

            with patch.object(Path, "home", return_value=home), patch.object(
                room, "add_message"
            ) as add_message:
                room._export_termux_source_zip()

            archives = list((home / "storage" / "downloads").glob("Termux-Code-*.zip"))
            self.assertEqual(len(archives), 1)
            with zipfile.ZipFile(archives[0]) as archive:
                names = archive.namelist()
                self.assertIn("project/sample.py", names)
                self.assertFalse(any(name.endswith(".env") for name in names))
                self.assertFalse(any("token" in name.lower() for name in names))
                self.assertFalse(any(name.endswith(".sqlite3") for name in names))
                self.assertNotIn("project/appsettings.json", names)
            add_message.assert_called_once()
