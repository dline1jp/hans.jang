-- 프리미엄 잠금: 비밀번호를 Supabase 에서 완전히 걷어냅니다.
--
-- 지금부터 비밀번호 확인은 Vercel 함수(api/premium-login.js)가
-- Vercel 환경변수(PREMIUM_PASS_HASH)로만 합니다. DB 에는 비밀번호도 해시도 두지 않습니다.
--
-- 실행 순서
--   0) git push (배포) — 이것만으로도 회원들은 지금 비밀번호 그대로 쓸 수 있습니다.
--      환경변수가 없으면 서버가 이 표를 **읽어서 대조만** 합니다(브라우저로는 나가지 않습니다).
--   1) python make_premium_env.py → Vercel 환경변수
--      PREMIUM_PASS_HASH · PREMIUM_SESSION_SECRET 등록 + Redeploy
--      ⚠️ 이 단계를 건너뛰고 이 SQL 을 먼저 실행하면 서버가 비밀번호를 읽을 곳이 없어
--         로그인이 503 이 됩니다. (표를 지우기 전에 환경변수를 꼭 넣으세요)
--      1-확인) curl.exe -s https://hansjang.com/api/premium-session
--              → {"ok":false,"mode":"hash"} 이면 이 파일을 실행해도 안전합니다.
--              → "legacy" 면 아직 환경변수가 없는 것 → 1) 로 돌아가세요.
--              ("off" 는 둘 다 없음 → 로그인 불가)
--   2) 이 파일을 Supabase 대시보드 → SQL Editor 에서 실행
--   3) 확인:  GET https://<프로젝트>.supabase.co/rest/v1/premium_pass?select=*
--            → [] 또는 403 (예전에는 평문 비밀번호가 그대로 보였습니다)
--
-- 되돌리기: 잠금을 풀려면 alter table ... disable row level security (권장하지 않습니다)

begin;

-- 1) 평문 비밀번호 흔적을 지웁니다 (컬럼 자체를 없앱니다)
delete from public.premium_pass;
alter table public.premium_pass drop column if exists pass;

-- 2) 익명 키로는 아무것도 못 하게 잠급니다 (정책 0개 = 전면 차단)
alter table public.premium_pass enable row level security;
revoke all on table public.premium_pass from anon, authenticated;

-- 3) (선택) 표 자체가 필요 없으면 아래 두 줄의 주석을 풀어 삭제하세요.
--    지금 코드는 이 표를 더 이상 읽지 않습니다.
-- drop table if exists public.premium_pass;

commit;

-- 확인용: 남은 정책이 없어야 합니다.
select schemaname, tablename, policyname, roles, cmd
from pg_policies
where tablename = 'premium_pass';
