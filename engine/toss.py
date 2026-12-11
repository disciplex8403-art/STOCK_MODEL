"""토스증권 Open API 클라이언트 (최소 기능).

- 토큰은 키 하나당 1개만 유효 → 이 엔진만 토큰을 발급하고 파일에 캐시해 재시작해도 재사용.
- 초당 호출 제한(API 그룹별 5~20회)을 넘지 않도록 전역으로 초당 8회까지만 호출.
"""
import json, os, threading, time, uuid
from datetime import datetime
import requests

BASE = "https://openapi.tossinvest.com"
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(HERE, "state", "token.json")


class TossError(Exception):
    pass


class Toss:
    def __init__(self, client_id, client_secret, rps=8):
        self.cid, self.csec = client_id, client_secret
        self.s = requests.Session()
        self.lock = threading.Lock()
        self.gap, self.last = 1.0 / rps, 0.0
        self.tok, self.exp, self.acct = None, 0, None
        try:
            d = json.load(open(TOKEN_FILE))
            if d.get("cid") == client_id and d["exp"] > time.time() + 600:
                self.tok, self.exp = d["tok"], d["exp"]
        except Exception:
            pass

    # ---------------------------------------------------------- 공통
    def _wait(self):
        with self.lock:
            d = self.last + self.gap - time.time()
            if d > 0: time.sleep(d)
            self.last = time.time()

    def token(self):
        if self.tok and time.time() < self.exp - 300: return self.tok
        r = self.s.post(BASE + "/oauth2/token", data=dict(grant_type="client_credentials", client_id=self.cid, client_secret=self.csec), timeout=10)
        if r.status_code != 200:
            raise TossError(f"토큰 발급 실패 HTTP {r.status_code}: {r.text[:200]}" + (" (허용 IP 미등록?)" if r.status_code == 403 else ""))
        j = r.json()
        self.tok, self.exp = j["access_token"], time.time() + int(j.get("expires_in", 86400))
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        with open(TOKEN_FILE, "w") as f: json.dump(dict(cid=self.cid, tok=self.tok, exp=self.exp), f)
        os.chmod(TOKEN_FILE, 0o600)
        return self.tok

    def req(self, method, path, params=None, body=None, account=False, retry=3):
        for n in range(retry):
            self._wait()
            h = {"Authorization": "Bearer " + self.token()}
            if account:
                if self.acct is None: self.accounts()
                h["X-Tossinvest-Account"] = str(self.acct)
            try:
                r = self.s.request(method, BASE + path, params=params, json=body, headers=h, timeout=10)
            except requests.RequestException as e:
                if n == retry - 1: raise TossError(f"{path} 네트워크 오류: {e}")
                time.sleep(1 + n); continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(1 + n * 2); continue
            if r.status_code == 401 and n == 0:
                self.tok = None; continue
            if r.status_code >= 400:
                raise TossError(f"{path} HTTP {r.status_code}: {r.text[:200]}")
            j = r.json()
            return j.get("result", j) if isinstance(j, dict) else j
        raise TossError(f"{path} 재시도 초과")

    # ---------------------------------------------------------- 계좌·주문
    def accounts(self):
        self._wait()
        r = self.s.get(BASE + "/api/v1/accounts", headers={"Authorization": "Bearer " + self.token()}, timeout=10)
        if r.status_code >= 400: raise TossError(f"계좌 조회 HTTP {r.status_code}: {r.text[:200]}")
        j = r.json(); L = j.get("result", j)
        if isinstance(L, dict): L = L.get("accounts") or L.get("items") or []
        if not L: raise TossError("계좌가 없습니다")
        self.acct = L[0].get("accountSeq")
        return L

    def buying_power(self):
        return self.req("GET", "/api/v1/buying-power", params={"currency": "KRW"}, account=True)

    def holdings(self):
        return self.req("GET", "/api/v1/holdings", account=True)

    def order(self, symbol, side, qty):
        """국내 시장가 주문. 반환: orderId"""
        body = dict(clientOrderId="se-" + uuid.uuid4().hex[:20], symbol=symbol, side=side, orderType="MARKET", timeInForce="DAY", quantity=str(int(qty)))
        r = self.req("POST", "/api/v1/orders", body=body, account=True, retry=1)
        return r.get("orderId")

    def order_detail(self, oid):
        return self.req("GET", f"/api/v1/orders/{oid}", account=True)

    # ---------------------------------------------------------- 시세
    def calendar(self):
        return self.req("GET", "/api/v1/market-calendar/KR")

    def stocks_all(self, market):
        return self.req("GET", "/api/v1/stocks/all", params=dict(market=market, securityType="STOCK"))

    def rankings(self, count=100):
        r = self.req("GET", "/api/v1/rankings", params=dict(type="MARKET_TRADING_AMOUNT", marketCountry="KR", duration="realtime", count=count))
        return r.get("rankings", []) if isinstance(r, dict) else r

    def candles(self, symbol, interval, count=200, before=None):
        p = dict(symbol=symbol, interval=interval, count=count)
        if before: p["before"] = before
        r = self.req("GET", "/api/v1/candles", params=p)
        out = []
        for c in r.get("candles", []):
            out.append(dict(ts=parse_ts(c["timestamp"]), o=float(c["openPrice"]), h=float(c["highPrice"]), l=float(c["lowPrice"]), c=float(c["closePrice"]), v=float(c["volume"])))
        out.sort(key=lambda x: x["ts"])
        return out, r.get("nextBefore")

    def candles_many(self, symbol, interval, total):
        out, before = [], None
        while len(out) < total:
            part, before = self.candles(symbol, interval, min(200, total - len(out)), before)
            if not part: break
            out = part + out
            if not before: break
        dedup = {c["ts"]: c for c in out}
        return [dedup[k] for k in sorted(dedup)]

    def investor(self, symbol, count=10):
        r = self.req("GET", f"/api/v1/stocks/{symbol}/investor-trading", params=dict(count=count))
        recs = r.get("records", []) if isinstance(r, dict) else []
        out = []
        for x in recs:
            f = (x.get("foreigner") or {}).get("netBuyVolume") or 0
            g = (x.get("institution") or {}).get("netBuyVolume") or 0
            out.append((x.get("date"), float(f) + float(g)))
        return sorted(out)

    def warnings(self, symbol):
        r = self.req("GET", f"/api/v1/stocks/{symbol}/warnings")
        return r if isinstance(r, list) else []


def parse_ts(s):
    """'2026-12-11T09:01:00+09:00' → datetime (KST 로컬)"""
    s = s.replace("Z", "+00:00")
    d = datetime.fromisoformat(s)
    if d.tzinfo:
        from zoneinfo import ZoneInfo
        d = d.astimezone(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)
    return d
