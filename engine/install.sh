#!/usr/bin/env bash
# 주식도우미 엔진 설치 (Ubuntu 22.04/24.04).  사용: bash ~/stock_model/engine/install.sh
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENG="$REPO/engine"
echo "== 1/5 시간대: 서울"
sudo timedatectl set-timezone Asia/Seoul || true

echo "== 2/5 패키지 설치"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip git >/dev/null

echo "== 3/5 파이썬 환경"
python3 -m venv "$ENG/.venv"
"$ENG/.venv/bin/pip" install -q --upgrade pip
"$ENG/.venv/bin/pip" install -q -r "$ENG/requirements.txt"

echo "== 4/5 키 파일"
if [ ! -f "$ENG/.env" ]; then cp "$ENG/.env.example" "$ENG/.env"; fi
chmod 600 "$ENG/.env"
git -C "$REPO" config user.name "stock-engine"; git -C "$REPO" config user.email "stock-engine@localhost"

echo "== 5/5 자동 실행 등록 (systemd)"
sudo tee /etc/systemd/system/stock-engine.service >/dev/null <<EOF
[Unit]
Description=Stock helper trading engine
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$REPO
ExecStart=$ENG/.venv/bin/python -m engine.main
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable stock-engine >/dev/null

echo
echo "설치 완료. 다음 순서:"
echo "  1) 키 넣기:      nano $ENG/.env     (저장: Ctrl+O, Enter / 나가기: Ctrl+X)"
echo "  2) 연결 점검:    cd $REPO && engine/.venv/bin/python -m engine.probe"
echo "  3) 엔진 시작:    sudo systemctl restart stock-engine"
echo "  4) 로그 보기:    journalctl -u stock-engine -f     (나가기: Ctrl+C)"
