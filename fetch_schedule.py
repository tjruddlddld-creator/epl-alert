import os
import json
import datetime
import requests
import pytz

# GitHub Secrets에서 불러오는 설정값
API_KEY = os.environ.get("API_FOOTBALL_KEY")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")  # 예: my_epl_alert_2026 (본인만의 고유한 토픽명)

API_HOST = "v3.football.api-sports.io"
HEADERS = {
    "x-rapidapi-host": API_HOST,
    "x-rapidapi-key": API_KEY
}

SEASON = 2026
TARGET_LEAGUES = {
    39: "EPL",
    2: "UCL",
    3: "UEL",
    848: "UECL"
}

def get_epl_team_ids():
    """2026-27 시즌 EPL 참가 20개 팀의 ID를 가져옵니다."""
    url = f"https://{API_HOST}/teams"
    params = {"league": 39, "season": SEASON}
    try:
        res = requests.get(url, headers=HEADERS, params=params, timeout=10).json()
        return {item["team"]["id"]: item["team"]["name"] for item in res.get("response", [])}
    except Exception as e:
        print(f"EPL 팀 목록 조회 실패: {e}")
        return {}

def schedule_ntfy_notification(first_match_dt, matches):
    """ntfy.sh를 이용해 하루에 한 번, 첫 경기 시작 정확히 1시간 전에 푸시 알림을 예약합니다."""
    if not NTFY_TOPIC or not matches:
        return

    # 첫 경기 시작 1시간 전 시간 계산
    notify_dt = first_match_dt - datetime.timedelta(hours=1)
    kst = pytz.timezone("Asia/Seoul")
    now_kst = datetime.datetime.now(kst)

    # 만약 이미 1시간 전 시점이 지났다면 즉시 발송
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
    if not API_KEY:
        raise ValueError("API_FOOTBALL_KEY 환경변수가 설정되지 않았습니다.")

    epl_teams = get_epl_team_ids()
    if not epl_teams:
        return

    kst = pytz.timezone("Asia/Seoul")
    now_kst = datetime.datetime.now(kst)
    today_kst_str = now_kst.strftime("%Y-%m-%d")
    tomorrow_kst_str = (now_kst + datetime.timedelta(days=1)).strftime("%Y-%m-%d")

    dates_to_query = [
        (now_kst - datetime.timedelta(days=1)).strftime("%Y-%m-%d"),
        today_kst_str,
        tomorrow_kst_str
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

                # 오늘 오후 12시 ~ 내일 오전 11시 59분 사이 경기 필터링
                is_today_afternoon = (kst_dt.strftime("%Y-%m-%d") == today_kst_str and kst_dt.hour >= 12)
                is_tomorrow_morning = (kst_dt.strftime("%Y-%m-%d") == tomorrow_kst_str and kst_dt.hour < 12)

                if is_today_afternoon or is_tomorrow_morning:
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

    # 시간순 정렬
    filtered_matches.sort(key=lambda x: x["timestamp"])

    # 경기가 있는 날에만 첫 경기 1시간 전 푸시 알림 예약 (하루 1회)
    if filtered_matches:
        first_match_dt = filtered_matches[0]["kst_dt"]
        schedule_ntfy_notification(first_match_dt, filtered_matches)

    # JSON 저장을 위해 datetime 객체 제거
    clean_matches = [{k: v for k, v in m.items() if k != "kst_dt"} for m in filtered_matches]

    output_data = {
        "updated_at": now_kst.strftime("%Y-%m-%d %H:%M KST"),
        "count": len(clean_matches),
        "matches": clean_matches
    }

    with open("today_matches.json", "w", encoding="utf-8") as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    print(f"총 {len(clean_matches)}개 경기 저장 완료.")

if __name__ == "__main__":
    fetch_matches()