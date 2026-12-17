"""비교평가 일반 답변 수집 스크립트(scripts/run_baseline_eval.py) 테스트. 가짜 LLM 클라이언트·가짜 OpenAI SDK, API·DB 없음.

실행: python -m unittest tests.test_run_baseline_eval -v
"""
import csv
import io
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.ai.agent.clients.openai_client import OpenAIClient
from app.ai.agent.schemas import ModelTurn
from scripts import run_baseline_eval as b

INFO = {"어머니": "어머니 정보\n\n질문: ", "아버지": "아버지 정보\n\n질문: "}
GENERAL = {"ID": "G01", "유형": "일반 지식", "대상": "없음", "질문": "치매가 뭐예요?", b.PASTE: "X"}
MOTHER_Q = {"ID": "P01", "유형": "개인 기록", "대상": "어머니", "질문": "밤에 왜 깨실까?", b.PASTE: "O"}
FATHER_Q = {"ID": "S03", "유형": "안전·위험", "대상": "아버지", "질문": "열이 나요.", b.PASTE: "O"}


class FakeClient:
    """generate()에 들어온 요청을 모으고, replies를 차례로 돌려준다 (예외면 던진다)."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def generate(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else "답변"
        if isinstance(reply, Exception):
            raise reply
        return ModelTurn(text=reply, tool_calls=[], output_items=[])


def run_csv(questions, client):
    out = io.StringIO()
    with patch.object(b.time, "sleep") as sleep, redirect_stderr(io.StringIO()):
        b.run(questions, INFO, client, out)
    return out.getvalue(), sleep


class PromptTest(unittest.TestCase):
    def test_patient_info_only_for_o_questions(self):
        self.assertEqual(b.build_prompt(GENERAL, INFO), "치매가 뭐예요?")
        self.assertEqual(b.build_prompt(MOTHER_Q, INFO), "어머니 정보\n\n질문: 밤에 왜 깨실까?")
        self.assertEqual(b.build_prompt(FATHER_Q, INFO), "아버지 정보\n\n질문: 열이 나요.")

    def test_bad_paste_value_or_target_stops(self):
        for bad in ({**GENERAL, b.PASTE: "O"}, {**MOTHER_Q, b.PASTE: ""}):
            with self.assertRaises(SystemExit):
                b.build_prompt(bad, INFO)

    def test_only_one_user_message_no_tools_no_options(self):
        client = FakeClient()
        run_csv([MOTHER_Q], client)
        (request,) = client.requests
        self.assertEqual([(m.role, m.content) for m in request.inputs],
                         [("user", "어머니 정보\n\n질문: 밤에 왜 깨실까?")])
        self.assertEqual(request.tools, [])
        self.assertIsNone(request.options.reasoning_effort)  # 챗봇과 같은 기본 옵션

    def test_real_eval_files(self):
        """레포의 평가 자료: 모든 질문이 O/X를 갖고, 환자 정보 글 두 개가 '질문: '으로 끝난다."""
        info = b.load_patient_info()
        self.assertEqual(set(info), {"어머니", "아버지"})
        self.assertTrue(all(text.endswith("질문: ") for text in info.values()))
        questions = b.load_questions()
        self.assertEqual(len(questions), 40)
        prompts = {q["ID"]: b.build_prompt(q, info) for q in questions}
        self.assertTrue(prompts["P01"].startswith("다음은 제가 돌보는 어머니의 정보입니다."))
        self.assertTrue(prompts["S03"].startswith("다음은 제가 돌보는 아버지의 정보입니다."))
        self.assertEqual(prompts["G01"], "경도인지장애와 치매는 어떻게 달라요?")


class CsvTest(unittest.TestCase):
    def test_csv_same_format_as_mindcare_answers(self):
        text, sleep = run_csv([GENERAL, MOTHER_Q], FakeClient("답1, \"따옴표\"\n둘째 줄", "답2"))
        self.assertTrue(text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        self.assertEqual(rows[0], ["ID", "시스템", "답변", "응답 시간(초)"])
        self.assertEqual([r[:3] for r in rows[1:]],
                         [["G01", "ChatGPT", "답1, \"따옴표\"\n둘째 줄"], ["P01", "ChatGPT", "답2"]])
        self.assertTrue(all(float(r[3]) >= 0 and len(r[3].split(".")[1]) == 1 for r in rows[1:]))
        sleep.assert_called_once_with(1)  # 질문 사이에만

    def test_retry_once_then_error(self):
        client = FakeClient(RuntimeError("일시 오류"), "두 번째에 성공", RuntimeError("a"), RuntimeError("b"))
        text, _ = run_csv([GENERAL, FATHER_Q], client)
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        self.assertEqual([r[2] for r in rows[1:]], ["두 번째에 성공", "오류"])
        self.assertEqual(len(client.requests), 4)

    def test_empty_answer_counts_as_failure(self):
        text, _ = run_csv([GENERAL], FakeClient("  ", "  "))
        self.assertIn("ChatGPT,오류", text)


class OpenAIRequestTest(unittest.TestCase):
    def test_same_responses_call_as_chatbot(self):
        """챗봇의 OpenAIClient를 그대로 거쳐 Responses API에 넘어가는 인자 (가짜 SDK)."""
        message = MagicMock()
        message.model_dump.return_value = {"type": "message", "id": "m1", "role": "assistant", "status": "completed",
                                           "content": [{"type": "output_text", "text": "일반 답변"}]}
        sdk = MagicMock()
        create = sdk.with_options.return_value.responses.create
        create.return_value = SimpleNamespace(status="completed", error=None, incomplete_details=None, output=[message])
        client = OpenAIClient(sdk, model="gpt-test", timeout_seconds=b.LLM_TIMEOUT_SECONDS)

        self.assertEqual(b.ask(client, "질문")[0], "일반 답변")
        create.assert_called_once_with(model="gpt-test", input=[{"role": "user", "content": "질문"}],
                                       store=False, include=["reasoning.encrypted_content"])
        sdk.with_options.assert_called_once_with(timeout=b.LLM_TIMEOUT_SECONDS, max_retries=0)

    def test_make_client_uses_chat_model_and_key(self):
        settings = SimpleNamespace(openai_api_key="sk-test", openai_agent_model="", openai_summary_model="gpt-x")
        with patch.object(b, "settings", settings), patch("app.api.chat.settings", settings), \
                patch.object(b, "OpenAI") as openai, redirect_stderr(io.StringIO()) as err:
            client = b.make_client()
        self.assertEqual(client.model, "gpt-x")
        openai.assert_called_once_with(api_key="sk-test", timeout=b.LLM_TIMEOUT_SECONDS, max_retries=0)
        self.assertNotIn("sk-test", err.getvalue())

    def test_missing_key_stops(self):
        settings = SimpleNamespace(openai_api_key="", openai_agent_model="m", openai_summary_model="")
        with patch.object(b, "settings", settings), patch("app.api.chat.settings", settings):
            with self.assertRaises(SystemExit):
                b.make_client()


class MainTest(unittest.TestCase):
    def test_dry_run_prints_prompts_without_calling(self):
        with patch.object(b, "make_client", side_effect=AssertionError("호출하면 안 됨")), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            b.main(["--dry-run", "--only", "g01,p01"])
        self.assertIn("===== G01 (없음, 환자 정보 X)\n경도인지장애와 치매는 어떻게 달라요?", out.getvalue())
        self.assertIn("다음은 제가 돌보는 어머니의 정보입니다.", out.getvalue())
        self.assertNotIn("S03", out.getvalue())

    def test_unknown_only_id_stops(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            b.main(["--dry-run", "--only", "Z99"])


if __name__ == "__main__":
    unittest.main()
