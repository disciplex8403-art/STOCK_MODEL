"""토스 키 입력: cd ~/stock_model && engine/.venv/bin/python -m engine.setkey
키를 engine/.env 에 저장하고 바로 연결 점검까지 합니다. (폰 키보드용: nano 불필요)"""
import getpass, os, re

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    p = os.path.join(HERE, ".env")
    if not os.path.exists(p):
        open(p, "w").write(open(os.path.join(HERE, ".env.example")).read())
    s = open(p).read()
    cid = input("client_id 붙여넣기 후 Enter: ").strip()
    sec = getpass.getpass("client_secret 붙여넣기 후 Enter (화면에 안 보이는 게 정상): ").strip()
    cid, sec = cid.strip("'\" "), sec.strip("'\" ")
    print(f"입력 확인 → client_id {len(cid)}자 ({cid[:5]}…{cid[-2:]}), client_secret {len(sec)}자 ({sec[:3]}…{sec[-2:]})")
    if not cid or not sec:
        print("비어 있어서 저장하지 않았습니다."); return
    s = re.sub(r"(?m)^TOSS_CLIENT_ID=.*$", lambda m: "TOSS_CLIENT_ID=" + cid, s)
    s = re.sub(r"(?m)^TOSS_CLIENT_SECRET=.*$", lambda m: "TOSS_CLIENT_SECRET=" + sec, s)
    open(p, "w").write(s); os.chmod(p, 0o600)
    tok = os.path.join(HERE, "state", "token.json")
    if os.path.exists(tok): os.remove(tok)
    print("저장 완료. 연결 점검을 시작합니다.\n")
    for k in ("TOSS_CLIENT_ID", "TOSS_CLIENT_SECRET"): os.environ.pop(k, None)
    from .probe import main as probe
    probe()
    print("\n모두 ✅ 이면 엔진을 켜세요:  sudo systemctl restart stock-engine")


if __name__ == "__main__":
    main()
