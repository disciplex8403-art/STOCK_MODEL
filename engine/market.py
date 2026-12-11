"""시세 수집: 감시 종목(거래대금 상위 30 × 코스피·코스닥 + 즐겨찾기 + 보유)의 일봉·1분봉·수급·유의사항."""
from datetime import datetime, date
from .strategy import Stock, agg, LAST

WARN_TYPES = {"INVESTMENT_WARNING", "INVESTMENT_RISK", "LIQUIDATION_TRADING", "OVERHEATED"}
TOPN = 30


def minute_index(d: datetime):
    return d.hour * 60 + d.minute - 540


class Market:
    def __init__(self, toss, log):
        self.t, self.log = toss, log
        self.names = {}      # code -> (name, mkt)
        self.stocks = {}     # code -> Stock (로드된 종목)
        self.ranks = {}      # code -> 시장 내 순위
        self.universe = []   # 상위 30 × 2
        self.day = None

    # ---------------------------------------------------------- 하루 준비
    def prep_day(self, today: date):
        self.day, self.stocks, self.ranks, self.universe = today, {}, {}, []
        self.names = {}
        for mkt in ("KOSPI", "KOSDAQ"):
            for s in self.t.stocks_all(mkt) or []:
                if s.get("isCommonShare") is False: continue
                self.names[s["symbol"]] = (s.get("name", s["symbol"]), mkt)
        self.log(f"종목 목록 {len(self.names)}개 (코스피·코스닥 보통주)")

    def refresh_universe(self, duration="realtime"):
        try:
            R = self.t.rankings(100) if duration == "realtime" else self.t.req("GET", "/api/v1/rankings", params=dict(type="MARKET_TRADING_AMOUNT", marketCountry="KR", duration=duration, count=100)).get("rankings", [])
        except Exception as e:
            self.log(f"거래대금 순위 실패: {e}"); return
        per = {"KOSPI": [], "KOSDAQ": []}
        for r in R:
            c = r.get("symbol")
            if c not in self.names: continue
            per[self.names[c][1]].append((c, float(r.get("tradingAmount") or 0)))
        self.ranks, uni = {}, []
        for mkt, L in per.items():
            L.sort(key=lambda x: -x[1])
            for k, (c, amt) in enumerate(L[:TOPN]):
                self.ranks[c] = k + 1; uni.append(c)
                if c in self.stocks: self.stocks[c].turnover_rt = amt
        self.universe = uni

    def rank(self, code):
        return self.ranks.get(code, 999)

    # ---------------------------------------------------------- 종목 로드
    def ensure(self, code):
        if code in self.stocks: return self.stocks[code]
        name, mkt = self.names.get(code, (code, "?"))
        st = Stock(code, name, mkt)
        try:
            daily, _ = self.t.candles(code, "1d", 200)
            st.daily = [dict(o=c["o"], h=c["h"], l=c["l"], c=c["c"], v=c["v"], t=k) for k, c in enumerate(x for x in daily if x["ts"].date() < self.day)]
            m1 = self.t.candles_many(code, "1m", 1600)   # 약 4거래일
            days = {}
            for c in m1:
                t = minute_index(c["ts"])
                if 0 <= t <= 390: days.setdefault(c["ts"].date(), []).append(dict(o=c["o"], h=c["h"], l=c["l"], c=c["c"], v=c["v"], t=min(t, LAST - 1)))
            past = sorted(d for d in days if d < self.day)
            st.intra = days.get(self.day, [])
            st.prev = days[past[-1]] if past else []
            st.h60_prev = [b for d in past[-4:] for b in agg(days[d], 60)]
            st.inv = [v for d, v in self.t.investor(code) if d and d < self.day.isoformat()]
            today = self.day.isoformat()
            for w in self.t.warnings(code):
                live = not w.get("endDate") or w["endDate"] >= today
                if not live: continue
                typ = w.get("warningType", "")
                if typ in WARN_TYPES: st.warn = True
                if typ.startswith("VI_") and (w.get("startDate") or "") >= today: st.vi = True
        except Exception as e:
            self.log(f"{code} {name} 로드 실패: {e}"); return None
        self.stocks[code] = st
        return st

    def update_intra(self, codes):
        """오늘 1분봉을 최근 10개씩 받아 합침."""
        for code in codes:
            st = self.stocks.get(code)
            if not st: continue
            try:
                part, _ = self.t.candles(code, "1m", 10)
            except Exception as e:
                self.log(f"{code} 1분봉 실패: {e}"); continue
            have = {b["t"]: b for b in st.intra}
            for c in part:
                if c["ts"].date() != self.day: continue
                t = minute_index(c["ts"])
                if 0 <= t <= 390: have[min(t, LAST - 1)] = dict(o=c["o"], h=c["h"], l=c["l"], c=c["c"], v=c["v"], t=min(t, LAST - 1))
            st.intra = [have[k] for k in sorted(have)]
            st._cache = None
