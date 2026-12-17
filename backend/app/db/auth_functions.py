"""인증 전용 DB 구현. 외부 호출자는 functions.py 관문으로 접근한다."""
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row

from app.auth_schemas import AuthUser
from app.db.connection import get_connection
from app.user_schemas import UserIn, normalize_email


class SignupConflict(ValueError):
    """이메일 또는 휴대폰 번호가 이미 가입돼 있다."""


@dataclass(frozen=True)
class AuthCredential:
    user: AuthUser
    password_hash: str = field(repr=False)
    is_active: bool


def _aware(*values: datetime) -> None:
    if any(value.tzinfo is None or value.utcoffset() is None for value in values):
        raise ValueError("인증 시각에는 시간대가 필요합니다.")


def get_auth_credentials(email: str) -> AuthCredential | None:
    email = normalize_email(email)
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT u.id, u.name, u.email, u.feed_refresh_days, c.password_hash, c.is_active
              FROM users u JOIN user_credentials c ON c.user_id = u.id
             WHERE lower(btrim(u.email)) = %s
        """, (email,))
        row = cur.fetchone()
    if row is None:
        return None
    return AuthCredential(AuthUser.model_validate(row), row["password_hash"], row["is_active"])


def create_user_with_credentials(user: UserIn, *, password_hash: str, created_at: datetime) -> AuthUser:
    """회원가입 — users와 user_credentials를 한 트랜잭션으로 만든다 (둘 중 하나만 저장되는 일이 없게).

    password_changed_at은 DB now()가 아니라 앱 서버 시각(created_at)으로 넣는다. 가입 직후 로그인 세션의
    created_at(앱 서버 시각)보다 늦으면 create_auth_session이 거부하기 때문이다.
    이메일은 대소문자·앞뒤 공백을 무시하고 중복을 막는다 (users의 UNIQUE는 대소문자를 구분한다).

    Raises:
        SignupConflict: 같은 이메일 또는 휴대폰 번호가 이미 있다.
    """
    _aware(created_at)
    if not password_hash or not password_hash.strip():
        raise ValueError("비밀번호 해시가 비었습니다.")
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        # 같은 이메일 동시 가입을 막는다 (트랜잭션 끝에 풀린다)
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (user.email,))
        cur.execute("SELECT 1 FROM users WHERE lower(btrim(email)) = %s", (user.email,))
        if cur.fetchone() is not None:
            raise SignupConflict("이미 가입된 이메일이에요.")
        try:
            cur.execute("""
                INSERT INTO users (name, email, phone_number)
                VALUES (%(name)s, %(email)s, %(phone_number)s)
                RETURNING id, name, email, feed_refresh_days
            """, user.model_dump())
        except UniqueViolation as error:
            field_name = "휴대폰 번호" if "phone" in (error.diag.constraint_name or "") else "이메일"
            raise SignupConflict(f"이미 가입된 {field_name}예요.") from None
        row = cur.fetchone()
        cur.execute("""
            INSERT INTO user_credentials (user_id, password_hash, password_changed_at, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s)
        """, (row["id"], password_hash, created_at, created_at, created_at))
    return AuthUser.model_validate(row)


def create_auth_session(
    user_id: UUID, session_id: UUID, *, password_hash: str,
    created_at: datetime, expires_at: datetime,
) -> bool:
    """검증한 해시·활성 상태를 잠금 아래 재확인하고 세션 생성. 변경됐으면 False."""
    _aware(created_at, expires_at)
    if expires_at <= created_at:
        raise ValueError("세션 만료는 생성 시각 이후여야 합니다.")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT password_hash, is_active, password_changed_at
              FROM user_credentials WHERE user_id = %s FOR UPDATE
        """, (user_id,))
        row = cur.fetchone()
        if row is None or row[0] != password_hash or not row[1] or row[2] > created_at:
            return False
        cur.execute("""
            INSERT INTO auth_sessions (id, user_id, created_at, expires_at)
            VALUES (%s, %s, %s, %s)
        """, (session_id, user_id, created_at, expires_at))
    return True


def get_auth_session_user(user_id: UUID, session_id: UUID, *, reference_time: datetime) -> AuthUser | None:
    """세션 소유·만료·폐기·비밀번호 변경·계정 활성 상태를 함께 검사한다."""
    _aware(reference_time)
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT u.id, u.name, u.email, u.feed_refresh_days
              FROM auth_sessions s JOIN users u ON u.id = s.user_id
              JOIN user_credentials c ON c.user_id = u.id
             WHERE s.id = %s AND s.user_id = %s AND s.revoked_at IS NULL
               AND s.created_at <= %s AND s.expires_at > %s AND c.is_active
               AND c.password_changed_at <= s.created_at
        """, (session_id, user_id, reference_time, reference_time))
        row = cur.fetchone()
    return AuthUser.model_validate(row) if row else None


def revoke_auth_session(user_id: UUID, session_id: UUID, *, reference_time: datetime) -> None:
    """해당 사용자의 세션만 폐기. 반복·없는 세션도 성공한다."""
    _aware(reference_time)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE auth_sessions SET revoked_at = GREATEST(created_at, %s)
             WHERE id = %s AND user_id = %s AND revoked_at IS NULL
        """, (reference_time, session_id, user_id))
