"""프리미엄 잠금(서버 검증)에 넣을 환경변수 두 줄을 만들어 줍니다.

Vercel → Settings → Environment Variables 에 붙여 넣고,
같은 내용을 저장소 밖/안의 .premium-env.local 파일에도 적어 둡니다(깃에는 안 올라갑니다).

쓰는 법
  python make_premium_env.py                    # 비밀번호를 물어봅니다(화면에 안 보입니다)
  PREMIUM_PASS_NEW=... python make_premium_env.py

  → **비밀번호를 "바꾸려는" 것이라면 이 파일 대신 `change_premium_pass.py` 를 쓰세요.**
    (해시 생성 + 클립보드 복사 + Vercel 화면 열기 + 반영 확인까지 한 번에 됩니다)

  → **지금 회원들이 쓰는 비밀번호를 그대로 입력해도 됩니다.** 비밀번호를 바꾸는 절차가 아니라
    그 비밀번호의 해시를 만들어 두는 절차입니다. (회원은 아무것도 바꿀 필요가 없습니다)
  → 이 값을 Vercel 에 넣기 전까지는 서버가 예전 표(premium_pass)에서 비밀번호를 읽어
    대조합니다(브라우저로는 내보내지 않음). 넣는 순간부터는 해시만 씁니다.

만들어지는 값
  PREMIUM_PASS_HASH      scrypt$N$r$p$<salt>$<key>   (비밀번호 자체는 어디에도 저장되지 않습니다)
  PREMIUM_SESSION_SECRET 64자리 16진수 (세션 쿠키 서명 키)

Node 의 crypto.scryptSync 와 같은 scrypt 규격(N=16384, r=8, p=1, 32바이트)을 씁니다.
"""
import getpass
import hashlib
import os
import secrets
import sys

N, R, P, DKLEN = 16384, 8, 1, 32
OUT_NAME = ".premium-env.local"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    pass_new = os.environ.get("PREMIUM_PASS_NEW") or getpass.getpass("프리미엄 비밀번호(지금 쓰는 값 그대로 가능): ")
    if len(pass_new) < 12:
        print("!", "12자리 이상을 권합니다 (지금 %d자리). 지금 값 그대로 써도 동작은 합니다." % len(pass_new))

    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(
        pass_new.encode("utf-8"),
        salt=salt,
        n=N,
        r=R,
        p=P,
        dklen=DKLEN,
        maxmem=64 * 1024 * 1024,
    )
    pass_hash = "scrypt$%d$%d$%d$%s$%s" % (N, R, P, salt.hex(), key.hex())
    session_secret = secrets.token_hex(32)

    lines = [
        "# Vercel → Settings → Environment Variables (Production/Preview/Development 모두)",
        "PREMIUM_PASS_HASH=" + pass_hash,
        "PREMIUM_SESSION_SECRET=" + session_secret,
        "PREMIUM_SESSION_DAYS=30",
    ]
    text = "\n".join(lines) + "\n"

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), OUT_NAME)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(text)

    print()
    print("아래 두 줄을 Vercel 환경변수에 그대로 넣으세요.")
    print("-" * 70)
    print("PREMIUM_PASS_HASH=" + pass_hash)
    print("PREMIUM_SESSION_SECRET=" + session_secret)
    print("-" * 70)
    print("같은 내용을 %s 에도 적어 두었습니다. (깃에는 올라가지 않습니다)" % out_path)


if __name__ == "__main__":
    main()
