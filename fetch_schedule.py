name: Daily EPL & European Matches Update
on:
schedule:
# 매일 UTC 03:00 = 한국 시간(KST) 낮 12시 00분에 자동 실행
# (낮 12시에 일정을 확인해 그날 밤/새벽 첫 경기 1시간 전 알림을 예약합니다)
- cron: '0 3 * * *'
workflow_dispatch:
permissions:
contents: write
jobs:
update-schedule:
runs-on: ubuntu-latest
steps:
- name: 저장소 코드 체크아웃
uses: actions/checkout@v4
- name: Python 환경 설정
uses: actions/setup-python@v5
with:
python-version: '3.11'
- name: 필수 라이브러리 설치
run: |
pip install requests pytz
- name: 경기 일정 수집 및 1시간 전 알림 예약
env:
API_FOOTBALL_KEY: ${{ secrets.API_FOOTBALL_KEY }}
NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}
run: |
python fetch_schedule.py
- name: 변경된 경기 일정 JSON 파일 자동 커밋 및 푸시
run: |
git config --local user.email "github-actions[bot]@users.noreply.github.com"
git config --local user.name "github-actions[bot]"
git add today_matches.json
git diff --quiet && git diff --staged --quiet || (git commit -m "Update EPL match schedule" && git push)