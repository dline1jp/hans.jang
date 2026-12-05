# 프리미엄 잠금 — 서버 검증으로 교체

비밀번호가 **브라우저로 내려오지 않습니다.** 확인은 Vercel 함수 안에서만 이루어집니다.

## 무엇이 바뀌었나

| 항목 | 예전 | 지금 |
| --- | --- | --- |
| 비밀번호가 있는 곳 | Supabase `premium_pass` 표(평문, 익명 키로 누구나 SELECT) | Vercel 환경변수 `PREMIUM_PASS_HASH`(scrypt 해시). 아직 넣지 않았으면 **서버가** 예전 표를 읽어 대조합니다(브라우저로는 안 나감) |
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
| `change_premium_pass.py` | **비밀번호 바꾸기** — 해시 생성 · 클립보드 복사 · Vercel 화면 열기 · `--check` 로 확인 |
| `change-premium-pass.cmd` | 위 스크립트를 더블클릭으로 실행 |
| `make_premium_env.py` | 처음 설정할 때 쓸 환경변수 두 줄을 만들어 줍니다 |
| `supabase/premium_auth.sql` | Supabase 에 남은 평문 비밀번호를 지우고 표를 잠급니다 |

## 배포 순서

**비밀번호를 바꾸지 않아도 됩니다.** 회원들이 지금 쓰는 값 그대로 동작합니다.

1. **배포** — `git push` 만 하면 끝입니다.
   환경변수가 아직 없으면 서버가 예전 표(`premium_pass`)에서 비밀번호를 읽어 **서버 안에서만**
   대조합니다. 브라우저로 내려가는 값은 없습니다(예전에 그 표를 브라우저에서 읽던 코드는 삭제).

2. **환경변수 넣기 (권장 · 나중에 해도 됩니다)**
   ```
   python make_premium_env.py
   ```
   비밀번호를 물으면 **지금 쓰는 값을 그대로** 입력합니다(바꾸는 절차가 아닙니다).
   → `PREMIUM_PASS_HASH=scrypt$...` 와 `PREMIUM_SESSION_SECRET=...` 이 나옵니다.
   (비대화식으로 하려면 `$env:PREMIUM_PASS_NEW='4213'; python make_premium_env.py`)

   **Vercel 새 UI 기준 경로** (2025년 이후 화면):
   `Project → Settings → Environments → (Production/Preview/Development) → Environment Variables → Add Environment Variable`
   - 예전 `Settings → Environment Variables` 메뉴는 **없어졌습니다.** 사이드바의 **Environments** 안에 있습니다.
   - Type 은 `Config` 를 고르세요. `Secret` 은 저장 후 값을 다시 볼 수 없어 점검이 어려워집니다(동작은 같습니다).
   - Key/Value 칸에 하나씩 넣으세요. `Import .env` 전체 붙여넣기는 쓰지 마세요 —
     scrypt 해시의 `$` 를 변수 참조로 해석할 수 있습니다.
   - `PREMIUM_PASS_HASH`, `PREMIUM_SESSION_SECRET` (+ 선택 `PREMIUM_SESSION_DAYS=30`) 을
     Production·Preview·Development 모두 체크하고 **Save**.
   - ⚠️ **환경변수는 새 배포부터 적용됩니다.** 반드시 **Deployments → 최신 → ⋯ → Redeploy**
     (또는 빈 커밋 push) 후에 확인하세요. 그러지 않으면 계속 503 입니다.

   넣는 순간부터 해시만 쓰고 표는 다시 읽지 않습니다. 세션 지문이 바뀌므로 회원들은
   **한 번만** 다시 로그인하면 됩니다(비밀번호는 그대로).

3. **SQL — `mode` 가 `hash` 로 바뀐 것을 확인한 뒤에 실행하세요**

   ```powershell
   curl.exe -s https://hansjang.com/api/premium-session
   ```
   - `{"ok":false,"mode":"hash"}` → **진행해도 됩니다** (서버가 표를 읽지 않습니다)
   - `{"ok":false,"mode":"legacy"}` → 아직 환경변수가 안 들어갔습니다. **2번으로 돌아가세요.**
     이 상태로 SQL 을 돌리면 서버가 비밀번호를 읽을 곳이 없어 로그인이 `503` 이 됩니다.
   - `{"ok":false,"mode":"off"}` → 둘 다 없음. 로그인 불가 상태이니 2번부터 하세요.

   실행 방법 (브라우저만 있으면 됩니다):
   1. https://supabase.com/dashboard/project/vlvblacfffkalojefjwp/sql/new 열기
      (좌측 메뉴 **SQL Editor** → **New query**)
   2. `supabase/premium_auth.sql` 파일 내용을 **전체 복사**해서 붙여넣기
   3. **Run** (Ctrl+Enter). `begin; … commit;` 이라 중간에 실패하면 아무것도 바뀌지 않습니다.
   4. 결과 확인 — 마지막 `select … from pg_policies where tablename='premium_pass'` 가
      **0행**이면 정책이 하나도 없다는 뜻(= 익명 접근 전면 차단). "Success. No rows returned" 도 정상입니다.
   5. 이제 다시 `curl.exe -s https://hansjang.com/api/premium-session` → 여전히 `mode`:`hash` 이고,
      로그인 화면에서 지금 비밀번호로 들어가지는지 확인.

   표를 완전히 지우고 싶으면 SQL 안의 `drop table` 두 줄 주석을 풀고 실행하세요(지금 코드는 이 표를 쓰지 않습니다).

   ⚠️ 로그인이 `503` 이 되어버렸다면 되돌리기: 표를 되살리는 대신 **환경변수를 넣고 Redeploy** 하면 즉시 복구됩니다
   (`PREMIUM_PASS_HASH` 만 있으면 표는 필요 없습니다). 표 자체를 되돌려야 하면 SQL 을 실행하기 전에
   `create table`/`insert` 문을 따로 백업해 두세요.

4. **실제로 확인**
   - `https://hansjang.com/Premium/` → 지금 쓰는 비밀번호 입력 → 메뉴가 보이면 성공
   - `https://hansjang.com/Premium/hansjang/index.html` → 로그인 상태면 바로 열림
   - 시크릿 창(쿠키 없음)에서 같은 주소 → 비밀번호 화면으로 되돌아가면 성공

5. **표가 잠겼는지 확인**
   ```
   curl "https://<프로젝트>.supabase.co/rest/v1/premium_pass?select=*" \
        -H "apikey: sb_publishable_C4BZUGCN_QyMZkVe3PIysQ_ZkqosPCL"
   ```
   → `[]` 또는 `403` 이면 끝. (예전에는 평문 4자리가 그대로 보였습니다)

## 동작 방식

- 비밀번호 대조 순서: ① `PREMIUM_PASS_HASH`(scrypt) → ② 없으면 `premium_pass` 표를 **서버가** 읽어 대조.
  어느 쪽도 브라우저로 나가지 않습니다. 표를 읽는 값은 함수 메모리에 60초 캐시합니다.
- `POST /api/premium-login` `{ "pass": "..." }`
  - 맞으면 `200 { ok: true }` + `Set-Cookie: hp_session=...; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000`
  - 틀리면 `401` · 너무 많이 틀리면 `429` (+`Retry-After`)
  - 비밀번호를 확인할 수단이 아예 없으면(설정도 없고 표도 못 읽으면) `503`
- `GET /api/premium-session` → `200 { ok: true, mode }` 또는 `401 { ok:false, mode }`.
  `mode` 는 `"hash"`(환경변수 사용) · `"legacy"`(예전 표를 읽는 중) · `"off"`(아무것도 없음) 중 하나로,
  **SQL 실행 시점을 판단하는 신호**입니다(비밀 값이 아닙니다).
- 쿠키 값은 `<만료시각>.<비번지문>.<HMAC-SHA256>` 이고, 지문은 지금 비밀번호(정확히는 해시)의
  `sha256` 앞 8자리입니다. **비밀번호를 바꾸면 지문이 달라져 기존 세션이 자동으로 모두 만료됩니다.**
- 대입 방어: scrypt(N=16384, r=8, p=1) + 실패 350ms 지연 + 같은 IP 10분에 8회 실패 시 잠금
  (함수 인스턴스 메모리 기준이라 완벽하진 않습니다. 비밀번호가 짧으면 그만큼 약합니다.)

## 비밀번호 바꾸는 법 (한 방)

```
change-premium-pass.cmd            # 파일 더블클릭 (또는: python change_premium_pass.py)
```

이 한 번이면 끝나고, 화면에 "이제 이것만 하세요"가 나옵니다:

1. `PREMIUM_PASS_HASH` 자동 클립보드 복사 + Vercel 환경변수 화면 자동 열기
   → `Edit` → 붙여넣기(Ctrl+V) → **Save**
2. **Redeploy** (Deployments → 최상단 → ⋯ → Redeploy)
3. 확인: `python change_premium_pass.py --check` → `mode` 가 `hash` 이고 새 비밀번호로 `200`

- 바뀌는 곳은 **내 PC 스크립트 1회 실행 + Vercel 한 칸** 두 곳뿐입니다. DB(Supabase)는 건드릴 것이 없습니다.
- `PREMIUM_SESSION_SECRET` 은 그대로 둡니다(해시만 바뀌어도 기존 로그인은 자동으로 끊깁니다).
  → Vercel 에서 고칠 칸이 하나로 줄어듭니다.
- 새 값은 `.premium-env.local` 에 저장되고, 예전 값은 `.premium-env.local.bak` 에 백업됩니다.
  (둘 다 깃에 안 올라갑니다)
- 되돌리려면 `.bak` 의 `PREMIUM_PASS_HASH` 를 Vercel 에 다시 넣고 Redeploy.
- 아직 환경변수를 넣지 않은 옛 방식 상태라면 `premium_pass` 표의 값을 바꾸면 됩니다
  (단, 60초 캐시 뒤에 반영됩니다).


## 남은 위험 (알고 있어야 할 것)

1. **HTML 파일 자체는 여전히 공개입니다.** `/Premium/hansjang/index.html` 은 로그인 없이도
   주소를 아는 사람이 받아 갈 수 있습니다(브라우저 화면만 가려질 뿐). 이번 작업으로 안전해진 것은
   **비밀번호**입니다. 내용까지 감추려면 다음 단계가 필요합니다:
   비공개 Storage 버킷으로 HTML 을 옮기고 `api/premium.js` 가 쿠키를 확인한 뒤 내용을 내려 주는 방식.
2. **지금 쓰는 짧은 비밀번호는 이미 새어 나간 값입니다.** 표가 익명 키로 열려 있던 동안 누구나
   읽을 수 있었으므로, 그 값을 계속 쓰는 동안은 사실상 "공개된 비밀번호"입니다.
   이번 변경은 앞으로 새지 않게 막는 것이고, 이미 나간 값은 교체해야만 되돌아옵니다.
   회원 공지와 함께 교체할 시점을 정해 두는 것이 좋습니다.
3. 환경변수를 넣지 않고 SQL 로 표를 지우면 로그인이 `503` 이 됩니다. 순서를 지키세요.

