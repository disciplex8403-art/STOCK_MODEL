"""엔진 결과를 저장소의 data 브랜치에 올림 (커밋 1개를 계속 덮어써서 기록이 쌓이지 않음).

앱은 GitHub API로 data 브랜치의 data/*.json 을 읽습니다.
"""
import json, os, subprocess

HOME = os.path.expanduser("~")
DIR = os.path.join(HOME, "stock_data")


def _git(*a, check=True):
    return subprocess.run(["git", "-C", DIR, *a], check=check, capture_output=True, text=True)


class Publisher:
    def __init__(self, repo_dir, log):
        self.log = log
        url = subprocess.run(["git", "-C", repo_dir, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
        if not os.path.isdir(os.path.join(DIR, ".git")):
            os.makedirs(DIR, exist_ok=True)
            subprocess.run(["git", "init", "-q", DIR], check=True)
            _git("remote", "add", "origin", url)
            _git("checkout", "-q", "--orphan", "data")
            _git("config", "user.name", "stock-engine"); _git("config", "user.email", "stock-engine@localhost")
        self.first = _git("rev-parse", "HEAD", check=False).returncode != 0

    def push(self, files: dict):
        os.makedirs(os.path.join(DIR, "data"), exist_ok=True)
        for name, obj in files.items():
            with open(os.path.join(DIR, "data", name), "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        _git("add", "-A")
        r = _git("commit", "-q", "-m", "engine data", check=False) if self.first else _git("commit", "-q", "--amend", "-m", "engine data", check=False)
        self.first = False
        p = _git("push", "-q", "-f", "origin", "data", check=False)
        if p.returncode != 0: self.log(f"data 브랜치 올리기 실패: {p.stderr.strip()[:200]}")
        return p.returncode == 0
