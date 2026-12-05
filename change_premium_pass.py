"""프리미엄 비밀번호를 바꾸는 한 방 스크립트.

하는 일
  1) 새 비밀번호를 물어보고 scrypt 해시를 만듭니다(비밀번호 자체는 저장하지 않습니다).
  2) 해시를 클립보드에 넣고, Vercel 환경변수 화면을 브라우저로 엽니다.
  3) .premium-env.local 을 새 값으로 갱신합니다(예전 파일은 .bak 로 백업).
  4) 화면에 "이제 이것만 하세요" 2단계를 보여 줍니다(붙여넣기 → Redeploy).

쓰는 법
  python change_premium_pass.py              # 대화식(권장)
  python change_premium_pass.py --check      # 지금 라이브 상태 + 비밀번호가 통하는지 확인
  PREMIUM_PASS_NEW=... python change_premium_pass.py --no-open --no-clipboard

--check 는 Vercel 에 반영했는지 확인할 때 씁니다. 프롬프트가 나오면 방금 정한 비밀번호를 입력하세요.

기존 PREMIUM_SESSION_SECRET 은 그대로 둡니다(해시만 바뀌어도 기존 로그인은 자동 만료되므로
Vercel 에서 고칠 칸을 하나로 줄이기 위해서입니다). 없으면 새로 만듭니다.

Node 쪽(lib/premium-auth.js)과 같은 scrypt 규격(N=16384, r=8, p=1, 32바이트)을 씁니다.
"""
import argparse
import getpass
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

N, R, P, DKLEN = 16384, 8, 1, 32
OUT_NAME = ".premium-env.local"
SITE = "https://hansjang.com"
VERCEL_ENV_URL = "https://vercel.com/dline1jp-9506/hans.jang/settings/environments"
VERCEL_DEPLOY_URL = "https://vercel.com/dline1jp-9506/hans.jang/deployments"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(HERE, OUT_NAME)


def say(*parts):
    print(*parts)


def read_env_file(path):
    """기존 .premium-env.local 에서 KEY=VALUE 를 읽습니다(없으면 빈 dict)."""
    values = {}
    if not os.path.exists(path):
        return values
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def make_hash(password):
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=N, r=R, p=P, dklen=DKLEN, maxmem=64 * 1024 * 1024
    )
    return "scrypt$%d$%d$%d$%s$%s" % (N, R, P, salt.hex(), key.hex())


def copy_to_clipboard(text):
    try:
        return subprocess.run(["clip"], input=text.encode("utf-8"), check=True).returncode == 0
    except Exception:
        return False


def open_url(url):
    try:
        os.startfile(url)  # Windows 기본 브라우저
        return True
    except Exception:
        return False


def http_json(url, payload=None, timeout=25):
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body or "{}")
        except ValueError:
            parsed = {"raw": body}
        return error.code, parsed


def run_check(password=None):
    say("지금 라이브 상태:", SITE)
    try:
        status, body = http_json(SITE + "/api/premium-session")
    except Exception as error:
        say("  ! 서버에 연결하지 못했습니다:", error)
        return 1

    mode = body.get("mode", "?")
    say("  /api/premium-session  %d  %s" % (status, json.dumps(body, ensure_ascii=False)))
    notes = {
        "hash": "정상: 환경변수(해시)로 확인 중입니다.",
        "legacy": "환경변수가 아직 없습니다. 서버가 예전 표를 읽고 있습니다.",
        "off": "설정이 하나도 없습니다. 로그인이 503 이 됩니다 — 환경변수를 넣고 Redeploy 하세요.",
    }
    say("  →", notes.get(mode, "알 수 없는 모드"))

    if password is None:
        return 0
    try:
        status, body = http_json(SITE + "/api/premium-login", {"pass": password})
    except Exception as error:
        say("  ! 로그인 확인 실패:", error)
        return 1
    ok = status == 200 and body.get("ok") is True
    say("  /api/premium-login    %d  %s" % (status, json.dumps(body, ensure_ascii=False)))
    if ok:
        say("  → 성공: 이 비밀번호로 로그인됩니다.")
        if mode != "hash":
            say("    (mode 가 hash 가 아니므로 Vercel 반영/Redeploy 를 확인하세요)")
    else:
        say("  → 실패: Vercel 값이 아직 예전 것이거나 Redeploy 가 안 됐을 수 있습니다.")
    return 0 if ok else 1


def ask_password():
    from_env = os.environ.get("PREMIUM_PASS_NEW")
    if from_env:
        return from_env
    while True:
        first = getpass.getpass("새 프리미엄 비밀번호: ")
        if not first:
            say("! 빈 값은 쓸 수 없습니다.")
            continue
        if first != getpass.getpass("한 번 더 입력: "):
            say("! 두 번의 입력이 다릅니다. 다시 입력하세요.")
            continue
        return first


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="라이브 상태와 비밀번호 로그인만 확인")
    parser.add_argument("--no-open", action="store_true", help="브라우저를 열지 않음")
    parser.add_argument("--no-clipboard", action="store_true", help="클립보드에 넣지 않음")
    parser.add_argument("--out", default=OUT_PATH, help="(점검용) 값을 쓸 파일 경로")
    parser.add_argument("--print", dest="show", action="store_true", help="새 세션 키도 함께 출력")
    args = parser.parse_args()

    if args.check:
        password = os.environ.get("PREMIUM_PASS_NEW")
        if not password:
            say("확인할 비밀번호를 입력하세요(엔터만 누르면 로그인 확인은 건너뜁니다).")
            password = getpass.getpass("비밀번호: ") or None
        return run_check(password)

    password = ask_password()
    if len(password) < 12:
        say("!", "12자리 이상을 권합니다(지금 %d자리). 짧은 값도 동작은 합니다." % len(password))

    old = read_env_file(args.out)
    pass_hash = make_hash(password)
    kept_secret = bool(old.get("PREMIUM_SESSION_SECRET"))
    session_secret = old.get("PREMIUM_SESSION_SECRET") or secrets.token_hex(32)
    session_days = old.get("PREMIUM_SESSION_DAYS") or "30"

    text = "\n".join(
        [
            "# Vercel → Settings → Environments → Environment Variables",
            "PREMIUM_PASS_HASH=" + pass_hash,
            "PREMIUM_SESSION_SECRET=" + session_secret,
            "PREMIUM_SESSION_DAYS=" + session_days,
        ]
    ) + "\n"

    if os.path.exists(args.out):
        shutil.copyfile(args.out, args.out + ".bak")
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(text)

    say()
    say("새 해시를 만들었습니다.")
    say("-" * 72)
    say("PREMIUM_PASS_HASH=" + pass_hash)
    say("-" * 72)
    say("저장:", args.out, "(예전 파일은 .bak 로 백업)")
    if kept_secret:
        say("PREMIUM_SESSION_SECRET 은 그대로 둡니다 → Vercel 에서 고칠 칸은 PREMIUM_PASS_HASH 하나뿐입니다.")

    clipped = False if args.no_clipboard else copy_to_clipboard(pass_hash)
    say("클립보드:", "복사됨(위 해시)" if clipped else "복사 못 함 — 위 값을 직접 복사하세요")

    opened = False if args.no_open else open_url(VERCEL_ENV_URL)
    say("브라우저:", "Vercel 환경변수 화면을 열었습니다" if opened else "열지 못했습니다 — 아래 주소를 직접 여세요")
    if not opened:
        say("  " + VERCEL_ENV_URL)

    say()
    say("이제 이것만 하세요:")
    say("  1) 열린 화면에서 PREMIUM_PASS_HASH → Edit → Value 에 붙여넣기(Ctrl+V) → Save")
    say("     · Preview·Development 에도 반영하려면 그 두 환경에서도 같은 값을 고치면 됩니다")
    say("     · Secret 타입으로 넣어 두었다면 값 수정이 안 되니, 삭제하고 Config 로 다시 추가하세요")
    say("  2) Redeploy: " + VERCEL_DEPLOY_URL)
    say("     최상단 배포 → ⋯ → Redeploy")
    say()
    say("반영 확인(1~2분 뒤):")
    say("  python change_premium_pass.py --check")
    say("  → mode 가 hash 이고, 입력한 비밀번호로 200 이 나오면 끝입니다.")
    say()
    say("참고: DB(Supabase)는 건드릴 것이 없습니다. 비밀번호를 바꾸면 기존 로그인은 자동으로 끊기고,")
    say("     회원들은 새 비밀번호로 한 번 다시 로그인하면 됩니다.")
    say("     되돌리려면 백업(" + os.path.basename(args.out) + ".bak)의 PREMIUM_PASS_HASH 를 Vercel 에 다시 넣고 Redeploy 하세요.")
    if args.show:
        say()
        say("세션 서명 키까지 새로 만들려면 PREMIUM_SESSION_SECRET=" + secrets.token_hex(32))
    return 0


if __name__ == "__main__":
    sys.exit(main())
