# 주식도우미 (STOCK_MODEL)

국장 단타 전략표(엑셀 v3 + 앱 보완 v2)로 국내주식을 분석하고, 사이버머니 모의투자와 토스증권 Open API 자동매매를 하는 앱입니다.

## 구조

| 위치 | 역할 |
|---|---|
| `docs/` | 앱 화면 (Capacitor WebView). 바뀌면 GitHub Actions가 APK를 다시 빌드 |
| `engine/` | 집 PC에서 도는 매매 엔진 (예정): 장중 1분마다 시세 수집 → 전략 판단 → 토스증권 주문 |
| `.github/workflows/build-apk.yml` | APK 빌드 → Releases의 `apk` 태그에 `stock-signal.apk` 게시 |

## 실행 구조

- **집 PC 엔진**이 토스증권 API를 호출합니다. 토스증권은 허용 IP를 등록한 곳에서만 API를 받으므로, 집 공인 IP를 WTS > Open API > 허용 IP 관리에 등록합니다.
- **앱**은 데모·모니터링·설정 화면입니다. 엔진 상태와 봇 기록을 보여 주고 설정을 바꿉니다.
- **송수신은 이 저장소를 거칩니다** (코인신호와 같은 방식). 엔진은 `docs/data/`에 상태·봇 기록·신호(JSON)를 커밋하고, 앱은 GitHub API로 읽습니다. 앱에서 바꾼 설정은 `docs/data/*_config.json`으로 커밋되고 엔진이 다음 주기에 읽습니다. 반영까지 1~2분 걸립니다.
- `docs/data/` 커밋은 APK 재빌드를 일으키지 않도록 워크플로에서 제외합니다.
- API 키(client_id·client_secret)는 저장소에 절대 올리지 않습니다. PC의 `.env`(예정)와 앱 기기 저장소에만 둡니다.

## APK 받기

Actions의 build-apk가 끝나면 Releases > `apk` > `stock-signal.apk` 를 폰에서 내려받아 설치합니다.
