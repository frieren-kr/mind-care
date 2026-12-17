"""회원가입 (POST /auth/signup). 실제 PostgreSQL 전용 스키마에서 실행하고 전체를 롤백한다 (test_auth_db와 같은 방식).

가입 → 바로 로그인 토큰 → /auth/me, 중복 이메일(대소문자 무시)·휴대폰 409, 형식 오류 422, 가입 꺼짐 403,
가입 시도 제한 429. 실패한 가입은 users·user_credentials에 아무것도 남기지 않는다.
"""
from unittest import TestCase
from unittest.mock import patch

from app.auth.config import auth_settings
from app.auth.rate_limit import LoginLimiter
from tests import test_auth_db

PASSWORD = "Signup test password 2026!"


class SignupTests(TestCase):
    def setUp(self):
        # 전용 스키마·마이그레이션·연결 대체는 test_auth_db와 똑같이 (상속하지 않아 그쪽 테스트는 다시 돌지 않는다)
        test_auth_db.AuthDbTests.setUp(self)
        # 가입 시도 제한은 테스트마다 넉넉히 (제한 자체는 test_signup_attempts_are_limited에서)
        limiter = patch("app.auth.rate_limit.signup_limiter", new=LoginLimiter(limit=100, window=600))
        limiter.start()
        self.addCleanup(limiter.stop)

    def count(self, table):
        return self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def signup(self, **changes):
        body = {"name": " 새 보호자 ", "email": "New-User@Example.com ", "phone_number": "010-1234-5678",
                "password": PASSWORD}
        body.update(changes)
        return self.client.post("/auth/signup", json={k: v for k, v in body.items() if v is not ...})

    def test_signup_creates_account_and_logs_in(self):
        users_before = self.count("users")
        response = self.signup()
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["user"]["name"], "새 보호자")
        self.assertEqual(body["user"]["email"], "new-user@example.com")
        self.assertEqual(body["user"]["feed_refresh_days"], 3)
        headers = {"Authorization": "Bearer " + body["access_token"]}
        self.assertEqual(self.client.get("/auth/me", headers=headers).json()["id"], body["user"]["id"])
        self.assertEqual(self.count("users"), users_before + 1)
        stored = self.conn.execute(
            "SELECT u.phone_number, c.password_hash, c.is_active FROM users u JOIN user_credentials c ON c.user_id = u.id"
            " WHERE u.id = %s", (body["user"]["id"],)).fetchone()
        self.assertEqual(stored[0], "01012345678")
        self.assertTrue(stored[1].startswith("$argon2id$"))
        self.assertNotIn(PASSWORD, stored[1])
        self.assertTrue(stored[2])
        # 나중에 같은 비밀번호로 다시 로그인할 수 있다 (대소문자 섞어 입력해도)
        again = self.client.post("/auth/login", json={"email": "NEW-user@example.com", "password": PASSWORD})
        self.assertEqual(again.status_code, 200, again.text)

    def test_phone_is_optional(self):
        response = self.signup(phone_number=None)
        self.assertEqual(response.status_code, 201, response.text)

    def test_duplicate_email_ignores_case_and_leaves_nothing(self):
        users, creds = self.count("users"), self.count("user_credentials")
        for email in ("db-auth@example.com", "DB-Auth@Example.com", "  db-auth@example.com "):
            with self.subTest(email=email):
                response = self.signup(email=email, phone_number=None)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["detail"], "이미 가입된 이메일이에요.")
        self.assertEqual((self.count("users"), self.count("user_credentials")), (users, creds))

    def test_duplicate_phone_is_409(self):
        self.assertEqual(self.signup().status_code, 201)
        response = self.signup(email="second@example.com")
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"], "이미 가입된 휴대폰 번호예요.")

    def test_bad_input_is_422_without_echoing_password(self):
        users = self.count("users")
        for changes in ({"email": "not-an-email"}, {"phone_number": "12345"}, {"name": "   "},
                        {"password": "short"}, {"password": "x" * 129}, {"role": "admin"}, {"email": ...}):
            with self.subTest(changes=changes):
                response = self.signup(**changes)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn(PASSWORD, response.text)
                self.assertNotIn("short", response.text)
        self.assertEqual(self.count("users"), users)

    def test_signup_can_be_turned_off(self):
        with patch.object(auth_settings, "auth_signup_enabled", False):
            response = self.signup()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], "지금은 회원가입을 받지 않아요.")

    def test_signup_attempts_are_limited(self):
        with patch("app.auth.rate_limit.signup_limiter", new=LoginLimiter(limit=2, window=600,
                                                                          message="가입 시도가 많습니다.")):
            codes = [self.signup(email=f"limit{i}@example.com", phone_number=None).status_code for i in range(3)]
        self.assertEqual(codes, [201, 201, 429])
