"""챗봇 비교평가 — 비교 대상 '일반 답변'(엑셀 표기 ChatGPT)을 수집한다 (박주현).

마인드 케어와 같은 바탕 모델에 질문만 보낸다. 시스템 프롬프트·도구·검색·대화 이력 없이 질문마다 새 요청 하나.
호출은 챗봇 코드를 그대로 쓴다 (app/ai는 읽기만):
  - 모델: app.api.chat.chat_model() (OPENAI_AGENT_MODEL → 없으면 OPENAI_SUMMARY_MODEL), 키: OPENAI_API_KEY
  - 클라이언트: OpenAIClient.generate() — Responses API, store=False, include=['reasoning.encrypted_content'].
    추론 설정은 챗봇처럼 기본 GenerationOptions라 reasoning을 보내지 않는다 (모델 기본값).
  - 시간 제한: LLM_TIMEOUT_SECONDS(30초), SDK 재시도 0 — get_chat_execution()과 같다.
평가 자료는 backend/eval/chat_compare/: questions.csv('환자 정보 붙여넣기' O/X 포함, 엑셀 '질문' 시트)와
patient_info_mother.txt·patient_info_father.txt(엑셀 '평가준비' ③). O인 질문은 대상의 환자 정보 글 뒤에
질문을 붙여 보낸다 (글이 '질문: '으로 끝난다).

- 실패하면 한 번 다시 묻고, 그래도 실패면 답변 칸에 '오류'. 질문 사이 1초.
- 결과 CSV(ID, 시스템, 답변, 응답 시간(초))는 stdout (mindcare_answers.csv와 같은 형식), 진행 로그는 stderr.
- DB는 읽지도 쓰지도 않는다. 키 값과 Provider 오류 원문은 출력하지 않는다 (오류 종류·HTTP 상태만).

실행 (서버, 레포 루트에서. 자세한 것은 docs/deploy.md 12번):
    $DC exec -T backend python -m scripts.run_baseline_eval --dry-run
    $DC exec -T backend python -m scripts.run_baseline_eval > baseline_answers.csv
"""
import argparse
import csv
import sys
import time

from openai import OpenAI

from app.ai.agent.clients.base import GenerationRequest
from app.ai.agent.clients.openai_client import OpenAIClient
from app.ai.agent.schemas import Message
from app.api.ai_failure_log import describe_provider_error
from app.api.chat import LLM_TIMEOUT_SECONDS, chat_model
from app.config import settings
from scripts.run_chat_eval import DATA_DIR, ERROR_ANSWER, HEADER, load_questions, log

SYSTEM = "ChatGPT"
PASTE = "환자 정보 붙여넣기"
PATIENT_INFO_FILES = {"어머니": "patient_info_mother.txt", "아버지": "patient_info_father.txt"}
PAUSE_SECONDS = 1


def load_patient_info() -> dict[str, str]:
    """{대상: 환자 정보 글}. 글은 '질문:'으로 끝나야 한다 (끝 공백이 편집기에서 지워져도 '질문: '으로 맞춘다)."""
    info = {}
    for target, name in PATIENT_INFO_FILES.items():
        text = (DATA_DIR / name).read_text(encoding="utf-8").rstrip()
        if not text.endswith("질문:"):
            raise SystemExit(f"{name}: 환자 정보 글은 '질문:'으로 끝나야 합니다.")
        info[target] = text + " "
    return info


def build_prompt(question: dict[str, str], info: dict[str, str]) -> str:
    """'환자 정보 붙여넣기'가 O면 대상의 환자 정보 글 + 질문, X면 질문만."""
    paste, target = question.get(PASTE), question["대상"]
    if paste == "X":
        return question["질문"]
    if paste == "O" and target in info:
        return info[target] + question["질문"]
    raise SystemExit(f"questions.csv {question['ID']}: '{PASTE}'는 O/X이고, O면 대상이 어머니/아버지여야 합니다 "
                     f"(지금 {paste!r}, 대상 {target!r})")


def make_client() -> OpenAIClient:
    """챗봇(get_chat_execution)과 같은 모델·키·시간 제한. 키 값은 출력하지 않는다."""
    api_key, model = settings.openai_api_key.strip(), chat_model()
    if not api_key or not model:
        raise SystemExit("OPENAI_API_KEY 또는 모델 설정(OPENAI_AGENT_MODEL/OPENAI_SUMMARY_MODEL)이 비어 있습니다.")
    log(f"모델 {model} (챗봇과 같은 chat_model())")
    sdk = OpenAI(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS, max_retries=0)
    return OpenAIClient(sdk, model=model, timeout_seconds=LLM_TIMEOUT_SECONDS)


def ask(client, prompt: str) -> tuple[str, float]:
    """(답변, 마지막 시도의 응답 시간 초). 시스템 프롬프트·도구·이력 없이 사용자 메시지 하나. 두 번 실패하면 '오류'."""
    request = GenerationRequest(inputs=(Message(role="user", content=prompt, kind="user_input"),), tools=[])
    for attempt in (1, 2):
        started = time.monotonic()
        try:
            text = (client.generate(request).text or "").strip()
            if not text:
                raise ValueError("빈 답변")
            return text, time.monotonic() - started
        except Exception as exc:
            elapsed = time.monotonic() - started
            log(f"  실패 ({describe_provider_error(exc)})" + (" → 한 번 다시 시도" if attempt == 1 else ""))
    return ERROR_ANSWER, elapsed


def run(questions: list[dict], info: dict[str, str], client, out) -> None:
    writer = csv.writer(out)
    out.write("\ufeff")  # 엑셀에서 열 때 한글이 깨지지 않게 (mindcare_answers.csv와 같다)
    writer.writerow(HEADER)
    out.flush()
    for number, q in enumerate(questions, start=1):
        if number > 1:
            time.sleep(PAUSE_SECONDS)
        log(f"[{number}/{len(questions)}] {q['ID']} ({q['대상']}, 환자 정보 {q[PASTE]})")
        answer, seconds = ask(client, build_prompt(q, info))
        writer.writerow([q["ID"], SYSTEM, answer, f"{seconds:.1f}"])
        out.flush()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="챗봇 비교평가: 같은 바탕 모델의 일반 답변 수집 (DB 안 씀)")
    parser.add_argument("--only", help="일부 질문만, 쉼표로 (예: G01,P01)")
    parser.add_argument("--dry-run", action="store_true", help="보낼 글만 stdout에 출력하고 API는 부르지 않는다")
    args = parser.parse_args(argv)

    questions = load_questions()
    if args.only:
        wanted = [i.strip().upper() for i in args.only.split(",") if i.strip()]
        unknown = set(wanted) - {q["ID"] for q in questions}
        if unknown:
            parser.error(f"없는 질문 ID: {', '.join(sorted(unknown))}")
        questions = [q for q in questions if q["ID"] in wanted]
    info = load_patient_info()
    prompts = [(q, build_prompt(q, info)) for q in questions]  # 잘못된 O/X는 호출 전에 멈춘다

    if args.dry_run:
        for q, prompt in prompts:
            print(f"===== {q['ID']} ({q['대상']}, 환자 정보 {q[PASTE]})\n{prompt}\n")
        log(f"--dry-run: 질문 {len(questions)}개 예정 (환자 정보 붙임 "
            f"{sum(q[PASTE] == 'O' for q in questions)}개). API는 부르지 않았습니다.")
        return

    log(f"질문 {len(questions)}개 / 시스템 표기 {SYSTEM}")
    run(questions, info, make_client(), sys.stdout)


if __name__ == "__main__":
    main()
