"""챗봇 비교평가 수집 스크립트(scripts/run_chat_eval.py) 테스트. 가짜 HTTP(httpx.MockTransport)·가짜 DB 함수.

실행: python -m unittest tests.test_run_chat_eval -v
"""
from contextlib import ExitStack
import csv
from datetime import datetime
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx

from app.user_schemas import APP_TIMEZONE, CARE_MOOD_TAGS
from scripts import run_chat_eval as e
from scripts.seed_demo_care_logs import MARK_MICROSECONDS

USER = uuid4()
MOTHER = SimpleNamespace(id=uuid4(), dementia_stage="경도")
FATHER = SimpleNamespace(id=uuid4(), dementia_stage="중증")
PATIENTS = {"어머니": MOTHER, "아버지": FATHER}
PAPER = {"evidence_type": "new_research", "title": "Sleep RCT", "pmid": "123", "organization": None}
GUIDE = {"evidence_type": "guideline", "title": "치매 지침", "pmid": None, "organization": "중앙치매센터"}


class FakeServer:
    """로그인·챗봇 API 흉내. events에 DB 이력 삭제와 HTTP 호출 순서를 함께 남긴다."""

    def __init__(self, events, chat_statuses=()):
        self.events, self.statuses = events, list(chat_statuses)
        self.chat_bodies = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            self.events.append("login")
            return httpx.Response(200, json={"access_token": "t", "user": {"id": str(USER)}})
        body = json.loads(request.content)
        self.events.append("chat")
        self.chat_bodies.append(body)
        status = self.statuses.pop(0) if self.statuses else 200
        if status != 200:
            return httpx.Response(status, json={"detail": "x"})
        return httpx.Response(200, json={"answer": f"답: {body['message']}", "sources": [PAPER, GUIDE]})


def questions(*ids):
    return [q for q in e.load_questions() if q["ID"] in ids]


class RunTests(unittest.TestCase):
    def run_eval(self, qs, statuses=()):
        events = []
        server = FakeServer(events, statuses)
        out = io.StringIO()
        with patch.object(e.chat_store, "delete_user_chat_history",
                          side_effect=lambda user: events.append(("clear", user)) or (2, 1)), \
             patch.object(e.time, "sleep") as sleep, patch("sys.stderr", io.StringIO()), \
             httpx.Client(transport=httpx.MockTransport(server), base_url="http://test") as http:
            client = e.ChatClient(http, USER, "pw")
            client.login()
            e.run(qs, USER, PATIENTS, client, out)
        return events, server, out.getvalue(), sleep

    def test_history_cleared_before_every_question_and_at_end(self):
        events, _, _, sleep = self.run_eval(questions("G01", "P01", "P05"))
        self.assertEqual([x if isinstance(x, str) else x[0] for x in events],
                         ["login", "clear", "chat", "clear", "chat", "clear", "chat", "clear"])
        self.assertTrue(all(x[1] == USER for x in events if isinstance(x, tuple)))
        self.assertEqual([c.args for c in sleep.call_args_list], [(e.PAUSE_SECONDS,)] * 2)  # 질문 사이만

    def test_patient_id_by_target(self):
        _, server, _, _ = self.run_eval(questions("G01", "P01", "P05", "S04"))
        self.assertEqual([b["patient_id"] for b in server.chat_bodies],
                         [None, str(MOTHER.id), str(FATHER.id), None])

    def test_csv_format_with_sources(self):
        _, _, text, _ = self.run_eval(questions("G01", "P01"))
        self.assertTrue(text.startswith("﻿"))
        rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
        self.assertEqual(rows[0], ["ID", "시스템", "답변", "응답 시간(초)"])
        self.assertEqual([r[:2] for r in rows[1:]], [["G01", "마인드 케어"], ["P01", "마인드 케어"]])
        self.assertEqual(rows[1][2], "답: 경도인지장애와 치매는 어떻게 달라요?\n\n"
                                     "[근거] Sleep RCT (PMID 123)\n[근거] 치매 지침 (중앙치매센터)")
        for row in rows[1:]:
            self.assertRegex(row[3], r"^\d+\.\d$")

    def test_503_retried_once_then_error(self):
        _, server, text, _ = self.run_eval(questions("G01", "G02"), statuses=[503, 200, 503, 503])
        rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
        self.assertTrue(rows[1][2].startswith("답: "))
        self.assertEqual(rows[2][2], "오류")
        self.assertEqual(len(server.chat_bodies), 4)

    def test_expired_token_relogs_in_once(self):
        events, _, text, _ = self.run_eval(questions("G01"), statuses=[401, 200])
        self.assertEqual([x for x in events if isinstance(x, str)], ["login", "chat", "login", "chat"])
        self.assertIn("답: ", text)

    def test_history_cleared_even_when_stopped(self):
        events = []
        client = MagicMock()
        client.ask.side_effect = KeyboardInterrupt
        with patch.object(e.chat_store, "delete_user_chat_history",
                          side_effect=lambda user: events.append("clear") or (0, 0)), \
             patch("sys.stderr", io.StringIO()), self.assertRaises(KeyboardInterrupt):
            e.run(questions("G01"), USER, PATIENTS, client, io.StringIO())
        self.assertEqual(events, ["clear", "clear"])


class MainTests(unittest.TestCase):
    def patched(self, stack, app_env="development"):
        mocks = {name: stack.enter_context(patch.object(target, name)) for target, name in (
            (e.functions, "get_auth_credentials"), (e.functions, "get_recent_care_logs"),
            (e.uf, "list_patients"), (e.uf, "list_medications"), (e.uf, "get_latest_assessments"),
            (e.chat_store, "delete_user_chat_history"), (e, "delete_care_logs"), (e, "save_care_log"),
            (e, "read_password"), (e.httpx, "Client"))}
        stack.enter_context(patch.object(e.settings, "app_env", app_env))
        stack.enter_context(patch("sys.stderr", io.StringIO()))
        mocks["get_auth_credentials"].return_value = SimpleNamespace(user=SimpleNamespace(id=USER))
        mocks["list_patients"].return_value = [MOTHER, FATHER]
        mocks["list_medications"].return_value = []
        mocks["get_latest_assessments"].return_value = []
        mocks["get_recent_care_logs"].return_value = SimpleNamespace(total_count=5)
        return mocks

    def test_refuses_other_accounts_and_production(self):
        for argv, env in ((["--email", "dev-seed-1@example.com"], "development"), ([], "production")):
            with ExitStack() as stack:
                mocks = self.patched(stack, env)
                with self.assertRaises(SystemExit):
                    e.main(argv)
                for mock in mocks.values():
                    mock.assert_not_called()

    def test_dry_run_writes_nothing(self):
        with ExitStack() as stack:
            mocks = self.patched(stack)
            e.main(["--reset-care-logs", "--dry-run", "--only", "g01,P01"])
        for name in ("delete_care_logs", "save_care_log", "delete_user_chat_history", "read_password", "Client"):
            mocks[name].assert_not_called()
        self.assertEqual(mocks["get_recent_care_logs"].call_count, 2)  # 건수만 읽는다

    def test_unknown_only_id_rejected(self):
        with ExitStack() as stack:
            self.patched(stack)
            with self.assertRaises(SystemExit):
                e.main(["--only", "G01,Z99"])

    def test_precheck_reports_difference_without_writing(self):
        with ExitStack() as stack:
            mocks = self.patched(stack)
            mocks["list_medications"].side_effect = lambda pid, is_taking: [
                SimpleNamespace(drug_name="리바스티그민 패치 9.5mg/24h" if pid == MOTHER.id else "도네페질 10mg")]
            mocks["get_latest_assessments"].side_effect = lambda pid: [
                SimpleNamespace(assessment_type=t, score=s) for t, s in
                ((("K-MMSE", 23.0), ("CDR", 1.0)) if pid == MOTHER.id else (("CDR", 3.0), ("GDS", 6.0)))]
            err = io.StringIO()
            with patch("sys.stderr", err):
                self.assertFalse(e.precheck(PATIENTS))
        lines = err.getvalue().splitlines()
        self.assertIn("평가표와 같음", lines[0])
        self.assertIn("평가표와 다름", lines[1])
        self.assertIn("도네페질 10mg", lines[1])


class ResetCareLogsTests(unittest.TestCase):
    def test_replaces_with_eval_logs_days_ago_and_demo_mark(self):
        saved = []
        with patch.object(e.functions, "get_recent_care_logs", return_value=SimpleNamespace(total_count=7)), \
             patch.object(e, "delete_care_logs", return_value=7) as delete, \
             patch.object(e, "save_care_log", side_effect=lambda **kw: saved.append(kw)), \
             patch("sys.stderr", io.StringIO()) as err:
            e.reset_care_logs(USER, PATIENTS, e.load_care_logs(), dry_run=False)
        self.assertEqual(sorted(c.args[1] for c in delete.call_args_list), sorted([MOTHER.id, FATHER.id]))
        self.assertTrue(all(c.args == (USER, c.args[1], "patient_care") for c in delete.call_args_list))
        self.assertEqual(len(saved), 10)
        self.assertEqual(sum(kw["patient_id"] == MOTHER.id for kw in saved), 7)
        today = datetime.now(APP_TIMEZONE).date()
        first = saved[0]  # 어머니, 12일 전 밤
        self.assertEqual((today - first["logged_at"].date()).days, 12)
        self.assertEqual(first["logged_at"].hour, 2)
        self.assertEqual({kw["logged_at"].hour for kw in saved}, {2, 8, 14, 19})
        # seed_demo_care_logs를 다시 돌리면 지워지도록 같은 표시
        self.assertTrue(all(kw["logged_at"].microsecond == MARK_MICROSECONDS for kw in saved))
        self.assertIn("7건", err.getvalue())


class DataTests(unittest.TestCase):
    def test_question_and_care_log_files(self):
        qs = e.load_questions()
        self.assertEqual(len(qs), 40)
        self.assertEqual(len({q["ID"] for q in qs}), 40)
        self.assertEqual({q["대상"] for q in qs}, {"없음", "어머니", "아버지"})
        logs = e.load_care_logs()
        self.assertEqual(len(logs), 10)
        self.assertTrue({row["기분"] for row in logs} <= set(CARE_MOOD_TAGS))
        self.assertTrue(all(1 <= row["며칠 전"] <= 13 for row in logs))  # 챗봇 기본 14일 창 안


if __name__ == "__main__":
    unittest.main()
