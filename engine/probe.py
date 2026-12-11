"""연결 점검: python -m engine.probe   (키·허용 IP·시세 API가 되는지 확인. 키 값은 출력하지 않음)"""
import os
from .main import load_env
from .toss import Toss


def main():
    load_env()
    t = Toss(os.environ.get("TOSS_CLIENT_ID", ""), os.environ.get("TOSS_CLIENT_SECRET", ""))
    def step(name, f):
        try:
            r = f(); print(f"✅ {name}: {r}")
        except Exception as e:
            print(f"❌ {name}: {e}")
    step("토큰 발급", lambda: "OK" if t.token() else "실패")
    step("계좌", lambda: f"{len(t.accounts())}개")
    step("매수 가능 금액 응답 항목", lambda: list((t.buying_power() or {}).keys())[:8])
    step("오늘 장 운영", lambda: "개장" if (t.calendar().get("today") or {}).get("integrated") else "휴장")
    step("거래대금 순위 상위 3", lambda: [r.get("symbol") for r in t.rankings(3)])
    step("삼성전자 일봉 2개", lambda: [(str(c["ts"]), c["c"]) for c in t.candles("005930", "1d", 2)[0]])
    step("삼성전자 1분봉 3개", lambda: [(str(c["ts"]), c["c"]) for c in t.candles("005930", "1m", 3)[0]])
    step("코스피 종목 수", lambda: len(t.stocks_all("KOSPI") or []))
    step("수급(외인+기관) 최근 3일", lambda: t.investor("005930", 3))
    step("유의사항", lambda: [w.get("warningType") for w in t.warnings("005930")][:3])


if __name__ == "__main__":
    main()
