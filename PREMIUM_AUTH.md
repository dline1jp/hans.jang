# 프리미엄 잠금 — 서버 검증으로 교체

비밀번호가 **브라우저로 내려오지 않습니다.** 확인은 Vercel 함수 안에서만 이루어집니다.

## 무엇이 바뀌었나

| 항목 | 예전 | 지금 |
| --- | --- | --- |
| 비밀번호가 있는 곳 | Supabase `premium_pass` 표(평문, 익명 키로 누구나 SELECT) | Vercel 환경변수 `PREMIUM_PASS_HASH`(scrypt 해시) |
| 확인하는 쪽 | 브라우저 (`Premium/gate.js` 가 표를 읽어 비교) | 서버 (`api/premium-login.js`) |
| 로그인 유지 | `localStorage["hans-premium"]` 에 평문 저장 | `hp_session` 쿠키 (HttpOnly · Secure · SameSite=Lax · 30일) |
| 기사 번역 API | `?pass=<평문>` 쿼리로 전달 | 쿠키 검증 (`api/article.js`) |

- 비밀번호·해시·서명 키는 어떤 응답에도 담기지 않습니다. 응답은 `{ ok: true }` 또는 `{ ok: false }` 뿐입니다.
- 예전에 브라우저에 저장된 평문(`hans-premium`)은 `gate.js` 가 지웁니다.

## 파일

| 파일 | 역할 |
| --- | --- |
| `lib/premium-auth.js` | scrypt 대조 · 세션 쿠키 서명/검증 · 실패 제한 |
| `api/premium-login.js` | `POST { pass }` → 맞으면 세션 쿠키 발급 |
| `api/premium-session.js` | 쿠키가 살아 있는지 확인 (200/401) |
| `api/article.js` | 기사 번역도 쿠키 세션으로만 허용 |
| `Premium/gate.js`, `gate.js` | 화면 쪽 (UX 그대로: 비번 입력 → 메뉴/하위 페이지) |
| `make_premium_env.py` | 넣을 환경변수 두 줄을 만들어 줍니다 |
| `supabase/premium_auth.sql` | Supabase 에 남은 평문 비밀번호를 지우고 표를 잠급니다 |

## 배포 순서 (이 순서를 지켜야 사이트가 안 잠깁니다)

1. **환경변수 만들기** (내 컴퓨터에서)
   ```
   python make_premium_env.py
   ```
   → `PREMIUM_PASS_HASH=scrypt$...` 와 `PREMIUM_SESSION_SECRET=...` 이 나옵니다.
   같은 내용이 `.premium-env.local` 에도 적힙니다(깃에는 올라가지 않습니다).

2. **Vercel 에 넣기**
   Vercel → 프로젝트 → Settings → Environment Variables 에 두 개를 추가하고
   Production · Preview · Development 를 모두 체크합니다.
   (선택: `PREMIUM_SESSION_DAYS=30` 으로 로그인 유지 기간 변경)

3. **배포**
   Deployments → Redeploy 또는 `git push`.

   > 환경변수를 넣기 전에 배포하면 로그인이 `503`(아직 설정되지 않았습니다)으로 막힙니다.
   > 일부러 막아 둔 것입니다(fail-closed). 환경변수를 넣고 Redeploy 하면 바로 풀립니다.

4. **실제로 확인**
   - `https://hansjang.com/Premium/` → 새 비밀번호 입력 → 메뉴가 보이면 성공
   - `https://hansjang.com/Premium/hansjang/index.html` → 로그인 상태면 바로 열림
   - 시크릿 창(쿠키 없음)에서 같은 주소 → 비밀번호 화면으로 되돌아가면 성공

5. **Supabase 잠그기**
   Supabase → SQL Editor 에서 `supabase/premium_auth.sql` 실행.
   (평문 컬럼 삭제 + RLS 켜기 + 익명 권한 회수)

6. **확인**
   ```
   curl "https://<프로젝트>.supabase.co/rest/v1/premium_pass?select=*" \
        -H "apikey: sb_publishable_C4BZUGCN_QyMZkVe3PIysQ_ZkqosPCL"
   ```
   → `[]` 또는 `403` 이면 끝. (예전에는 평문 4자리가 그대로 보였습니다)

## 동작 방식

- `POST /api/premium-login` `{ "pass": "..." }`
  - 맞으면 `200 { ok: true }` + `Set-Cookie: hp_session=...; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000`
  - 틀리면 `401` · 너무 많이 틀리면 `429` (+`Retry-After`)
- `GET /api/premium-session` → `200 { ok: true }` 또는 `401`
- 쿠키 값은 `<만료시각>.<비번지문>.<HMAC-SHA256>` 이고, 지문은 `sha256(PREMIUM_PASS_HASH)` 앞 8자리입니다.
  **비밀번호를 바꾸면 지문이 달라져 기존 세션이 자동으로 모두 만료됩니다.**
- 대입 방어: scrypt(N=16384, r=8, p=1) + 실패 350ms 지연 + 같은 IP 10분에 8회 실패 시 잠금
  (함수 인스턴스 메모리 기준이라 완벽하진 않습니다. 비밀번호를 12자리 이상 무작위로 두는 것이 함께 필요합니다.)

## 비밀번호 바꾸는 법

```
python make_premium_env.py      # 새 비밀번호 입력
```
→ Vercel 환경변수 `PREMIUM_PASS_HASH` 값만 새 것으로 바꾸고 Redeploy. DB 는 건드릴 것이 없습니다.

## 남은 위험 (알고 있어야 할 것)

1. **HTML 파일 자체는 여전히 공개입니다.** `/Premium/hansjang/index.html` 은 로그인 없이도
   주소를 아는 사람이 받아 갈 수 있습니다(브라우저 화면만 가려질 뿐). 이번 작업으로 안전해진 것은
   **비밀번호**입니다. 내용까지 감추려면 다음 단계가 필요합니다:
   비공개 Storage 버킷으로 HTML 을 옮기고 `api/premium.js` 가 쿠키를 확인한 뒤 내용을 내려 주는 방식.
2. 예전 4자리 PIN 은 로그·응답에 노출된 적이 있으므로 **이미 폐기된 것으로 보고** 새 비밀번호를 쓰세요.
