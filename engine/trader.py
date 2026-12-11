"""봇: 모의투자(사이버머니)와 자동매매(토스 주문)가 같은 규칙을 씀."""
import time
from .strategy import MODES, SETUP, CLOSE_ALL, FEE_BUY, FEE_SELL, to_min, tick, gate, score


class Bot:
    def __init__(self, cfg, state=None, broker=None):
        self.cfg, self.broker = cfg, broker   # broker=None → 모의투자
        self.s = state or self.fresh()

    def fresh(self):
        c = self.cfg.get("cash0") or self.cfg.get("budget") or 10_000_000
        return dict(cash=c, cash0=c, pos={}, trades=[], eq=[], day=None, dayStart=c, halted=False, done={})

    @property
    def m(self): return MODES[self.cfg.get("mode", "base")]

    def su_on(self, su):
        return bool(self.m["set"][su]) and bool((self.cfg.get("su") or {}).get(str(su), self.m["default"][su]))

    def new_day(self, day, price_of):
        if self.s["day"] != day:
            self.s.update(day=day, dayStart=self.equity(price_of), halted=False, done={})

    def equity(self, price_of):
        return self.s["cash"] + sum(p["qty"] * (price_of(p["code"]) or p["entry"]) for p in self.s["pos"].values())

    # ---------------------------------------------------------- 체결
    def buy(self, code, name, px, su, why, i, price_of, log):
        m = self.m; eq = self.equity(price_of)
        amt = min(self.s["cash"], eq * m["weight"] / 100, self.cfg.get("maxOrder") or float("inf"))
        qty = int(amt // (px * (1 + FEE_BUY)))
        if qty < 1: return
        if self.broker:
            r = self.broker.buy(code, name, qty, px, f"{SETUP[su]} · {why}")
            if not r: return
            qty, px = r
        tp, sl = m["set"][su]; cost = qty * px; fee = cost * FEE_BUY
        self.s["cash"] -= cost + fee
        self.s["pos"][code] = dict(code=code, name=name, qty=qty, entry=px, cost=cost + fee, peak=px, su=su, t=i, tp=px * (1 + tp / 100), sl=px * (1 - sl / 100), half=False)
        self.s["done"][f"{code}{su}"] = 1
        self.s["trades"].append(dict(d=str(self.s["day"]), t=i, side="매수", code=code, name=name, px=px, qty=qty, amt=cost, why=[SETUP[su], why]))
        log(f"[{self.cfg['name']}] 매수 {name} {qty}주 @{px:,.0f} {SETUP[su]}")

    def sell(self, code, px, qty, why, i, log):
        p = self.s["pos"][code]; qty = min(qty, p["qty"])
        if self.broker:
            r = self.broker.sell(code, p["name"], qty, px, why)
            if not r: return
            qty, px = r
        gross = qty * px; fee = gross * FEE_SELL; cb = p["cost"] * qty / p["qty"]; pnl = gross - fee - cb
        self.s["cash"] += gross - fee; p["cost"] -= cb; p["qty"] -= qty
        if p["qty"] <= 0: del self.s["pos"][code]
        self.s["trades"].append(dict(d=str(self.s["day"]), t=i, side="매도", code=code, name=p["name"], px=px, qty=qty, amt=gross, pnl=pnl, pr=pnl / cb * 100, why=[why]))
        self.s["trades"] = self.s["trades"][-300:]
        log(f"[{self.cfg['name']}] 매도 {p['name']} {qty}주 @{px:,.0f} {why} ({pnl:+,.0f}원)")

    # ---------------------------------------------------------- 규칙
    def manage(self, i, stocks, s5, price_of, log):
        m = self.m
        for p in list(self.s["pos"].values()):
            st = stocks.get(p["code"])
            bar = next((b for b in reversed(st.intra) if b["t"] == i), None) if st else None
            if not bar: continue
            tp, sl = m["set"][p["su"]]; held = i - p["t"]; peak0 = p["peak"]
            stop = max(p["sl"], p["entry"]) if p["half"] else p["sl"]
            if bar["l"] <= stop:
                self.sell(p["code"], min(bar["o"], stop), p["qty"], "절반 익절 후 본전 이탈" if p["half"] else f"손절 -{sl}%", i, log); continue
            tr = m["trail"] / 100
            if peak0 >= p["entry"] * (1 + tr) and bar["l"] <= peak0 * (1 - tr):
                self.sell(p["code"], min(bar["o"], peak0 * (1 - tr)), p["qty"], f"추적손절 (고점 대비 -{m['trail']}%)", i, log); continue
            p["peak"] = max(p["peak"], bar["h"])
            if bar["h"] >= p["tp"]:
                if p["su"] == 2 and not p["half"]:
                    p["half"] = True; self.sell(p["code"], p["tp"], -(-p["qty"] // 2), f"익절 +{tp}% (절반)", i, log)
                    if p["code"] not in self.s["pos"]: continue
                elif p["su"] != 2:
                    self.sell(p["code"], p["tp"], p["qty"], f"익절 +{tp}%", i, log); continue
            if p["su"] == 3 and s5 and p["code"] in s5 and s5[p["code"]]["ema5"] and bar["c"] >= s5[p["code"]]["ema5"]:
                self.sell(p["code"], bar["c"], p["qty"], "5분 20이평선 복귀 익절", i, log); continue
            if p["su"] == 2 and held >= 90: self.sell(p["code"], bar["c"], p["qty"], "최대 보유 90분", i, log); continue
            if p["su"] == 3 and held >= 60: self.sell(p["code"], bar["c"], p["qty"], "최대 보유 60분", i, log); continue
            if i >= CLOSE_ALL - 1: self.sell(p["code"], bar["c"], p["qty"], "15:15 일괄 청산", i, log)
        if not self.s["halted"] and self.equity(price_of) <= self.s["dayStart"] * (1 - m["dayLoss"] / 100):
            self.s["halted"] = True
            for p in list(self.s["pos"].values()):
                self.sell(p["code"], price_of(p["code"]), p["qty"], f"일 손실 한도 -{m['dayLoss']}% 도달", i, log)

    def enter(self, i, codes, stocks, s5, price_of, log):
        m = self.m
        if self.s["halted"] or not self.cfg.get("on") or i + 1 < to_min(m["start"]) or i + 1 > to_min(m["end"]): return
        for code in codes:
            if code in self.s["pos"] or code not in s5: continue
            st = stocks[code]; sc = score(st, self.cfg["mode"], i)
            for su in (1, 2, 3):
                if not self.su_on(su) or self.s["done"].get(f"{code}{su}") or not s5[code][su][0] or not gate(sc, su): continue
                px = price_of(code); px = px + tick(px)
                self.buy(code, st.name, px, su, f"매수점수 {sc['bs']} · 위험 {sc['rs']}", i, price_of, log)
                break


class TossBroker:
    """자동매매 주문. dry=True 면 주문을 만들기만 하고 보내지 않음."""

    def __init__(self, toss, dry, log, olog):
        self.t, self.dry, self.log, self.olog = toss, dry, log, olog

    def _go(self, side, code, name, qty, px, why):
        tag = "매수" if side == "BUY" else "매도"
        if self.dry:
            self.olog(f"[드라이런] {tag} {name} {qty}주 @{px:,.0f} — {why}")
            return qty, px
        try:
            oid = self.t.order(code, side, qty)
        except Exception as e:
            self.olog(f"[실패] {tag} {name} {qty}주 — {e}"); return None
        for _ in range(10):  # 최대 5초 체결 확인
            time.sleep(.5)
            try:
                d = self.t.order_detail(oid); ex = d.get("execution") or {}
                fq = float(ex.get("filledQuantity") or 0)
                if fq > 0 and d.get("status") in ("FILLED", "PARTIAL_FILLED"):
                    fp = float(ex.get("averageFilledPrice") or px)
                    self.olog(f"[체결] {tag} {name} {int(fq)}/{qty}주 @{fp:,.0f} — {why} (주문 {oid})")
                    return int(fq), fp
                if d.get("status") in ("REJECTED", "CANCELED"):
                    self.olog(f"[거부] {tag} {name} — 상태 {d.get('status')}"); return None
            except Exception as e:
                self.log(f"체결 확인 오류 {e}")
        self.olog(f"[미확인] {tag} {name} {qty}주 주문 {oid} — 5초 내 체결 확인 안 됨 (앱 기록은 주문가로 가정)")
        return qty, px

    def buy(self, code, name, qty, px, why): return self._go("BUY", code, name, qty, px, why)

    def sell(self, code, name, qty, px, why): return self._go("SELL", code, name, qty, px, why)
