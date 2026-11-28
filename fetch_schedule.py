import os
import re
import json
import datetime
import requests
import pytz

# GitHub Secrets에서 불러오는 설정값 (특수문자 제거 후 정확한 32자리 토큰 추출)
_raw_key = os.environ.get("FOOTBALL_DATA_KEY") or ""
_clean_key = re.sub(r"[^a-zA-Z0-9]", "", _raw_key)
FOOTBALL_DATA_KEY = _clean_key[-32:] if len(_clean_key) >= 32 else _clean_key

_raw_topic = os.environ.get("NTFY_TOPIC") or ""
NTFY_TOPIC = _raw_topic.strip()

API_BASE = "https://api.football-data.org/v4"
HEADERS = {
    "X-Auth-Token": FOOTBALL_DATA_KEY
}

# 무료 플랜으로 현재 시즌이 제공되는 EPL(PL) 및 챔피언스리그(CL)
TARGET_COMPETITIONS = {
    "PL": "EPL",
    "CL": "UCL"
}

def save_json(data):
    """에러가 나더라도 위젯이 읽을 수 있도록 무조건 JSON 파일을 생성합니다."""
    with open("today_matches.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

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

def fetch_matches():
    kst = pytz.timezone("Asia/Seoul")
    now_kst = datetime.datetime.now(kst)
    updated_str = now_kst.strftime("%Y-%m-%d %H:%M KST")

    if not FOOTBALL_DATA_KEY:
        print("FOOTBALL_DATA_KEY가 설정되지 않았습니다.")
        save_json({"updated_at": updated_str, "count": 0, "matches": [], "error": "FOOTBALL_DATA_KEY 없음"})
        return

    # 1. 현재 시즌 EPL 참가 20개 팀의 ID 목록을 먼저 가져옵니다 (UCL에서 EPL 팀만 걸러내기 위함)
    epl_team_ids = set()
    try:
        res_teams = requests.get(f"{API_BASE}/competitions/PL/teams", headers=HEADERS, timeout=15)
        if res_teams.status_code != 200:
            err_msg = f"PL 팀 조회 오류 ({res_teams.status_code}): {res_teams.text[:100]}"
            print(err_msg)
            save_json({"updated_at": updated_str, "count": 0, "matches": [], "error": err_msg})
            return
        teams_data = res_teams.json().get("teams", [])
        epl_team_ids = {t["id"] for t in teams_data}
    except Exception as e:
        save_json({"updated_at": updated_str, "count": 0, "matches": [], "error": str(e)})
        return

    # 2. EPL과 챔피언스리그의 시즌 전체 일정을 가져옵니다
    all_matches = []
    seen_match_ids = set()

    for comp_code, comp_label in TARGET_COMPETITIONS.items():
        try:
            url = f"{API_BASE}/competitions/{comp_code}/matches"
            res = requests.get(url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                print(f"[{comp_label}] 일정 조회 실패 ({res.status_code}): {res.text[:100]}")
                continue

            for m in res.json().get("matches", []):
                m_id = m["id"]
                if m_id in seen_match_ids:
                    continue

                home_id = m.get("homeTeam", {}).get("id")
                away_id = m.get("awayTeam", {}).get("id")

                # 챔피언스리그(UCL)인 경우 EPL 소속 팀이 출전하는 경기만 필터링
                if comp_code == "CL" and (home_id not in epl_team_ids and away_id not in epl_team_ids):
                    continue

                utc_str = m.get("utcDate")
                if not utc_str:
                    continue

                utc_dt = datetime.datetime.strptime(utc_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=pytz.utc)
                kst_dt = utc_dt.astimezone(kst)

                home_name = m["homeTeam"].get("shortName") or m["homeTeam"].get("name") or "TBD"
                away_name = m["awayTeam"].get("shortName") or m["awayTeam"].get("name") or "TBD"

                seen_match_ids.add(m_id)
                all_matches.append({
                    "timestamp": int(kst_dt.timestamp()),
                    "kst_date": kst_dt.strftime("%Y-%m-%d"),
                    "date": kst_dt.strftime("%m/%d"),
                    "time": kst_dt.strftime("%H:%M"),
                    "comp": comp_label,
                    "home": home_name,
                    "away": away_name
                })
        except Exception as e:
            print(f"[{comp_label}] 일정 수집 중 예외 발생: {e}")

    all_matches.sort(key=lambda x: x["timestamp"])

    # 3. 알림은 한국 시간(KST) 기준 '오늘'과 '내일' 예정 경기만 대상으로 발송
    today_kst_str = now_kst.strftime("%Y-%m-%d")
    tomorrow_kst_str = (now_kst + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    alert_dates = {today_kst_str, tomorrow_kst_str}

    today_tomorrow_matches = [
        m for m in all_matches
        if m["kst_date"] in alert_dates and m["timestamp"] >= int(now_kst.timestamp())
    ]

    if today_tomorrow_matches:
        first_match_dt = datetime.datetime.fromtimestamp(today_tomorrow_matches[0]["timestamp"], tz=kst)
        schedule_ntfy_notification(first_match_dt, today_tomorrow_matches)

    # 4. 위젯용 JSON에 1년 전체 일정 저장
    save_json({
        "updated_at": updated_str,
        "count": len(all_matches),
        "matches": all_matches
    })
    print(f"총 {len(all_matches)}개 경기 일정 저장 완료 (오늘/내일 알림 대상: {len(today_tomorrow_matches)}개).")

if __name__ == "__main__":
    fetch_matches()