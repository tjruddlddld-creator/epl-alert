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

    # 알림 본문에도 날짜(MM/DD)와 시간이 함께 나오도록 구성
    lines = [f"[{m['comp']}] {m['date']} {m['time']} {m['home']} vs {m['away']}" for m in matches]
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

def get_all_season_fixtures(epl_teams, kst):
    """2026-27 시즌 1년 치 대상 리그(EPL 및 유럽대항전) 경기 중 EPL 팀 관련 경기를 모두 수집합니다."""
    all_matches = []
    seen_fixture_ids = set()

    for league_id, comp_name in TARGET_LEAGUES.items():
        url = f"https://{API_HOST}/fixtures"
        params = {"league": league_id, "season": SEASON}
        try:
            res = requests.get(url, headers=HEADERS, params=params, timeout=15).json()
            if res.get("errors"):
                print(f"{comp_name} 시즌 일정 조회 API 에러:", res.get("errors"))
                continue

            for fixture in res.get("response", []):
                fix_id = fixture["fixture"]["id"]
                if fix_id in seen_fixture_ids:
                    continue

                home_id = fixture["teams"]["home"]["id"]
                away_id = fixture["teams"]["away"]["id"]
                if home_id not in epl_teams and away_id not in epl_teams:
                    continue

                utc_dt_str = fixture["fixture"]["date"]
                utc_dt = datetime.datetime.fromisoformat(utc_dt_str.replace("Z", "+00:00"))
                kst_dt = utc_dt.astimezone(kst)

                seen_fixture_ids.add(fix_id)
                all_matches.append({
                    "timestamp": int(kst_dt.timestamp()),
                    "kst_date": kst_dt.strftime("%Y-%m-%d"),
                    "date": kst_dt.strftime("%m/%d"),
                    "time": kst_dt.strftime("%H:%M"),
                    "comp": comp_name,
                    "home": fixture["teams"]["home"]["name"],
                    "away": fixture["teams"]["away"]["name"]
                })
        except Exception as e:
            print(f"{comp_name} 시즌 일정 조회 오류: {e}")

    all_matches.sort(key=lambda x: x["timestamp"])
    return all_matches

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

    # 1년 전체 시즌 일정 수집
    season_matches = get_all_season_fixtures(epl_teams, kst)

    # 알림은 한국 시간(KST) 기준 '오늘'과 '내일' 예정 경기만 대상으로 발송
    today_kst_str = now_kst.strftime("%Y-%m-%d")
    tomorrow_kst_str = (now_kst + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    alert_dates = {today_kst_str, tomorrow_kst_str}

    today_tomorrow_matches = [
        m for m in season_matches
        if m["kst_date"] in alert_dates and m["timestamp"] >= int(now_kst.timestamp())
    ]

    if today_tomorrow_matches:
        first_match_dt = datetime.datetime.fromtimestamp(today_tomorrow_matches[0]["timestamp"], tz=kst)
        schedule_ntfy_notification(first_match_dt, today_tomorrow_matches)

    # 위젯용 JSON에는 1년 전체 일정 저장 (일주일 단위로 넘겨볼 수 있도록)
    save_json({
        "updated_at": updated_str,
        "count": len(season_matches),
        "matches": season_matches
    })
    print(f"1년 전체 {len(season_matches)}개 경기 저장 완료 (오늘/내일 알림 대상: {len(today_tomorrow_matches)}개).")

if __name__ == "__main__":
    fetch_matches()