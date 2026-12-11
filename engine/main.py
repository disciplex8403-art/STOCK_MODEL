"""주식도우미 매매 엔진 — 클라우드 서버에서 상시 실행 (systemd: stock-engine).

장 운영일 09:00~15:30 동안 1분마다 시세를 받고, 5분봉 마감마다 전략표로 판단해
모의투자 봇과 자동매매 봇을 돌리고, 결과를 저장소 data 브랜치에 올립니다.
"""
import json, os, subprocess, sys, time, traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .toss import Toss, TossError
from .market import Market, minute_index
from .trader import Bot, TossBroker
from .publish import Publisher
from .strategy import LAST, MODES, MK, SETUP, BUY, RISK, score, setups, gate, hhmm, agg, base

KST = ZoneInfo("Asia/Seoul")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
STATE = os.path.join(HERE, "state")
VERSION = "0.1.0"
LOGS, OLOGS, EVENTS = [], [], []


def now(): return datetime.now(KST).replace(tzinfo=None)


def log(t):
    line = f"{now():%m-%d %H:%M:%S} {t}"; print(line, flush=True)
    LOGS.append(line); del LOGS[:-200]


def olog(t):
    line = f"{now():%m-%d %H:%M:%S} {t}"; print("ORDER " + line, flush=True)
    OLOGS.append(line); del OLOGS[:-300]
    save_json("orders.json", OLOGS)


def load_env():
    p = os.path.join(HERE, ".env")
    if os.path.exists(p):
        for line in open(p):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"'))


def save_json(name, obj):
    os.makedirs(STATE, exist_ok=True)
    tmp = os.path.join(STATE, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(STATE, name))


def load_json(name, d):
    try: return json.load(open(os.path.join(STATE, name), encoding="utf-8"))
    except Exception: return d


def load_config():
    try: return json.load(open(os.path.join(REPO, "config", "engine.json"), encoding="utf-8"))
    except Exception as e:
        log(f"config/engine.json 읽기 실패: {e}"); return {"bots": [], "auto": {"on": False}, "fav": []}


def git_pull():
    r = subprocess.run(["git", "-C", REPO, "pull", "-q", "--ff-only"], capture_output=True, text=True)
    if r.returncode: log(f"git pull 실패: {r.stderr.strip()[:150]}")
    return subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


class Engine:
    def __init__(self):
        load_env()
        cid, sec = os.environ.get("TOSS_CLIENT_ID", ""), os.environ.get("TOSS_CLIENT_SECRET", "")
        if not cid or not sec:
            log("TOSS_CLIENT_ID / TOSS_CLIENT_SECRET 이 engine/.env 에 없습니다. 키를 넣고 재시작하세요.")
            while True: time.sleep(3600)
        self.live_allowed = os.environ.get("LIVE_TRADING", "0") == "1"   # 서버 쪽 실주문 잠금 (이중 잠금)
        self.toss = Toss(cid, sec)
        self.mkt = Market(self.toss, log)
        self.pub = Publisher(REPO, log)
        self.head = git_pull()
        self.cfg = load_config()
        self.day = None; self.cal = None; self.open = False
        self.last_i = -2; self.last_push = 0; self.last_cfg = 0
        OLOGS.extend(load_json("orders.json", []))
        self.build_bots()

    def build_bots(self):
        saved = load_json("bots.json", {})
        self.bots = [Bot(c, saved.get(c["id"])) for c in self.cfg.get("bots", [])]
        a = dict(self.cfg.get("auto", {}), id="auto", name="자동매매")
        dry = a.get("dry", True) or not self.live_allowed
        self.auto = Bot(a, saved.get("auto"), TossBroker(self.toss, dry, log, olog))
        log(f"봇 {len(self.bots)}개 · 자동매매 {'켜짐' if a.get('on') else '꺼짐'} ({'드라이런' if dry else '실주문'})")

    def all_bots(self): return self.bots + [self.auto]

    def reload_config(self):
        """앱에서 바꾼 config/engine.json 을 상태를 유지한 채 반영 (봇 추가·삭제·설정 변경·새로 시작·긴급 정지)."""
        git_pull()
        new = load_config()
        if new == self.cfg: return
        self.cfg = new
        old = {b.cfg["id"]: b for b in self.bots}
        bots = []
        for c in new.get("bots", []):
            b = old.get(c["id"])
            if b is None:
                b = Bot(c); b.new_day(str(self.day), self.price_of); log(f"봇 추가: {c.get('name')}")
            else:
                b.cfg = c
            if c.get("reset") and c.get("reset") != b.s.get("resetTag"):
                b.s = b.fresh(); b.s["resetTag"] = c["reset"]; b.s["day"] = str(self.day); log(f"봇 새로 시작: {c.get('name')}")
            bots.append(b)
        self.bots = bots
        a = dict(new.get("auto", {}), id="auto", name="자동매매")
        kill = a.get("kill")
        self.auto.cfg = a
        self.auto.broker.dry = a.get("dry", True) or not self.live_allowed
        if kill and kill != self.auto.s.get("killTag"):
            self.auto.s["killTag"] = kill
            olog("⛔ 앱에서 긴급 정지 요청 → 자동매매 보유 전량 시장가 청산")
            for p in list(self.auto.s["pos"].values()):
                self.auto.sell(p["code"], self.price_of(p["code"]), p["qty"], "사용자 긴급 정지", max(self.last_i, 0), log)
        log(f"설정 반영: 봇 {len(self.bots)}개 · 자동매매 {'켜짐' if a.get('on') else '꺼짐'} ({'드라이런' if self.auto.broker.dry else '실주문'})")

    def price_of(self, code):
        st = self.mkt.stocks.get(code)
        return st.price() if st else 0

    # ---------------------------------------------------------- 하루 시작
    def prep(self, d):
        self.day = d; EVENTS.clear()
        try:
            self.cal = self.toss.calendar()
            today = (self.cal or {}).get("today") or {}
            self.open = bool(today.get("integrated"))
        except TossError as e:
            log(f"장 운영 정보 실패: {e} — 평일이면 개장으로 가정"); self.open = d.weekday() < 5
        if not self.open:
            log("오늘은 휴장일입니다."); return
        head = git_pull()
        if head != self.head:
            log("새 코드가 있어 재시작합니다."); sys.exit(0)
        self.cfg = load_config(); self.build_bots()
        self.mkt.prep_day(d)
        self.mkt.refresh_universe("1d")
        for c in self.watch(): self.mkt.ensure(c)
        for b in self.all_bots(): b.new_day(str(d), self.price_of)
        log(f"오늘 감시 {len(self.mkt.stocks)}종목 준비 완료")

    def watch(self):
        fav = self.cfg.get("fav", [])
        held = [c for b in self.all_bots() for c in b.s["pos"]]
        return list(dict.fromkeys(self.mkt.universe + fav + held))

    # ---------------------------------------------------------- 1분 처리
    def step(self, i):
        boundary = (i + 1) % 5 == 0 or i >= LAST - 1
        if boundary:
            try: self.reload_config()
            except Exception as e: log(f"설정 반영 오류: {e}")
            self.mkt.refresh_universe()
            for c in self.watch(): self.mkt.ensure(c)
        codes = [c for c in self.watch() if c in self.mkt.stocks]
        self.mkt.update_intra(codes)
        s5 = None
        if boundary:
            s5 = {}
            for c in codes:
                try:
                    r = setups(self.mkt.stocks[c], i, self.mkt.rank(c))
                    s5[c] = r
                except Exception as e:
                    log(f"{c} 셋업 계산 오류: {e}")
        for b in self.all_bots():
            if b is self.auto and not b.cfg.get("on") and not b.s["pos"]: continue
            try:
                b.manage(i, self.mkt.stocks, s5, self.price_of, log)
                if s5:
                    uni = [c for c in (self.cfg.get("fav", []) if b.cfg.get("uni") == "fav" else self.mkt.universe) if c in s5]
                    b.enter(i, uni, self.mkt.stocks, s5, self.price_of, log)
                if boundary:
                    b.s["eq"].append([str(self.day), i, round(b.equity(self.price_of))]); b.s["eq"] = b.s["eq"][-600:]
            except Exception:
                log(f"[{b.cfg.get('name')}] 오류: {traceback.format_exc()[-300:]}")
        if s5: self.scan(i, s5)
        save_json("bots.json", {b.cfg["id"]: b.s for b in self.all_bots()})

    def scan(self, i, s5):
        for c in self.cfg.get("fav", []):
            st = self.mkt.stocks.get(c)
            if not st or c not in s5: continue
            def add(typ, txt, why, cls):
                if any(e["key"] == c + typ and (not typ.startswith("s") or i - e["t"] < 30) for e in EVENTS): return
                EVENTS.insert(0, dict(key=c + typ, t=i, code=c, name=st.name, type=typ, txt=txt, why=why, cls=cls))
            for su in (1, 2, 3):
                if s5[c][su][0]:
                    ok = [MODES[k]["name"] for k in MK if MODES[k]["set"][su] and gate(score(st, k, i), su)]
                    add(f"s{su}", f"셋업 {SETUP[su]}", [s5[c][su][1], f"통과 모드: {', '.join(ok)}" if ok else "점수표 미통과"], "up" if ok else "hot")
            for k in MK:
                sc = score(st, k, i)
                if not sc: continue
                if sc["pass_"]: add("p" + k, f"매수 후보 통과 ({MODES[k]['name']})", [f"매수 {sc['bs']} · 위험 {sc['rs']}"], "ok")
                if sc["blocked"]: add("b" + k, f"매수 금지 ({MODES[k]['name']})", [", ".join(n for r, n, _ in RISK if sc["risk"][r][0])], "dn")
        del EVENTS[300:]

    # ---------------------------------------------------------- 앱용 데이터
    def snapshot(self, i):
        mk = {}
        detail = set(self.cfg.get("fav", [])) | {c for b in self.all_bots() for c in b.s["pos"]}
        for c, st in self.mkt.stocks.items():
            b = base(st, i)
            if not b: continue
            row = dict(name=st.name, mkt=st.mkt, rank=self.mkt.rank(c), price=b["last"], chg=round(b["chg"], 2), turn=round(b["turnNow"]),
                       avgT=round(b["avgT"]), warn=st.warn, vi=st.vi, sc={})
            for k in MK:
                sc = score(st, k, i)
                if sc: row["sc"][k] = dict(bs=sc["bs"], rs=sc["rs"], ok=sc["ok"], liq=sc["liq"],
                                           buy={x: [sc["buy"][x][0], sc["buy"][x][1]] for x, _, _ in BUY},
                                           risk={x: [sc["risk"][x][0], sc["risk"][x][1]] for x, _, _ in RISK})
            if c in detail:
                n = b["n"]
                row["daily"] = [[d["o"], d["h"], d["l"], d["c"], d["v"]] for d in b["D"][-130:]]
                row["m5"] = [[x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]] for x in agg(st.prev, 5)[-30:] + agg(st.bars_upto(i), 5, i)]
                row["ind"] = dict(rsi=b["rs"][n], mfi=b["mf"][n], e20=b["e20"][n], e60=b["e60"][n], e120=b["e120"][n], hi20=b["hi20"], lo20=b["lo20"], volR=b["volR"])
            mk[c] = row
        return mk

    def publish(self, i, force=False):
        if not force and time.time() - self.last_push < 110: return
        self.last_push = time.time()
        st = dict(version=VERSION, updatedAt=f"{now():%Y-%m-%d %H:%M:%S}", day=str(self.day), open=self.open, minute=i,
                  clock=hhmm(i + 1) if i >= 0 else "-", live=self.live_allowed and not self.auto.cfg.get("dry", True),
                  autoOn=bool(self.auto.cfg.get("on")), universe=self.mkt.universe, logs=LOGS[-60:])
        files = {"status.json": st, "signals.json": EVENTS[:150], "orders.json": OLOGS[-200:],
                 "bots.json": [dict(cfg=b.cfg, s=b.s, eq_now=round(b.equity(self.price_of))) for b in self.all_bots()]}
        if self.mkt.names and not getattr(self, "names_sent", None) == str(self.day):
            files["names.json"] = [[c, n, m] for c, (n, m) in self.mkt.names.items()]; self.names_sent = str(self.day)
        if self.open and i >= -1:
            idx = LAST - 1 if minute_index(now()) > LAST else max(i, 0)   # 장 마감 후에는 하루 전체 기준
            files["market.json"] = self.snapshot(idx)
        try: self.pub.push(files)
        except Exception as e: log(f"게시 오류: {e}")

    # ---------------------------------------------------------- 메인 루프
    def run(self):
        log(f"엔진 시작 v{VERSION}")
        while True:
            t = now(); d = t.date()
            if d != self.day and t.hour * 60 + t.minute >= 8 * 60 + 40:
                try: self.prep(d)
                except Exception: log(f"준비 오류: {traceback.format_exc()[-400:]}"); time.sleep(60); continue
                self.publish(-1, force=True)
            mi = minute_index(t)
            if self.day == d and self.open and 1 <= mi <= LAST + 5:
                i = min(mi - 1, LAST - 1)
                if i != self.last_i:
                    self.last_i = i
                    try: self.step(i)
                    except Exception: log(f"처리 오류: {traceback.format_exc()[-400:]}")
                    self.publish(i, force=(i + 1) % 5 == 0 or i >= LAST - 1)
            elif time.time() - self.last_push > 300:
                try: self.reload_config()
                except Exception as e: log(f"설정 반영 오류: {e}")
                self.publish(self.last_i, force=True)
            nxt = (t + timedelta(minutes=1)).replace(second=6, microsecond=0)   # 매분 6초에 (봉 마감 반영 대기)
            time.sleep(max(1, (nxt - now()).total_seconds()))


if __name__ == "__main__":
    Engine().run()
