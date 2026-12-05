-- 프리미엄 잠금: 비밀번호를 Supabase 에서 완전히 걷어냅니다.
--
-- 지금부터 비밀번호 확인은 Vercel 함수(api/premium-login.js)가
-- Vercel 환경변수(PREMIUM_PASS_HASH)로만 합니다. DB 에는 비밀번호도 해시도 두지 않습니다.
--
-- 실행 순서 (순서를 지켜야 잠기지 않습니다)
--   1) python make_premium_env.py  → Vercel 환경변수 등록
--   2) git push (자동 배포) → hansjang.com/Premium 에서 새 비밀번호로 로그인 확인
--   3) 이 파일을 Supabase 대시보드 → SQL Editor 에서 실행
--   4) 확인:  GET https://<프로젝트>.supabase.co/rest/v1/premium_pass?select=*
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
