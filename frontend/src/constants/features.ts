/**
 * 화면은 있지만 켜고 끌 수 있는 기능. false면 버튼이 숨는다.
 * - signup: 회원가입 (POST /auth/signup) — 12/4 백엔드 API를 만들고 켰다. 서버에서 막으려면 AUTH_SIGNUP_ENABLED=false
 * - editName: 내 정보 이름(닉네임) 수정 (PATCH /users/{user_id}) — API가 없어 숨김 (11/18)
 */
export const FEATURES = {
  signup: true,
  editName: false,
} as const;
