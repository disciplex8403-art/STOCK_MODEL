"""국장 단타 전략표 (엑셀 v3 + 앱 보완 v2) — docs/index.html 의 JS 엔진과 같은 규칙.

바 형식: dict(o,h,l,c,v,t)  t = 09:00 기준 분 인덱스(1분봉) 또는 일 인덱스(일봉)
"""
import math

LAST = 381                  # 1분봉 0~380 (15:20~15:30 동시호가 포함)
CLOSE_ALL = 6 * 60 + 15     # 15:15
AM_END = 2 * 60             # 셋업② 오전장 마감 11:00
FEE_BUY = 0.00015
FEE_SELL = 0.00015 + 0.0018  # 왕복 약 0.20%

MODES = {
    "safe": dict(name="보수형", pass_=60, xl=80, block=45, minTurn=500e8, gap=8, start="09:20", end="13:30", trail=.7, weight=15, dayLoss=1.8,
                 set={1: (2.0, 1.3), 2: (2.2, 1.5), 3: None}, default={1: True, 2: False, 3: False}),
    "base": dict(name="기본형", pass_=45, xl=70, block=60, minTurn=300e8, gap=12, start="09:05", end="14:30", trail=1.0, weight=20, dayLoss=3.0,
                 set={1: (2.5, 2.0), 2: (3.0, 2.0), 3: (2.0, 1.5)}, default={1: True, 2: True, 3: True}),
    "aggr": dict(name="공격형", pass_=30, xl=55, block=75, minTurn=150e8, gap=15, start="09:03", end="14:40", trail=1.5, weight=25, dayLoss=4.0,
                 set={1: (3.5, 2.5), 2: (4.0, 2.5), 3: (3.0, 2.5)}, default={1: True, 2: True, 3: True}),
}
MK = ["safe", "base", "aggr"]
BUY = [("c1", "거래대금 수반 20일 신고가", 25), ("c2", "정배열 추세 전환", 25), ("c3", "중장기 저항 돌파", 15), ("c4", "박스권 매집 흔적", 15),
       ("c5", "수급 유입 전환", 10), ("c6", "변동성 수축 돌파", 5), ("c7", "60분봉 MACD 전환", 5)]
RISK = [("r1", "국장 제도·갭 리스크", 100), ("r2", "추세 붕괴 경고", 45), ("r3", "20일 신저가 이탈", 30), ("r4", "분배(매도 출회) 패턴", 15)]
SETUP = {1: "① 눌림목 재상승", 2: "② 오전장 수급 돌파", 3: "③ 투매 진정 반등"}


def to_min(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m - 540


def hhmm(m):
    t = 540 + m
    return f"{t // 60:02d}:{t % 60:02d}"


def tick(p):
    return 1 if p < 2000 else 5 if p < 5000 else 10 if p < 20000 else 50 if p < 50000 else 100 if p < 200000 else 500 if p < 500000 else 1000


# ---------------------------------------------------------------- 지표
def avg(a):
    return sum(a) / len(a) if a else float("nan")


def ema(a, n):
    k, o, e = 2 / (n + 1), [], None
    for i, x in enumerate(a):
        e = x if i == 0 else x * k + e * (1 - k)
        o.append(e)
    return o


def sma(a, n):
    return [float("nan") if i < n - 1 else avg(a[i - n + 1:i + 1]) for i in range(len(a))]


def macd(c):
    f, s = ema(c, 12), ema(c, 26)
    m = [f[i] - s[i] for i in range(len(c))]
    g = ema(m, 9)
    return m, g, [m[i] - g[i] for i in range(len(c))]


def mfi(H, L, C, V, n):
    tp = [(H[i] + L[i] + C[i]) / 3 for i in range(len(C))]
    o = []
    for i in range(len(C)):
        if i < n:
            o.append(float("nan")); continue
        p = q = 0.0
        for j in range(i - n + 1, i + 1):
            f = tp[j] * V[j]
            if tp[j] > tp[j - 1]: p += f
            elif tp[j] < tp[j - 1]: q += f
        o.append(100.0 if q == 0 else 100 - 100 / (1 + p / q))
    return o


def obv(C, V):
    s, o = 0, []
    for i, c in enumerate(C):
        if i:
            if c > C[i - 1]: s += V[i]
            elif c < C[i - 1]: s -= V[i]
        o.append(s)
    return o


def bbw(C, n):
    o = []
    for i in range(len(C)):
        if i < n - 1:
            o.append(float("nan")); continue
        w = C[i - n + 1:i + 1]; m = avg(w)
        o.append(4 * math.sqrt(avg([(x - m) ** 2 for x in w])) / m)
    return o


def rsi(C, n=14):
    o, g, l = [float("nan")], 0.0, 0.0
    for i in range(1, len(C)):
        d = C[i] - C[i - 1]; u, w = max(d, 0), max(-d, 0)
        if i <= n:
            g += u / n; l += w / n
            o.append(float("nan") if i < n else 100 - 100 / (1 + g / (l or 1e-9)))
        else:
            g = (g * (n - 1) + u) / n; l = (l * (n - 1) + w) / n
            o.append(100 - 100 / (1 + g / (l or 1e-9)))
    return o


def agg(bars, k, upto=None):
    """분 인덱스 t 기준으로 k분봉 묶기. upto(마지막 마감 분)가 있으면 미완성 봉은 버림."""
    groups = {}
    for b in bars:
        if upto is not None and b["t"] > upto: continue
        groups.setdefault(b["t"] // k, []).append(b)
    out = []
    for g in sorted(groups):
        if upto is not None and (g + 1) * k - 1 > upto and upto < LAST - 1: continue
        G = groups[g]
        out.append(dict(o=G[0]["o"], h=max(x["h"] for x in G), l=min(x["l"] for x in G), c=G[-1]["c"], v=sum(x["v"] for x in G), t=g * k, n=len(G)))
    return out


# ---------------------------------------------------------------- 종목 분석
class Stock:
    """한 종목의 데이터 묶음 (엔진의 market 모듈이 채움)."""

    def __init__(self, code, name, mkt):
        self.code, self.name, self.mkt = code, name, mkt
        self.daily = []        # 지난 거래일 일봉 (오늘 제외), 오래된 순
        self.inv = []          # 지난 거래일 외인+기관 순매수량, 오래된 순
        self.intra = []        # 오늘 1분봉
        self.prev = []         # 전일 1분봉 (5분봉 EMA 예열)
        self.h60_prev = []     # 지난 며칠 60분봉
        self.warn = False      # 관리·경고·위험·과열
        self.vi = False        # 오늘 VI 발동 중
        self.bad_news = False  # 악재 공시 (TODO: 데이터 출처 미정 — 현재 항상 False)
        self.turnover_rt = 0.0  # 실시간 거래대금 (순위 API)
        self._cache = None

    def bars_upto(self, i):
        return [b for b in self.intra if b["t"] <= i]

    def price(self, i=None):
        b = self.intra if i is None else self.bars_upto(i)
        return b[-1]["c"] if b else (self.daily[-1]["c"] if self.daily else 0)


def today_bar(st, i):
    b = st.bars_upto(i)
    if not b: return None
    return dict(o=b[0]["o"], h=max(x["h"] for x in b), l=min(x["l"] for x in b), c=b[-1]["c"], v=sum(x["v"] for x in b), turn=sum(x["v"] * x["c"] for x in b))


def base(st, i):
    if st._cache and st._cache[0] == i: return st._cache[1]
    tb = today_bar(st, i)
    D = st.daily + ([tb] if tb else [])
    n = len(D) - 1
    if n < 30: return None
    C = [d["c"] for d in D]; H = [d["h"] for d in D]; L = [d["l"] for d in D]; O = [d["o"] for d in D]; V = [d["v"] for d in D]
    pr = D[n - 20:n]
    avgV = avg([d["v"] for d in pr]); avgT = avg([d["v"] * d["c"] for d in pr])
    frac = max(.2, (i + 1) / LAST) if tb else 1
    e20, e60, e120 = ema(C, 20), ema(C, 60), ema(C, 120)
    h1 = st.h60_prev + agg(st.bars_upto(i), 60, i)
    cross = -1
    for k in range(n, n - 10, -1):
        if e20[k] > e60[k] and e20[k - 1] <= e60[k - 1]: cross = n - k; break
    turn_now = tb["turn"] if tb else V[n] * C[n]
    v = dict(D=D, n=n, C=C, H=H, L=L, O=O, V=V, e20=e20, e60=e60, e120=e120, ma5=sma(C, 5), ma20=sma(C, 20), mc=macd(C), mf=mfi(H, L, C, V, 20),
             ob=obv(C, V), bw=bbw(C, 20), rs=rsi(C), m60=macd([b["c"] for b in h1]) if len(h1) >= 4 else None,
             last=C[n], pclose=C[n - 1], chg=(C[n] / C[n - 1] - 1) * 100, gap=(O[n] / C[n - 1] - 1) * 100,
             volR=V[n] / (avgV * frac) if avgV else 0, turnProj=turn_now / frac, turnNow=turn_now, avgT=avgT,
             hi20=max(d["h"] for d in pr), lo20=min(d["l"] for d in pr), cross20=cross,
             inv3=len(st.inv) >= 3 and all(x > 0 for x in st.inv[-3:]))
    st._cache = (i, v)
    return v


def score(st, mk, i):
    b = base(st, i)
    if b is None: return None
    m, n = MODES[mk], b["n"]
    bwp = [x for x in b["bw"][max(20, n - 120):n] if not math.isnan(x)]
    bw_rank = (sum(1 for x in bwp if x <= b["bw"][n - 1]) / len(bwp)) if bwp else 1
    mf = b["mf"]
    mfX = mf[n] > 50 and min(mf[n - 3:n]) <= 50
    m60x = False
    if b["m60"]:
        mm, gg, hs = b["m60"]; k = len(hs) - 1
        m60x = (mm[k] > gg[k] and mm[k - 1] <= gg[k - 1]) or (k >= 3 and hs[k] > hs[k - 1] > hs[k - 2] > hs[k - 3])
    range20 = max(b["H"][n - 19:]) / min(b["L"][n - 19:]) - 1
    obHi = b["ob"][n] >= max(b["ob"][n - 19:])
    dn = b["D"][n - 10:n]
    dv = sum(d["v"] for d in dn if d["c"] < d["o"]); uv = sum(d["v"] for d in dn if d["c"] >= d["o"])
    mc_m, mc_g, _ = b["mc"]
    buy = {
        "c1": (b["volR"] >= 2 and b["turnProj"] >= m["minTurn"] and b["last"] > b["hi20"], f"거래량 {b['volR']:.1f}배 · 거래대금(환산) {b['turnProj'] / 1e8:,.0f}억"),
        "c2": (b["e20"][n] > b["e60"][n] and b["cross20"] >= 0 and b["last"] > b["e20"][n], f"EMA20/60 {'정배열' if b['e20'][n] > b['e60'][n] else '역배열'}"),
        "c3": (b["e60"][n] > b["e60"][n - 5] and b["last"] > b["e120"][n], "EMA60 상승·EMA120 위" if b["last"] > b["e120"][n] else "EMA120 아래"),
        "c4": (range20 <= .15 and obHi, f"20일 변동폭 {range20 * 100:.1f}%"),
        "c5": (mfX or b["inv3"], f"MFI {mf[n]:.1f} · 외인+기관 3일 {'순매수' if b['inv3'] else '-'}"),
        "c6": (bw_rank <= .25 and (b["last"] / b["O"][n] - 1) >= .03, f"BB폭 하위 {bw_rank * 100:.0f}%"),
        "c7": (m60x, "60분봉 MACD 전환" if m60x else "-"),
    }
    risk = {
        "r1": (st.warn or st.vi or (b["gap"] >= m["gap"] and b["last"] < b["O"][n]), "관리·경고" if st.warn else "VI" if st.vi else f"갭 {b['gap']:+.1f}%"),
        "r2": (mc_m[n] < mc_g[n] and b["last"] < b["ma5"][n] and b["last"] < b["ma20"][n], "MACD 데드·5/20일선 아래"),
        "r3": (b["last"] < b["lo20"], f"20일 최저 {b['lo20']:,.0f}"),
        "r4": (dv >= uv * 1.5, f"음봉/양봉 거래량 {dv / (uv or 1):.2f}배"),
    }
    bs = sum(p for k, _, p in BUY if buy[k][0]); rs = sum(p for k, _, p in RISK if risk[k][0])
    liq = b["avgT"] >= m["minTurn"]
    return dict(buy=buy, risk=risk, bs=bs, rs=rs, liq=liq, pass_=bs >= m["pass_"], blocked=rs >= m["block"], ok=bs >= m["pass_"] and rs < m["block"] and liq)


def gate(sc, su):
    """셋업③은 점수표 대신 최소 거래대금 + 제도·갭 리스크만 검사 (v2 보완)."""
    if sc is None: return False
    return (sc["liq"] and not sc["risk"]["r1"][0]) if su == 3 else sc["ok"]


def setups(st, i, rank):
    """i = 마지막 마감 1분봉 인덱스 (5분봉 마감 시점에 호출). rank = 소속 시장 거래대금 순위."""
    t = agg(st.bars_upto(i), 5, i); p = agg(st.prev, 5)
    out = {1: (False, ""), 2: (False, ""), 3: (False, ""), "ema5": None}
    if len(t) < 2 or not st.daily: return out
    allb = p + t; e = ema([b["c"] for b in allb], 20); k = len(allb) - 1; cur, pv = allb[k], allb[k - 1]
    out["ema5"] = e[k]
    pc = st.daily[-1]["c"]; chg = cur["c"] / pc - 1
    dayHi = max(b["h"] for b in t); dayLo = min(b["l"] for b in t)
    last6 = allb[k - 5:k + 1]
    touch = any(b["l"] <= e[k - 5 + j] * 1.003 for j, b in enumerate(last6))
    hold = all(b["c"] >= e[k - 5 + j] * .99 for j, b in enumerate(last6))
    s1 = .04 <= chg <= .15 and rank <= 10 and touch and hold and cur["c"] > cur["o"] and cur["c"] > e[k] and pv["c"] <= pv["o"] and dayHi >= cur["c"] * 1.01
    out[1] = (s1, f"등락 {chg * 100:+.1f}% · {st.mkt} 거래대금 {rank}위 · 20이평 {'터치' if touch else '미터치'}/{'지지' if hold else '이탈'}")
    orh = max(b["h"] for b in t[:6]) if len(t) >= 6 else None
    ph = st.daily[-1]["h"]; lvl = ph if t[0]["o"] < ph else orh
    v3 = avg([b["v"] for b in allb[k - 3:k]])
    s2 = i < AM_END and lvl is not None and cur["c"] > lvl and pv["c"] <= lvl and cur["v"] >= v3 * 2
    out[2] = (s2, f"돌파 기준 {lvl:,.0f} · 거래량 {cur['v'] / (v3 or 1):.1f}배" if lvl else "기준 없음")
    lo = dayLo / pc - 1; maxV = max(b["v"] for b in allb[k - 12:k])
    s3 = -.08 <= lo <= -.05 and cur["v"] <= maxV / 3 and cur["l"] > pv["l"] and cur["c"] > cur["o"] and cur["c"] < e[k] and not st.bad_news
    out[3] = (s3, f"장중 저점 {lo * 100:+.1f}% · 거래량 최대 대비 {cur['v'] / (maxV or 1) * 100:.0f}%")
    return out
