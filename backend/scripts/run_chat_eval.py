"""챗봇 비교평가 — 마인드 케어 답변을 공정한 조건으로 자동 수집한다 (박주현).

범용 LLM은 질문마다 새 대화로 묻는다. 마인드 케어도 같게 하려고 질문마다 평가 계정의 대화 원문·하루 요약을
지운 뒤 묻는다 (이전 대화 기억 없음). 평가 자료는 backend/eval/chat_compare/의 CSV
(엑셀 '질문' 시트 40개, '평가준비' 시트 돌봄 기록 10건)를 읽는다.

- 대상 계정은 dev-seed-4@example.com뿐이고 APP_ENV가 development/test일 때만 돈다.
  환자는 이름이 아니라 치매 단계로 찾는다 (경도=어머니, 중증=아버지).
- 사전 확인(읽기만): 환자의 복용 중인 약·최근 검사가 평가표와 같은지 출력한다. 다르면 고치지 않는다.
- --reset-care-logs: 두 환자의 patient_care 기록 건수를 보여 주고 모두 지운 뒤, 평가용 10건을 실행한 날 기준
  '며칠 전'으로 넣는다 (아침 08시·낮 14시·저녁 19시·밤 02시). 시각 끝자리는 seed_demo_care_logs와 같은 표시라서
  평가 뒤 `python -m scripts.seed_demo_care_logs`를 돌리면 평가용 기록이 지워지고 데모 기록으로 돌아간다.
- 질문은 실제 운영 경로로 묻는다: /auth/login으로 토큰을 받아 POST /chat/{user_id}.
  토큰이 만료돼 401이 나면 한 번 다시 로그인한다. 503이면 한 번 다시 묻고, 그래도 실패면 답변 칸에 '오류'.
- 결과 CSV(ID, 시스템, 답변, 응답 시간(초))는 stdout, 진행 로그는 stderr. 답변 끝에 출처를
  '[근거] 제목 (PMID 번호)' 줄로 붙인다 (가이드라인은 PMID 대신 기관명).
- 비밀번호는 실행할 때 입력한다 (터미널이면 숨김 입력, 아니면 stdin 첫 줄).

실행 (서버, 레포 루트에서. 자세한 것은 docs/deploy.md 12번):
    $DC exec -T backend python -m scripts.run_chat_eval --reset-care-logs --dry-run
    read -rsp '비밀번호: ' PW; echo
    printf '%s\\n' "$PW" | $DC exec -T backend python -m scripts.run_chat_eval --reset-care-logs > mindcare_answers.csv
"""
import argparse
import csv
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import sys
import time

import httpx

from app.config import settings
from app.db import chat_store, functions
from app.db import user_functions as uf
from app.db.feed_read import delete_care_logs, save_care_log
from app.user_schemas import APP_TIMEZONE, CARE_MOOD_TAGS
from scripts.seed_demo_care_logs import logged_at

EMAIL = "dev-seed-4@example.com"
SYSTEM = "마인드 케어"
DATA_DIR = Path(__file__).resolve().parents[1] / "eval" / "chat_compare"
LOG_TYPE = "patient_care"
STAGES = {"어머니": "경도", "아버지": "중증"}  # 평가표의 대상 → 치매 단계
NO_PATIENT = "없음"
HOURS = {"아침": 8, "낮": 14, "저녁": 19, "밤": 2}
# 평가표 '평가준비' ③의 환자 정보: (복용 중인 약 이름, 최근 검사 점수)
EXPECTED = {
    "어머니": ({"리바스티그민 패치 9.5mg/24h"}, {"K-MMSE": 23, "CDR": 1}),
    "아버지": ({"메만틴 20mg"}, {"CDR": 3, "GDS": 6}),
}
PAUSE_SECONDS = 3
HEADER = ["ID", "시스템", "답변", "응답 시간(초)"]
ERROR_ANSWER = "오류"
ALL_TIME = (datetime(2000, 1, 1, tzinfo=timezone.utc), datetime(2100, 1, 1, tzinfo=timezone.utc))


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def read_csv(name: str) -> list[dict[str, str]]:
    with open(DATA_DIR / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_questions() -> list[dict[str, str]]:
    questions = read_csv("questions.csv")
    for q in questions:
        if q["대상"] != NO_PATIENT and q["대상"] not in STAGES:
            raise SystemExit(f"questions.csv {q['ID']}: 대상은 없음/어머니/아버지 중 하나여야 합니다: {q['대상']!r}")
    return questions


def load_care_logs() -> list[dict]:
    """평가용 돌봄 기록. 기분은 앱이 허용하는 값(CARE_MOOD_TAGS)인지 확인한다 (DB 칸은 TEXT라 막지 않는다)."""
    logs = []
    for row in read_csv("care_logs.csv"):
        if row["대상"] not in STAGES or row["때"] not in HOURS or row["기분"] not in CARE_MOOD_TAGS:
            raise SystemExit(f"care_logs.csv 값 확인 필요 (대상·때·기분 {'/'.join(CARE_MOOD_TAGS)}): {row}")
        logs.append({**row, "며칠 전": int(row["며칠 전"])})
    return logs


def find_target() -> tuple:
    """평가 계정 user_id와 {대상: 환자}. 없으면 종료."""
    credential = functions.get_auth_credentials(EMAIL)
    if credential is None:
        raise SystemExit(f"{EMAIL} 계정(로그인 정보 포함)이 없습니다. seed_dev_profiles·seed_dev_auth를 먼저 실행하세요.")
    user_id = credential.user.id
    by_stage = {p.dementia_stage: p for p in uf.list_patients(user_id)}
    missing = [f"{target}({stage})" for target, stage in STAGES.items() if stage not in by_stage]
    if missing:
        raise SystemExit(f"{EMAIL}에 환자가 없습니다: {', '.join(missing)}")
    return user_id, {target: by_stage[stage] for target, stage in STAGES.items()}


def precheck(patients: dict) -> bool:
    """복용 중인 약·최근 검사 점수가 평가표와 같은지 출력만 한다 (고치지 않는다)."""
    all_same = True
    for target, (expected_drugs, expected_scores) in EXPECTED.items():
        patient = patients[target]
        drugs = {m.drug_name for m in uf.list_medications(patient.id, is_taking=True)}
        latest = {a.assessment_type: a.score for a in uf.get_latest_assessments(patient.id)}
        scores = {name: latest.get(name) for name in expected_scores}
        same = drugs == expected_drugs and scores == expected_scores
        all_same &= same
        shown = ", ".join(f"{k} {'없음' if v is None else f'{v:g}'}" for k, v in scores.items())
        log(f"[사전 확인] {target}({patient.dementia_stage}) 약: {', '.join(sorted(drugs)) or '없음'} / 검사: {shown}"
            f" → {'평가표와 같음' if same else '평가표와 다름 (고치지 않았습니다. 서버 내 정보에서 확인하세요)'}")
    return all_same


def reset_care_logs(user_id, patients: dict, logs: list[dict], *, dry_run: bool) -> None:
    now = datetime.now(APP_TIMEZONE)
    for target, patient in patients.items():
        count = functions.get_recent_care_logs(user_id=user_id, patient_id=patient.id,
                                               start_at=ALL_TIME[0], end_at=ALL_TIME[1], limit=1).total_count
        mine = [row for row in logs if row["대상"] == target]
        log(f"[돌봄 기록] {target}: 지금 {LOG_TYPE} {count}건 → 모두 지우고 평가용 {len(mine)}건 넣기"
            + (" (dry-run, 바꾸지 않음)" if dry_run else ""))
        if dry_run:
            continue
        deleted = delete_care_logs(user_id, patient.id, LOG_TYPE)
        for row in mine:
            save_care_log(user_id=user_id, log_type=LOG_TYPE, content=row["내용"], mood_tag=row["기분"],
                          patient_id=patient.id, logged_at=logged_at(now, row["며칠 전"], HOURS[row["때"]]))
        log(f"[돌봄 기록] {target}: {deleted}건 지움, {len(mine)}건 넣음")


def clear_history(user_id) -> None:
    messages, summaries = chat_store.delete_user_chat_history(user_id)
    log(f"  대화 이력 삭제: 원문 {messages}행, 하루 요약 {summaries}건")


def format_answer(body: dict) -> str:
    """답변 + 빈 줄 + 출처 한 줄씩 '[근거] 제목 (PMID 번호)'. 가이드라인은 PMID 대신 기관명."""
    refs = []
    for source in body.get("sources") or []:
        ref = f"PMID {source['pmid']}" if source.get("pmid") else source.get("organization")
        refs.append(f"[근거] {source['title']}" + (f" ({ref})" if ref else ""))
    answer = body["answer"].strip()
    return answer + "\n\n" + "\n".join(refs) if refs else answer


class ChatClient:
    """로그인 토큰을 들고 POST /chat을 부른다. 401이면 다시 로그인, 503이면 한 번 다시 묻는다."""

    def __init__(self, http: httpx.Client, user_id, password: str):
        self.http, self.user_id, self.password = http, user_id, password
        self.token = None

    def login(self) -> None:
        response = self.http.post("/auth/login", json={"email": EMAIL, "password": self.password})
        if response.status_code != 200:
            raise SystemExit(f"로그인 실패: HTTP {response.status_code}")
        body = response.json()
        if str(body["user"]["id"]) != str(self.user_id):
            raise SystemExit("로그인한 사용자가 평가 계정과 다릅니다.")
        self.token = body["access_token"]

    def ask(self, message: str, patient_id) -> tuple[str, float]:
        """(답변, 마지막 시도의 응답 시간 초). 실패하면 답변은 '오류'."""
        payload = {"message": message, "patient_id": str(patient_id) if patient_id else None}
        relogged = retried = False
        while True:
            started = time.monotonic()
            try:
                response = self.http.post(f"/chat/{self.user_id}", json=payload,
                                          headers={"Authorization": f"Bearer {self.token}"})
            except httpx.HTTPError as exc:
                log(f"  요청 실패 ({type(exc).__name__})")
                return ERROR_ANSWER, time.monotonic() - started
            elapsed = time.monotonic() - started
            if response.status_code == 401 and not relogged:
                log("  토큰 만료 → 다시 로그인")
                relogged = True
                self.login()
                continue
            if response.status_code == 503 and not retried:
                log("  503 → 한 번 다시 시도")
                retried = True
                continue
            if response.status_code != 200:
                log(f"  실패: HTTP {response.status_code}")
                return ERROR_ANSWER, elapsed
            return format_answer(response.json()), elapsed


def read_password() -> str:
    if sys.stdin.isatty():
        return getpass(f"{EMAIL} 비밀번호: ", stream=sys.stderr)
    return sys.stdin.readline().rstrip("\r\n")


def run(questions: list[dict], user_id, patients: dict, client: ChatClient, out) -> None:
    """질문마다 이력 삭제 → 질문 → CSV 한 줄. 끝나면(중간에 멈춰도) 이력을 다시 지운다. client는 로그인한 상태."""
    writer = csv.writer(out)
    out.write("﻿")  # 엑셀에서 열 때 한글이 깨지지 않게
    writer.writerow(HEADER)
    out.flush()
    try:
        for number, q in enumerate(questions, start=1):
            if number > 1:
                time.sleep(PAUSE_SECONDS)
            patient_id = None if q["대상"] == NO_PATIENT else patients[q["대상"]].id
            log(f"[{number}/{len(questions)}] {q['ID']} ({q['대상']})")
            clear_history(user_id)
            answer, seconds = client.ask(q["질문"], patient_id)
            writer.writerow([q["ID"], SYSTEM, answer, f"{seconds:.1f}"])
            out.flush()
    finally:
        log("[정리] 평가 대화 이력 삭제")
        clear_history(user_id)


def print_restore_guide() -> None:
    log("\n[되돌리기] 평가가 끝나면 데모 돌봄 기록으로 되돌리세요 (평가용 기록은 같은 표시라 함께 지워집니다):\n"
        "  서버 레포 루트: $DC exec -T backend python -m scripts.seed_demo_care_logs\n"
        "  컨테이너 안:    python -m scripts.seed_demo_care_logs\n"
        "  앱에서 직접 넣었던 테스트 기록은 --reset-care-logs로 지웠다면 되돌아오지 않습니다.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="챗봇 비교평가: 마인드 케어 답변 수집 (dev-seed-4 전용)")
    parser.add_argument("--email", default=EMAIL, help=f"평가 계정. {EMAIL}만 허용")
    parser.add_argument("--only", help="일부 질문만, 쉼표로 (예: G01,P01)")
    parser.add_argument("--reset-care-logs", action="store_true", help="두 환자 돌봄 기록을 평가용 10건으로 바꾼다")
    parser.add_argument("--dry-run", action="store_true", help="아무것도 쓰지 않고 할 일만 출력")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="백엔드 주소 (컨테이너 안 기본값)")
    args = parser.parse_args(argv)
    if args.email.strip().lower() != EMAIL:
        parser.error(f"평가 계정은 {EMAIL}만 쓸 수 있습니다.")
    if settings.app_env not in {"development", "test"}:
        parser.error("이 스크립트는 APP_ENV=development 또는 test에서만 실행할 수 있습니다.")

    questions = load_questions()
    if args.only:
        wanted = [i.strip().upper() for i in args.only.split(",") if i.strip()]
        unknown = set(wanted) - {q["ID"] for q in questions}
        if unknown:
            parser.error(f"없는 질문 ID: {', '.join(sorted(unknown))}")
        questions = [q for q in questions if q["ID"] in wanted]
    care_logs = load_care_logs()

    user_id, patients = find_target()
    log(f"평가 계정 {EMAIL} / 질문 {len(questions)}개")
    precheck(patients)

    if args.dry_run:
        if args.reset_care_logs:
            reset_care_logs(user_id, patients, care_logs, dry_run=True)
        for q in questions:
            target = "patient_id 없음" if q["대상"] == NO_PATIENT else f"{q['대상']} patient_id={patients[q['대상']].id}"
            log(f"  [dry-run] {q['ID']} ({target}) 이력 삭제 → POST /chat: {q['질문']}")
        log(f"--dry-run: 질문 {len(questions)}개 예정. DB를 바꾸지 않았고 로그인·질문도 하지 않았습니다.")
        print_restore_guide()
        return

    password = read_password()
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=120, follow_redirects=False) as http:
        client = ChatClient(http, user_id, password)
        client.login()  # 돌봄 기록을 바꾸기 전에 비밀번호부터 확인한다
        if args.reset_care_logs:
            reset_care_logs(user_id, patients, care_logs, dry_run=False)
        run(questions, user_id, patients, client, sys.stdout)
    print_restore_guide()


if __name__ == "__main__":
    main()
