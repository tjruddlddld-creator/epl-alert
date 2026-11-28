import os
import json
import datetime
import requests
import pytz

# GitHub Secrets에서 불러오는 설정값
API_KEY = os.environ.get("API_FOOTBALL_KEY")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")

API_HOST = "v3.football.api-sports.io"
HEADERS = {
    "x-rapidapi-host": API_HOST,
    "x-rapidapi-key": API_KEY or ""
}

SEASON = 2026
TARGET_LEAGUES = {
    39: "EPL",
    2: "UCL",
    3: "UEL",
    848: "UECL"
}

def save_json(data):
    """에러가 나더라도 위젯이 읽을 수 있도록 무조건 JSON 파일을 생성합니다."""
    with open("today_matches.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_epl_team_ids():
    """2026-27 시즌 EPL 참가 20개 팀의 ID를 가져옵니다."""
    url = f"https://{API_HOST}/teams"
    params = {"league": 39, "season": SEASON}
    try:
        res = requests.get(url, headers=HEADERS, params=params, timeout=10).json()
        if res.get("errors"):
            print("API 에러 메시지:", res.get("errors"))
            return {}, str(res.get("errors"))
        teams = {item["team"]["id"]: item["team"]["name"] for item in res.get("response", [])}
        return teams, None
    except Exception as e:
        print(f"EPL 팀 목록 조회 실패: {e}")
        return {}, str(e)

def schedule_ntfy_notification(first_match_dt, matches):
    """ntfy.sh를 이용해 하루에 한 번, 첫 경기 시작 정확히 1시간 전에 푸시 알림을 예약합니다."""
    if not NTFY_TOPIC or not matches:
        return

    notify_dt = first_match_dt - datetime.timedelta(hours=1)
    kst = pytz.timezone("Asia/Seoul")
    now_kst = datetime.datetime.now(kst)

    delay_header = "immediate" if notify_dt <= now_kst else str(int(notify_dt.timestamp()))

    lines = [f"[{m['comp']}] {m['time']} {m['home']} vs {m['away']}" for m in matches]
    body_text = "\n".join(lines)

    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=body_text.encode("utf-8"),
            headers={
                "Title": "⚽ 곧 EPL 경기가 시작됩니다! (1시간 전)",
                "At": delay_header,
                "Tags": "soccer"
            },
            timeout=10
        )
        print(f"ntfy 알림 예약 완료 (발송 예정: {notify_dt.strftime('%Y-%m-%d %H:%M KST')})")
    except Exception as e:
        print(f"ntfy 알림 예약 실패: {e}")

def fetch_matches():
    kst = pytz.timezone("Asia/Seoul")
    now_kst = datetime.datetime.now(kst)
    updated_str = now_kst.strftime("%Y-%m-%d %H:%M KST")

    if not API_KEY:
        print("API_FOOTBALL_KEY가 설정되지 않았습니다.")
        save_json({"updated_at": updated_str, "count": 0, "matches": [], "error": "API_KEY 없음"})
        return

    epl_teams, err_msg = get_epl_team_ids()
    if not epl_teams:
        print(f"팀 목록을 가져오지 못했습니다: {err_msg}")
        save_json({"updated_at": updated_str, "count": 0, "matches": [], "error": err_msg or "팀 조회 실패"})
        return

    today_kst_str = now_kst.strftime("%Y-%m-%d")
    day1_kst_str = (now_kst + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    day2_kst_str = (now_kst + datetime.timedelta(days=2)).strftime("%Y-%m-%d")

    # 오늘, 내일, 모레(2일 후)까지 총 3일 치 한국 시간(KST) 경기 수집
    target_dates = {today_kst_str, day1_kst_str, day2_kst_str}

    # 시차(UTC <-> KST)를 고려해 어제부터 3일 후까지 API 조회
    dates_to_query = [
        (now_kst - datetime.timedelta(days=1)).strftime("%Y-%m-%d"),
        today_kst_str,
        day1_kst_str,
        day2_kst_str,
        (now_kst + datetime.timedelta(days=3)).strftime("%Y-%m-%d")
    ]

    filtered_matches = []
    seen_fixture_ids = set()

    for query_date in dates_to_query:
        url = f"https://{API_HOST}/fixtures"
        params = {"date": query_date, "season": SEASON}
        try:
            res = requests.get(url, headers=HEADERS, params=params, timeout=10).json()
            for fixture in res.get("response", []):
                fix_id = fixture["fixture"]["id"]
                if fix_id in seen_fixture_ids:
                    continue

                league_id = fixture["league"]["id"]
                if league_id not in TARGET_LEAGUES:
                    continue

                home_id = fixture["teams"]["home"]["id"]
                away_id = fixture["teams"]["away"]["id"]
                if home_id not in epl_teams and away_id not in epl_teams:
                    continue

                utc_dt_str = fixture["fixture"]["date"]
                utc_dt = datetime.datetime.fromisoformat(utc_dt_str.replace("Z", "+00:00"))
                kst_dt = utc_dt.astimezone(kst)

                # 한국 시간(KST) 기준 오늘, 내일, 2일 후 날짜에 해당하고 아직 시작 전인 경기
                if kst_dt.strftime("%Y-%m-%d") in target_dates and kst_dt >= now_kst:
                    seen_fixture_ids.add(fix_id)
                    filtered_matches.append({
                        "timestamp": int(kst_dt.timestamp()),
                        "kst_dt": kst_dt,
                        "date": kst_dt.strftime("%m/%d"),
                        "time": kst_dt.strftime("%H:%M"),
                        "comp": TARGET_LEAGUES[league_id],
                        "home": fixture["teams"]["home"]["name"],
                        "away": fixture["teams"]["away"]["name"]
                    })
        except Exception as e:
            print(f"{query_date} 일정 조회 오류: {e}")

    # 킥오프 시간순 정렬
    filtered_matches.sort(key=lambda x: x["timestamp"])

    # 가장 빠른 첫 경기 시작 정확히 1시간 전에 푸시 알림 예약 (알림 본문에는 3일 치 일정 모두 포함)
    if filtered_matches:
        first_match_dt = filtered_matches[0]["kst_dt"]
        schedule_ntfy_notification(first_match_dt, filtered_matches)

    clean_matches = [{k: v for k, v in m.items() if k != "kst_dt"} for m in filtered_matches]

    save_json({
        "updated_at": updated_str,
        "count": len(clean_matches),
        "matches": clean_matches
    })
    print(f"총 {len(clean_matches)}개 경기(오늘~2일 후) 저장 완료.")

if __name__ == "__main__":
    fetch_matches()