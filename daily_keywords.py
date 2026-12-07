#!/usr/bin/env python3
"""매일 블로그에 쓸 추천 키워드를 골라 리포트로 만듭니다.

사용법:
    python daily_keywords.py                 # 오늘의 추천 키워드 리포트 생성
    python daily_keywords.py --written 궁합   # 이미 글을 쓴 키워드로 기록 (이후 추천 제외)
    python daily_keywords.py --unwritten 궁합 # 잘못 기록한 키워드 취소
    python daily_keywords.py --skip-if-done  # 오늘 리포트가 이미 있으면 건너뜀 (자동 실행용)
    python daily_keywords.py --refresh       # 오늘 결과를 버리고 새로 뽑기 (같은 날 재실행은 첫 결과 유지)
    python daily_keywords.py --profile life  # life.guidejung.com용: seeds_life.txt + 경쟁 사이트 RSS 씨앗,
                                             # 기록 history_life.db, 결과 reports/life/날짜.json·.html (위 옵션 모두 함께 사용)

흐름: seeds.txt (구글 트렌드는 리포트에 보여 주기만, google_trends.py) → 연관 키워드(검색광고) → 작년 시즌 검색수 추정(데이터랩) → 1차 필터
      → 블로그 문서 수(검색 API) → 점수 → reports/날짜.html, .csv + history.db 기록

작년 시즌: 오늘이 2026-10-20이면 2025-11-20 ~ 2025-12-20 (1년 전 기준 한 달 뒤 한 달).
검색광고 API는 최근 30일 검색수만 주므로, 데이터랩 일별 추이의 비율로 그 시기 검색수를 추정합니다.
    작년 시즌 검색수 ≈ 최근 30일 검색수 × (작년 시즌 추이 합 ÷ 최근 30일 추이 합)
"""
import argparse
import csv
import html
import json
import os
import re
import socket
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

import google_trends
import keywordstool
import naver_api
import policy_news
from keywordstool import ApiError

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
SEEDS_PATH = BASE_DIR / "seeds.txt"
DB_PATH = BASE_DIR / "history.db"
REPORT_DIR = BASE_DIR / "reports"

DEFAULT_CONFIG = {
    "min_volume": 1000,          # 작년 시즌 검색수(추정) 범위
    "max_volume": 50000,
    "min_now_volume": 100,       # 지금 월 검색수가 이보다 적으면 추정이 부정확해 제외
    "scan_limit": 500,           # 작년 시즌 검색수를 추정해 볼 후보 수
    "candidate_limit": 100,      # 블로그 문서 수까지 조회할 후보 수
    "season_months_ahead": 1,    # 1년 전 기준 몇 달 뒤부터 볼지
    "top_n": 10,
    "exclude_recent_days": 3,
    # Never recommended, whatever seed they came from: the blog writes about 정부지원·금융·생활정보, not stocks,
    # funds or coins (live prices go stale in a day). Part match, case-sensitive; config.json's banned_words adds more.
    "topic_banned": ["주가", "주식", "ETF", "지수", "시세", "코인", "비트코인", "종목", "상장", "공모주",
                     "코스피", "코스닥", "나스닥", "시총", "배당주", "테마주", "관련주", "KOTC"],
    # A keyword recommended but not sent came back every 4 days (2026-11-15 ≈ 11-19, 11-16 ≈ 11-20, 11-17 ≈ 11-21):
    # recommended keywords now stay out this many days. (exclude_recent_days above is no longer used.)
    "skip_recommended_days": 14,
    "weights": {"volume": 0.3, "opportunity": 0.5, "growth": 0.2},
    "banned_words": [],
    "open_report": True,
    "must_n": 3,
    # '블로그 N곳에 보내기'를 누르면 자동 포스팅 프로그램(autopost, 8777)에도 메인 키워드를 보냅니다.
    "autopost_enabled": True,
    "autopost_url": "http://127.0.0.1:8777",
    "image_dir": r"D:\guidejung\images",   # 메인 키워드와 같은 이름의 이미지(또는 1장만) 넣어 두는 폴더
    # 보낼 때 썸네일 5장(블로그 1~4번, 워프)을 만듭니다. 틀·글씨체는 thumbnail_dir, 결과는 thumbnail_out.
    "thumbnails_enabled": True,
    "thumbnail_dir": str(BASE_DIR / "thumbnail"),
    "thumbnail_out": str(BASE_DIR / "thumbnails"),
    # 구글 트렌드 '지금 뜨는 검색어' (google_trends.py): 글감 분야 트렌드를 씨앗에 더하고(seed_limit개까지)
    # 리포트에 '구글 트렌드 지금 뜨는 검색어' 칸(show개)을 붙입니다. categories가 비면 google_trends.GOOD_CATEGORIES.
    # The blog writes about 정부지원·금융·생활정보: only these trend fields, and no coin, stock-price or other
    # live-price trends (XRP시세, 수이코인, 코스피시총순위, 한라봉, 광안리놀거리 came in 2026-11-22~24).
    # seed: False — trends are only shown in the report, not used as seeds. As seeds they brought company names
    # (서남, 안랩, 캠시스) whose related keywords were stock prices: 9 of 10 on 2026-11-28 were 주가·ETF·지수.
    "google_trends": {"enabled": True, "seed": False, "geo": "KR", "hours": 48, "seed_limit": 30, "show": 20,
                      "categories": ["법·정부", "비즈니스·금융", "직업·교육", "건강"],
                      "banned": ["코인", "비트코인", "이더리움", "리플", "XRP", "솔라나", "도지", "도미넌스", "파이낸스",
                                 "업비트", "빗썸", "시세", "주가", "코스피", "코스닥", "나스닥", "시총", "종목", "상장"]},
}
TELEGRAM_KEYS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")

# 프로필: 계산은 같고 씨앗·기록·리포트 위치만 다릅니다. 기본은 blog (위 경로 그대로).
# life는 블로그로 보냈거나 쓴 키워드(guidejung·gov에도 올라감)를 빼고 뽑아 내 사이트끼리 겹치지 않게 합니다.
# config.json의 "life": {...} 로 life 설정만 따로 바꿀 수 있습니다.
PROFILES = {
    "life": {"seeds": "seeds_life.txt", "db": "history_life.db", "reports": "reports/life",
             # banned_words: 글 한 편으로 답할 수 없는 실시간 값(시세·환율·날씨 당일)과 개별 투자상품(ETF 이름·티커).
             # 대소문자 구분하는 부분 일치. '선물'은 선물세트도 걸려서 '선물지수'처럼 좁게 씁니다.
             "config": {"top_n": 15, "open_report": False, "banned_words": [
                 "실시간", "시세", "오늘", "내일", "주간날씨", "환율", "주가", "당첨번호", "비트코인",
                 "인버스", "레버리지", "선물지수", "KODEX", "TIGER", "ACE", "RISE", "SOL", "KBSTAR", "HANARO",
                 "ARIRANG", "VOO", "QQQ", "SCHD", "SPY", "SOXL", "JEPI"],
                 # life keeps every writable trend field (google_trends.GOOD_CATEGORIES)
                 "google_trends": {"enabled": True, "seed": True, "geo": "KR", "hours": 48, "seed_limit": 30,
                                   "show": 20, "categories": [], "banned": []},
                 "topic_banned": []},
             "rss": ["https://weezzle.co.kr/rss"]},
}
PROFILE = "blog"
BLOG_DB_PATH = DB_PATH


def use_profile(name):
    global PROFILE, SEEDS_PATH, DB_PATH, REPORT_DIR
    p = PROFILES[name]
    PROFILE = name
    SEEDS_PATH, DB_PATH, REPORT_DIR = BASE_DIR / p["seeds"], BASE_DIR / p["db"], BASE_DIR / p["reports"]


LOG_SINK = None  # the report server's 직접 뽑기 page reads the progress lines through this
# Exists while today's report is being made; touched on every log line. The guidejung home shows "뽑는 중" only
# while it is fresh, and offers [지금 뽑기] otherwise (a home tab left open overnight showed "뽑는 중" with
# nothing running, 2026-11-07).
RUNNING_FILE = BASE_DIR / "logs" / "daily_running"
_making = False


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    if LOG_SINK:
        LOG_SINK(line)
    if _making:
        try:
            os.utime(RUNNING_FILE)
        except OSError:
            pass


def load_config():
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        user = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        config.update({k: v for k, v in user.items() if k not in ("weights", "google_trends")})
        config["weights"].update(user.get("weights", {}))
        config["google_trends"].update(user.get("google_trends", {}))
    else:
        user = {}
    if PROFILE in PROFILES:
        config.update(PROFILES[PROFILE]["config"])
        config.update(user.get(PROFILE, {}))
    return config


def parse_seeds(text, month):
    """한 줄에 하나. '#@11' 같은 줄 아래 씨앗은 그 달과 전달에만 씁니다(이번 달·다음 달 시즌). 그 앞은 매일."""
    seeds, section, keep = [], None, {month, month % 12 + 1}
    for line in text.splitlines():
        m = re.match(r"\s*#@(\d{1,2})\s*$", line)
        if m:
            section = int(m.group(1))
            continue
        word = "".join(line.split("#", 1)[0].split())
        if word and word not in seeds and (section is None or section in keep):
            seeds.append(word)
    return seeds


def rss_title_seed(title):
    """'결혼자금 증여세, 1억5천만원 공제…' → '결혼자금증여세' (쉼표 앞부분, 한글·영문·숫자만). 너무 짧거나 길면 None."""
    word = re.sub(r"[^0-9A-Za-z가-힣]", "", title.split(",")[0])
    return word if 2 <= len(word) <= 20 else None


def rss_seeds(urls):
    """경쟁 사이트 RSS 글 제목을 씨앗으로. 글 내용은 쓰지 않고, 쓸지 말지는 검색량·경쟁으로 정합니다. 실패하면 건너뜀."""
    seeds = []
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                root = ET.fromstring(r.read())
        except Exception as e:  # network, HTTP or XML error: the fixed seeds still run
            log(f"  [건너뜀] RSS {url}: {e}")
            continue
        for item in root.iter("item"):
            word = rss_title_seed(item.findtext("title") or "")
            if word and word not in seeds:
                seeds.append(word)
    return seeds


TRENDS = None  # 이번 실행에서 받은 글감 분야 구글 트렌드 (리포트 칸용). 안 받았거나 실패하면 None


def google_trend_rows(config):
    """글감 분야 구글 트렌드 (한 번만 받음). 꺼져 있거나 실패하면 빈 목록 — 고정 씨앗만으로 계속합니다."""
    global TRENDS
    gt = config["google_trends"]
    if TRENDS is None and gt.get("enabled"):
        try:
            rows, source = google_trends.fetch_trends(gt.get("geo", "KR"), gt.get("hours", 48))
            TRENDS = google_trends.good(rows, gt.get("categories"), config["banned_words"] + gt.get("banned", []))
            log(f"  구글 트렌드 {len(rows)}개 중 글감 분야 {len(TRENDS)}개 ({source})")
        except Exception as e:  # network or page change
            log(f"  [건너뜀] 구글 트렌드: {e}")
            TRENDS = []
    return TRENDS or []


def load_seeds(today=None):
    if not SEEDS_PATH.exists():
        sys.exit(f"[오류] 씨앗 키워드 파일이 없습니다: {SEEDS_PATH}")
    seeds = parse_seeds(SEEDS_PATH.read_text(encoding="utf-8-sig"), (today or date.today()).month)
    if PROFILE in PROFILES:
        extra = [s for s in rss_seeds(PROFILES[PROFILE]["rss"]) if s not in seeds]
        log(f"  RSS 씨앗 {len(extra)}개 추가")
        seeds += extra
    config = load_config()
    trend = google_trend_rows(config)
    if trend and config["google_trends"].get("seed", True):
        extra = [s for s in google_trends.trend_seeds(trend, config["google_trends"].get("seed_limit", 30))
                 if s not in seeds]
        log(f"  구글 트렌드 씨앗 {len(extra)}개 추가")
        seeds += extra
    if not seeds:
        sys.exit(f"[오류] {SEEDS_PATH.name}에 씨앗 키워드를 한 줄에 하나씩 넣어 주세요.")
    return seeds


def blog_done():
    """life: 블로그로 보냈거나 쓴 키워드 (history.db). 읽지 못하면 빈 집합."""
    try:
        db = sqlite3.connect(BLOG_DB_PATH)
        try:
            return {normalize(r[0]).upper() for r in db.execute("SELECT keyword FROM sent UNION SELECT keyword FROM written")}
        finally:
            db.close()
    except sqlite3.Error:
        return set()


def with_retry(func, *args, tries=4, wait=2.0):  # 데이터랩이 자주 일시 오류(500)를 내서 4번까지, 2·4·6초 쉬며 (2026-11-16)
    for attempt in range(1, tries + 1):
        try:
            return func(*args)
        except ApiError as e:
            if attempt == tries:
                raise
            # 네이버 쪽 일시 오류(예: 데이터랩 errorCode 500)는 다시 요청하면 대부분 됩니다. 끝내 실패하면 그 묶음만 건너뜁니다.
            log(f"  네이버 API 일시 오류 → 다시 요청합니다 ({attempt}/{tries - 1}): {e}")
            time.sleep(wait * attempt)


def chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---------- 이력 DB ----------

def open_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("""CREATE TABLE IF NOT EXISTS recommendations (
        day TEXT, keyword TEXT, score REAL, volume INTEGER,
        blog_total INTEGER, growth REAL, PRIMARY KEY (day, keyword))""")
    db.execute("CREATE TABLE IF NOT EXISTS written (keyword TEXT PRIMARY KEY, day TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS sent (keyword TEXT PRIMARY KEY, day TEXT)")
    return db


def excluded_keywords(db, today, recent_days):
    """Keywords not to recommend again (compared without spaces, case-insensitive): those recommended in the
    last few days, written ('작성 완료'), and **sent to the blogs** — a keyword sent but not yet marked written
    came back the next day (2026-10-30)."""
    since = (today - timedelta(days=recent_days)).isoformat()
    rows = db.execute(
        "SELECT keyword FROM recommendations WHERE day >= ? AND day < ? "
        "UNION SELECT keyword FROM written UNION SELECT keyword FROM sent",
        (since, today.isoformat()),
    )
    return {normalize(r[0]).upper() for r in rows}


# ---------- 수집 ----------

def wait_for_internet(minutes=10):
    """At logon or right after sleep the PC can start this before its internet is up: every request then failed
    with 'getaddrinfo failed' and the day's report was made from nothing (2026-11-17, 05:28). Wait for it first."""
    host = urllib.parse.urlsplit(keywordstool.BASE_URL).hostname
    for i in range(minutes * 4):
        try:
            socket.getaddrinfo(host, 443)
            if i:
                log("  인터넷이 연결되어 시작합니다.")
            return True
        except OSError:
            if i == 0:
                log(f"  인터넷 연결을 기다리는 중 (최대 {minutes}분)…")
            time.sleep(15)
    return False


def collect_candidates(seeds, keys):
    """씨앗 5개씩 keywordstool에 넣어 {키워드: (월간 검색수, 광고 경쟁도)}를 모읍니다.
    씨앗 묶음의 절반 넘게 실패하면 (인터넷 끊김 등) 반쪽 결과로 리포트를 만들지 않도록 중단합니다."""
    found = {}
    groups = chunks(seeds, keywordstool.MAX_HINTS)
    failed = 0
    for group in groups:
        try:
            data = with_retry(keywordstool.fetch_keywords, group, keys)
        except ApiError as e:
            log(f"  [건너뜀] 씨앗 {', '.join(group)}: {e}")
            failed += 1
            if failed * 2 > len(groups):
                sys.exit(f"[오류] 씨앗 묶음 {len(groups)}개 중 {failed}개가 실패해 오늘 키워드를 만들지 않았습니다 "
                         f"(마지막 오류: {e}). 인터넷 연결을 확인한 뒤 홈의 [지금 뽑기]를 눌러 주세요.")
            continue
        for item in data.get("keywordList", []):
            kw = "".join(str(item.get("relKeyword", "")).split())
            if not kw:
                continue
            volume = keywordstool.to_count(item.get("monthlyPcQcCnt", 0)) + \
                keywordstool.to_count(item.get("monthlyMobileQcCnt", 0))
            if kw not in found or volume > found[kw][0]:
                found[kw] = (volume, item.get("compIdx", ""))
        time.sleep(0.3)
    return found


def fetch_each(func, label, keywords, keys):
    """키워드마다 func(키워드, keys)를 불러 {키워드: 결과}로 모읍니다. 실패한 키워드는 빠집니다."""
    result = {}
    for kw in keywords:
        try:
            result[kw] = with_retry(func, kw, keys)
        except ApiError as e:
            log(f"  [건너뜀] {label} {kw}: {e}")
        time.sleep(0.1)
    return result


# ---------- 세부 키워드 ----------

# 키워드 끝에 붙는 말: 이걸 떼어 낸 앞부분(예: 에너지바우처)을 세부 키워드의 기준으로 씁니다.
DETAIL_SUFFIXES = ("신청방법", "신청기간", "신청자격", "신청대상", "자격조건", "잔액조회", "지급일", "사용처",
                   "계산기", "사이트", "신청", "대상", "조건", "자격", "조회", "방법", "기간", "금액",
                   "추천", "후기", "가격", "비교", "순위")


def detail_base(keyword, seeds):
    """세부 키워드를 찾을 기준 단어: 키워드가 시작하는 가장 긴 씨앗, 없으면 끝말을 뗀 앞부분."""
    inside = [sd for sd in seeds if len(sd) >= 2 and keyword.startswith(sd)]
    if inside:
        return max(inside, key=len)
    for suf in DETAIL_SUFFIXES:
        if keyword.endswith(suf) and len(keyword) - len(suf) >= 2:
            return keyword[:-len(suf)]
    return keyword


# 연관 키워드에서 세부 키워드를 못 찾으면, 기준 단어 뒤에 이 말을 붙여 검색수를 직접 물어봅니다.
# 정부지원용 끝말과 상품·금융용 끝말을 함께 묻고, 실제로 검색되는 것만 남깁니다
# ('쿡셀후라이팬 신청방법'처럼 아무도 찾지 않는 조합이 세부 키워드로 나오던 문제, 2026-11-27).
DETAIL_TRY = ("신청방법", "지급일", "금액", "대상", "조건", "자격", "신청", "조회", "한도",
              "계산기", "기간", "사용처", "잔액조회", "서류", "소득기준",
              "후기", "가격", "추천", "비교", "단점", "사이즈", "최저가", "세트", "순위", "금리")

# 세부 키워드로 쓸 최소 한 달 검색수. 네이버가 PC·모바일 모두 '<10'으로 주면 5+5=10이 되는데,
# 이것은 사실상 검색이 없는 말이라 고르지 않습니다.
MIN_DETAIL_VOLUME = 30


def _lookup_volumes(hints, keys, volumes):
    """검색광고 API에 hints를 5개씩 넣어, 응답에 나온 키워드의 검색수를 volumes에 더합니다."""
    for group in chunks(hints, keywordstool.MAX_HINTS):
        try:
            data = with_retry(keywordstool.fetch_keywords, group, keys)
        except ApiError as e:
            log(f"  [건너뜀] 세부 키워드 {', '.join(group)}: {e}")
            continue
        for i in data.get("keywordList", []):
            kw = normalize(i.get("relKeyword", "")).upper()
            volumes[kw] = max(volumes.get(kw, 0), keywordstool.to_count(i.get("monthlyPcQcCnt", 0))
                              + keywordstool.to_count(i.get("monthlyMobileQcCnt", 0)))
        time.sleep(0.3)


def _pick_details(keyword, base, volumes, n):
    kw_u, base_u = keyword.upper(), base.upper()
    picks = sorted((kw for kw, vol in volumes.items()
                    if vol >= MIN_DETAIL_VOLUME and base_u in kw and kw not in (kw_u, base_u)),
                   key=lambda kw: volumes[kw], reverse=True)[:n]
    return [(f"{base} {kw[len(base_u):]}" if kw.startswith(base_u) else kw, volumes[kw]) for kw in picks]


def add_details(top, found, seeds, keys, n=3):
    """추천 키워드마다 실제로 검색되는 세부 키워드 n개를 [(보여줄 이름, 현재 월 검색수), ...]로 붙입니다.

    1) 연관 키워드 목록에서 기준 단어(예: 에너지바우처)가 들어간 것을 검색수 순으로 고르고,
    2) 모자라면 '기준 단어 + 신청방법/금액/후기/가격…' 조합을 만들어 검색수를 직접 확인합니다.
    검색수가 MIN_DETAIL_VOLUME 미만인 것은 빼므로, 3개가 안 되면 있는 만큼만 붙습니다(억지로 채우지 않음).
    """
    volumes = {kw.upper(): vol for kw, (vol, _) in found.items()}
    _lookup_volumes([r["keyword"] for r in top], keys, volumes)
    for r in top:
        base = detail_base(r["keyword"], seeds)
        r["details"] = _pick_details(r["keyword"], base, volumes, n)
        if len(r["details"]) < n:
            _lookup_volumes([base + suf for suf in DETAIL_TRY if base + suf != r["keyword"]], keys, volumes)
            r["details"] = _pick_details(r["keyword"], base, volumes, n)


def details_for(keyword):
    """리포트 아래 '직접 입력' 칸: 입력한 키워드 하나의 세부 키워드 (리포트와 같은 방법·기준). 검색광고 무료 API만 씀."""
    keyword = normalize(keyword)
    row = {"keyword": keyword}
    seeds = parse_seeds(SEEDS_PATH.read_text(encoding="utf-8-sig"), date.today().month) if SEEDS_PATH.exists() else []
    add_details([row], {}, seeds, keywordstool.load_keys(required=keywordstool.REQUIRED_KEYS))
    return keyword, row["details"]


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, last))


def season_window(today, months_ahead):
    """작년 시즌 기간: 오늘의 1년 전에서 months_ahead 달 뒤부터 한 달."""
    start = add_months(today, months_ahead - 12)
    return start, add_months(start, 1)


def estimate_season(now_volumes, keys, today, start, end, per_month=False):
    """{키워드: (작년 시즌 검색수 추정, 작년 시즌 ÷ 최근 30일 비율)}을 돌려줍니다.
    per_month: 직접 뽑기처럼 기간 길이가 제각각이면 하루 평균으로 비교해 '한 달 검색수'로 맞춥니다."""
    yesterday = today - timedelta(days=1)
    recent = {(yesterday - timedelta(days=i)).isoformat() for i in range(30)}
    season = {(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)}
    result = {}
    for group in chunks(list(now_volumes), naver_api.DATALAB_MAX_GROUPS):
        try:
            series = with_retry(naver_api.datalab_daily, group, start.isoformat(), yesterday.isoformat(), keys)
        except ApiError as e:
            # The whole group failed even after retries: ask one keyword at a time, so one keyword the API cannot
            # take does not drop the other four (each ratio compares a keyword only with itself, so this is the same).
            log(f"  추이 묶음 실패 → 하나씩 다시: {', '.join(group)} ({e})")
            series = {}
            for kw in group:
                try:
                    series.update(with_retry(naver_api.datalab_daily, [kw], start.isoformat(), yesterday.isoformat(), keys))
                except ApiError as e2:
                    log(f"  [건너뜀] 추이 {kw}: {e2}")
                time.sleep(1.0)
        for kw in group:
            daily = series.get(kw, {})
            now_sum = sum(v for d, v in daily.items() if d in recent)
            past_sum = sum(v for d, v in daily.items() if d in season)
            if now_sum > 0:
                ratio = (past_sum / len(season)) / (now_sum / len(recent)) if per_month else past_sum / now_sum
                result[kw] = (round(now_volumes[kw] * ratio), ratio)
        # One request a second: at about three a second the trend API often answered 500 (2026-11-16).
        time.sleep(1.0)
    return result


# ---------- 점수 ----------

def percentile(values):
    """값 목록을 0~100 백분위로 바꿉니다 (클수록 100)."""
    order = sorted(values)
    n = len(order)
    if n == 1:
        return [100.0]
    return [order.index(v) / (n - 1) * 100 for v in values]


def score_rows(rows, weights):
    for key, field in (("volume", "volume"), ("opportunity", "opportunity"), ("growth", "growth")):
        for r, p in zip(rows, percentile([r[field] for r in rows])):
            r[f"p_{key}"] = p
    for r in rows:
        r["score"] = round(
            weights["volume"] * r["p_volume"]
            + weights["opportunity"] * r["p_opportunity"]
            + weights["growth"] * r["p_growth"], 1)
    rows.sort(key=lambda r: r["score"], reverse=True)
    for r in rows:
        r["reason"] = make_reason(r)
    return rows


# 키워드에 이 말이 들어 있으면 어떤 글을 쓰면 좋을지 알려 줍니다 (앞에 있는 것이 우선).
WRITING_HINTS = (
    (("신청방법", "신청기간", "신청"), "신청 절차·준비물 정리글"),
    (("자격", "조건", "대상"), "자격·조건 체크리스트 글"),
    (("기준", "계산"), "기준·계산법 예시 글"),
    (("금액", "얼마", "지급액"), "금액표 정리글"),
    (("기간", "일정", "날짜", "지급일"), "일정 정리글"),
    (("조회", "확인", "사이트", "시스템"), "조회 방법 따라하기 글"),
)


def _man(n):
    return f"{n / 10000:.1f}만" if n >= 10000 else f"{n:,}"


def make_reason(r):
    """점수 데이터로 추천 이유를 한 줄로 만듭니다 (강점 최대 2개 + 주의점·글 방향)."""
    strengths = []
    growth = (r["growth"] - 1) * 100
    if growth >= 30:
        strengths.append(f"작년 이 시기엔 지금보다 검색 {r['growth']:.1f}배 → 곧 늘어날 시즌 키워드")
    if r["p_opportunity"] >= 99.5:
        strengths.append("검색 대비 경쟁 글이 후보 중 가장 적음")
    elif r["p_opportunity"] >= 80:
        strengths.append(f"검색 대비 경쟁 글이 적은 편(후보 중 상위 {100 - r['p_opportunity']:.0f}%)")
    if r["p_volume"] >= 80:
        strengths.append(f"작년 이 시기 월 {_man(r['volume'])}회로 찾는 사람이 많음")
    if 10 <= growth < 30 and len(strengths) < 2:
        strengths.append(f"작년 이 시기 검색이 지금보다 많았음({growth:+.0f}%)")
    if r["comp"] == "낮음" and len(strengths) < 2:
        strengths.append("광고 경쟁 낮음")
    if not strengths:
        strengths.append("검색수·경쟁·시즌성이 고르게 무난함")
    parts = strengths[:2]

    if r["blog_total"] >= 300000:
        parts.append("경쟁 글이 많아 세부 주제로 좁히길 권장")
    elif growth <= -10:
        parts.append(f"다만 작년 이 시기엔 지금보다 검색이 적었음({growth:+.0f}%)")
    for words, hint in WRITING_HINTS:
        if any(w in r["keyword"] for w in words):
            parts.append(f"추천 글: {hint}")
            break
    return " · ".join(parts)


def _common_len(a, b):
    """두 키워드가 겹치는 가장 긴 글자 수 (예: 내일배움카드신청 / 국민내일배움카드 → 6)."""
    best = 0
    for i in range(len(a)):
        for j in range(len(b)):
            k = 0
            while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                k += 1
            best = max(best, k)
    return best


def _similar(a, b):
    return _common_len(a, b) >= 4


def _same_topic(a, b):
    """Nearly the same post: one inside the other (재직증명서 / 재직증명서양식) or 5+ letters in common
    (연금저축계좌 / 소득공제용연금저축 is 4, so both may still come)."""
    a, b = normalize(a).upper(), normalize(b).upper()
    return a in b or b in a or _common_len(a, b) >= 5


def distinct_top(rows, n):
    """The best n rows, leaving out a keyword that is the same topic as a better one already taken
    (근로소득원천징수 and 근로소득원천징수영수증 took two of the ten places, 2026-11-15)."""
    top = []
    for r in rows:
        if not any(_same_topic(r["keyword"], t["keyword"]) for t in top):
            top.append(r)
        if len(top) == n:
            break
    return top


# 꼭 쓸 3개를 고르는 기준: (이름, 고르는 값, 선정 이유)
MUST_RULES = (
    ("경쟁 최저", lambda r: r["opportunity"], "검색 대비 경쟁 글이 가장 적어 상위 노출에 유리"),
    ("시즌 급증", lambda r: r["growth"], "작년 이 시기에 검색이 가장 크게 늘었던 키워드라 미리 써 두기 좋음"),
    ("종합 1위", lambda r: r["score"], "검색수·경쟁·추세를 합친 점수가 가장 높음"),
)


def pick_must(rows, n=3):
    """추천 목록에서 성격이 다른 '꼭 쓸 키워드' n개를 고릅니다.

    작년 이 시기 검색이 지금보다 적었던 키워드(시즌 변화 0% 미만)는 고르지 않고,
    경쟁 글이 30만 개 넘는 키워드는 되도록 빼며, 서로 비슷한 키워드는 함께 고르지 않습니다.
    """
    for r in rows:
        r["must"] = None
    picked = []
    for label, key, why in MUST_RULES[:n]:
        pool = [r for r in rows if r not in picked and r["growth"] >= 1.0
                and not any(_similar(r["keyword"], p["keyword"]) for p in picked)]
        easy = [r for r in pool if r["blog_total"] < 300000]
        pool = easy or pool
        if not pool:
            break
        best = max(pool, key=key)
        best["must"] = f"{label}: {why}"
        picked.append(best)
    return picked


# ---------- 결과물 ----------

def blog_search_url(keyword):
    return "https://search.naver.com/search.naver?" + urllib.parse.urlencode({"where": "blog", "query": keyword})


def write_csv(rows, path):
    # utf-8-sig: 엑셀에서 열었을 때 한글이 깨지지 않도록
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["순위", "키워드", "작년 시즌 검색수(추정)", "현재 월 검색수", "블로그 문서 수", "카페 글 수",
                    "기회 지수", "시즌 변화(%)", "점수", "광고 경쟁도", "추천 이유", "블로그 검색", "꼭 쓸 키워드",
                    "세부 키워드"])
        for i, r in enumerate(rows, 1):
            w.writerow([i, r["keyword"], r["volume"], r.get("now_volume", ""), r["blog_total"], r.get("cafe_total", ""),
                        round(r["opportunity"], 2), round((r["growth"] - 1) * 100), r["score"], r["comp"],
                        r["reason"], blog_search_url(r["keyword"]), r.get("must") or "",
                        " / ".join(name for name, _ in r.get("details", []))])


def _details_html(r):
    ds = r.get("details", [])
    if not ds:
        return ""
    chips = "".join(f"<span class='chip'>{html.escape(name)} <em>{_man(vol)}</em></span>" for name, vol in ds)
    return f"<div class='details'><span class='lbl'>세부 키워드</span>{chips}</div>"


def post_keywords(r):
    """Blog Automator로 보낼 키워드: 1번 블로그는 메인 키워드, 2~4번은 세부 키워드. 세부 키워드가 모자라면
    남은 블로그도 메인 키워드로 씁니다 (블로그마다 글 형식이 달라 내용은 겹치지 않음; 2026-11-28, 세부 키워드가
    1개뿐이라 3·4번 블로그에 글이 안 간 뒤 사용자가 고름)."""
    return pad_keywords([r["keyword"]] + [name for name, _ in r.get("details", [])][:3])


def pad_keywords(keywords, blogs=4):
    return list(keywords) + [keywords[0]] * (blogs - len(keywords)) if keywords else []


def _post_button(r):
    kws = post_keywords(r)
    data = html.escape(json.dumps(kws, ensure_ascii=False), quote=True)
    return (f"<button class='p' type='button' data-kw='{html.escape(r['keyword'], quote=True)}' "
            f"data-post='{data}'>블로그 {len(kws)}곳에 보내기</button>")


def _write_button(keyword):
    return f"<button class='w' type='button' data-kw='{html.escape(keyword, quote=True)}'>오늘 썼어요</button>"


# 리포트의 '오늘 썼어요' 버튼: report_server.py 를 통해 history.db 에 기록합니다.
REPORT_SCRIPT = """<script>
const live = location.protocol.startsWith('http');
const buttons = () => document.querySelectorAll('button.w');
function render(list) {
  const done = new Set(list);
  buttons().forEach(b => {
    const on = done.has(b.dataset.kw);
    b.classList.toggle('on', on);
    b.textContent = on ? '\u2714 작성 완료' : '오늘 썼어요';
    b.closest('tr, .card').classList.toggle('done', on);
  });
}
async function save(kw, done) {
  const r = await fetch('/api/written', {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Report-App': '1'},
    body: JSON.stringify({keyword: kw, done})});
  if (!r.ok) throw new Error(r.status);
  render((await r.json()).keywords);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('button.w');
  if (!b || !live) return;
  const on = b.classList.contains('on');
  if (on && !confirm('"' + b.dataset.kw + '" 작성 기록을 취소할까요?')) return;
  try { await save(b.dataset.kw, !on); }
  catch (err) { alert('기록하지 못했습니다. open_report.bat으로 리포트를 다시 열어 주세요.'); }
});
// '블로그 N곳에 보내기': Blog Automator(127.0.0.1:37321)에 블로그별 키워드로 글 작성·임시저장을 요청합니다.
const ACCOUNTS = ['1번 lbkneon', '2번 guideruri', '3번 rbans56', '4번 cgm3854'];
const postButtons = () => document.querySelectorAll('button.p');
function renderSent(list) {
  const sent = new Set(list);
  postButtons().forEach(b => {
    const on = sent.has(b.dataset.kw);
    b.classList.toggle('sent', on);
    if (on) b.textContent = '\u2714 보냄 (다시 보내기)';
  });
}
document.addEventListener('click', async e => {
  const b = e.target.closest('button.p');
  if (!b || !live) return;
  const kws = JSON.parse(b.dataset.post);
  let phrase = '', button = '';
  const call = async (url) => {
    const r = await fetch(url, {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Report-App': '1'},
      body: JSON.stringify({keywords: kws, phrase, button})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.status);
    return d;
  };
  let site;
  const label = b.textContent;
  b.disabled = true; b.textContent = '썸네일 문구 만드는 중\u2026';
  try { site = await call('/api/post-plan'); }
  catch (err) { return alert('보내지 못했습니다: ' + err.message); }
  finally { b.disabled = false; b.textContent = label; }
  if (site.thumb) {
    phrase = prompt('썸네일 가운데 문구를 확인하세요. 고쳐도 됩니다 (5~6자 권장).', site.thumb.phrase);
    if (phrase === null) return;
    button = site.thumb.button;
  }
  const plan = '[네이버 블로그 \u2192 임시저장]\\n' + kws.map((k, i) => ACCOUNTS[i] + ' \u2190 ' + k).join('\\n')
    + (site.thumb ? '\\n\\n[썸네일 5장]\\n' + kws[0] + ' / ' + phrase + ' / 바로 ' + button : '')
    + (site.autopost ? '\\n\\n[사이트 자동 포스팅 \u2192 발행]\\nguidejung\u00b7gov \u2190 ' + kws[0] + '\\n이미지: '
       + (site.image || (site.thumb ? '워프 썸네일' : '없음 (이미지 없이 발행)')) : '')
    + (site.thumb_note ? '\\n\\n(썸네일은 만들지 않습니다: ' + site.thumb_note + ')' : '');
  const again = b.classList.contains('sent') ? '이미 보낸 키워드입니다. 다시 보낼까요?\\n\\n' : '';
  if (!confirm(again + plan)) return;
  b.disabled = true; b.textContent = '보내는 중\u2026 (썸네일 만들고 작업 등록, 1분 안쪽)';
  try {
    const d = await call('/api/post');
    renderSent(d.sent);
    alert('네이버 블로그 ' + d.jobs + '곳에 보냈습니다.'
      + (d.thumbs ? '\\n썸네일 ' + d.thumbs + '장을 만들어 함께 보냈습니다 (thumbnails 폴더).' : '')
      + (d.autopost ? '\\n사이트(guidejung·gov) 글쓰기도 시작했습니다. '
        + (d.archived ? '쓴 이미지는 사용완료 폴더로 옮겼습니다.' : d.image ? '대표 이미지: ' + d.image : '(이미지 없이 발행)') : '')
      + (d.warning ? '\\n\\n' + d.warning : '')
      + '\\n\\n확인을 누르면 진행 상황으로 넘어갑니다.');
    // Inside the guidejung home this switches its tab; opened on its own, it goes to the home page.
    window.top.location.href = '/home#status';
  } catch (err) {
    alert('보내지 못했습니다: ' + (err.message === 'Failed to fetch'
      ? '리포트 서버와 연결이 끊겼습니다. open_report.bat으로 리포트를 다시 연 뒤 눌러 주세요. 계속되면 logs 폴더의 report_server.log를 보여 주세요.'
      : err.message));
  }
  finally { b.disabled = false; b.textContent = label; }
});
if (live) {
  fetch('/api/sent').then(r => r.json()).then(d => renderSent(d.keywords)).catch(() => {});
  fetch('/api/written').then(r => r.json()).then(d => render(d.keywords)).catch(() => {});
} else {
  buttons().forEach(b => b.disabled = true);
  postButtons().forEach(b => b.disabled = true);
  document.getElementById('notice').hidden = false;
}
</script>
"""


COPY_SCRIPT = """<script>
document.addEventListener('click', async e => {
  const kw = e.target.dataset && e.target.dataset.copy;
  if (!kw) return;
  try { await navigator.clipboard.writeText(kw); }
  catch { const t = document.createElement('textarea'); t.value = kw; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); }
  e.target.textContent = '복사됨 ✓'; setTimeout(() => { e.target.textContent = '키워드 복사'; }, 1500);
});
</script>"""


def _trends_html(trends):
    """'구글 트렌드 지금 뜨는 검색어' 칸. 점수 계산과 따로, 지금 뜨는 글감을 보여 주기만 합니다."""
    if not trends:
        return ""
    return ("<h2 style='font-size:18px;margin-top:32px'>구글 트렌드 지금 뜨는 검색어 "
            f"<span style='font-weight:400;color: #666;font-size:14px'>(글감 분야 {len(trends)}개 · ▲ 지금도 오르는 중 · "
            "작년 시즌 점수와 별개로, 뜨는 동안 빨리 쓸 글감)</span></h2>\n" + google_trends.rows_html(trends))


POLICY_CACHE = "policy_judged.json"  # Claude's verdict per press release (id → ok, keyword, who), in REPORT_DIR


def new_policies(today):
    """'새 정책 · 먼저 쓰기' 칸: 정책브리핑 최근 7일 보도자료 중 Claude가 '직접 받을 수 있는 지원'으로 본 것 (policy_news.py).
    7일 동안 계속 보이고, 그 정책 이름(비슷한 이름 포함)으로 블로그에 보냈거나 '오늘 썼어요'를 누르면 빠집니다.
    실패하면 빈 목록."""
    cache_path = REPORT_DIR / POLICY_CACHE
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    db = open_db()
    try:
        done = sent_keywords(db) + written_keywords(db)
    finally:
        db.close()
    try:
        rows = policy_news.select(policy_news.fetch(today=today), cache,
                                  done=lambda kw: bool(kw) and any(_same_topic(kw, d) for d in done))
    except Exception as e:  # the keyword report still comes out
        log(f"  [건너뜀] 새 정책: {type(e).__name__}")
        return []
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


def _policies_html(policies):
    """검색수가 쌓이기 전에 먼저 쓸 새 정책. 보도자료 제목과 키워드 후보 버튼: 누른 후보가 맨 아래 '내 키워드로 보내기' 칸에 들어감."""
    if not policies:
        return ""
    items = "\n".join(
        f"<li><a href='{html.escape(p['url'], quote=True)}' target='_blank'>{html.escape(p['title'])}</a>"
        f"<div class='pm'>{html.escape(p['day'])} · {html.escape(p['org'])}"
        f"{' · ' + html.escape(p['who']) if p.get('who') else ''}</div>"
        f"<div class='pl'>{html.escape(p['lead'][:140])}</div>"
        "<div class='pk'><span>키워드 고르기</span>"
        + "".join(f"<button class='own' type='button' data-own='{html.escape(k, quote=True)}'>{html.escape(k)}</button>"
                  for k in p.get("keywords") or ([p["keyword"]] if p.get("keyword") else []))
        + "<button class='own' type='button' data-own=''>직접 입력</button></div></li>"
        for p in policies)
    how = ("Claude가 직접 신청·받을 수 있는 지원으로 본 것" if policies[0].get("judged", True)
           else "Claude 판단 실패로 제목 단어로만 고른 것")
    return ("<div class='policies'><h2>새 정책 · 먼저 쓰기 <span>(정책브리핑 최근 7일 보도자료 중 " + how + " "
            f"{len(policies)}개 · 블로그로 보내면 빠짐 · 아직 검색수가 없어 위 점수와 별개 · 검색이 오르기 전에 먼저 써 두는 글감)</span></h2>"
            f"<ul>{items}</ul></div>\n"
            "<script>document.addEventListener('click', e => { const b = e.target.closest('[data-own]'); if (!b) return;"
            " const box = document.getElementById('ownKw'); if (!box) return alert('open_report.bat으로 연 리포트에서 쓸 수 있습니다.');"
            " box.value = b.dataset.own; box.scrollIntoView({behavior: 'smooth', block: 'center'}); box.focus();"
            " if (!box.value) box.placeholder = '정책 이름을 넣어 주세요 (예: 청년미래적금)'; });</script>\n")


def write_html(rows, path, today, stats, buttons=True):
    """buttons=False (직접 뽑기): 블로그 4곳 보내기·오늘 썼어요 없이 '키워드 복사'만 — 다른 블로그용이라 매일 흐름과 섞지 않음."""
    acts = (lambda r: _post_button(r) + _write_button(r["keyword"])) if buttons else \
        (lambda r: f"<button class='w' data-copy='{html.escape(r['keyword'], quote=True)}'>키워드 복사</button>")
    period = stats.get("period")
    period_text = f"({period[0]} ~ {period[1]})" if period else ""
    musts = [r for r in rows if r.get("must")]
    cards = "\n".join(
        f"<div class='card'><div class='n'>{i}</div><div><div class='mk'>{html.escape(r['keyword'])}</div>"
        f"<div class='ml'>{html.escape(r['must'])}</div>"
        f"<div class='mm'>작년 시즌 월 {r['volume']:,}회 검색(추정) · 경쟁 글 {r['blog_total']:,}개 · "
        f"지금 대비 {(r['growth'] - 1) * 100:+.0f}% · "
        f"<a href='{html.escape(blog_search_url(r['keyword']))}' target='_blank'>상위 글 보기</a></div>"
        f"{_details_html(r)}</div>"
        f"<div class='btns'>{acts(r)}</div></div>"
        for i, r in enumerate(musts, 1)
    )
    body = "\n".join(
        f"<tr class='{'must' if r.get('must') else ''}'><td>{i}</td>"
        f"<td class='kw'>{'★ ' if r.get('must') else ''}{html.escape(r['keyword'])}{_details_html(r)}</td>"
        f"<td>{r['volume']:,}</td><td>{r.get('now_volume', 0):,}</td>"
        f"<td>{r['blog_total']:,}</td><td>{r.get('cafe_total', 0):,}</td><td>{r['opportunity']:.2f}</td>"
        f"<td class='{'up' if r['growth'] >= 1 else 'down'}'>{(r['growth'] - 1) * 100:+.0f}%</td>"
        f"<td><b>{r['score']}</b></td><td>{html.escape(str(r['comp']))}</td>"
        f"<td class='why'>{html.escape(r['reason'])}</td>"
        f"<td><a href='{html.escape(blog_search_url(r['keyword']))}' target='_blank'>열기</a></td>"
        f"<td><div class='btns'>{acts(r)}</div></td></tr>"
        for i, r in enumerate(rows, 1)
    )
    path.write_text(f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>오늘의 블로그 키워드 {today}</title>
<style>
body {{ font-family: "Malgun Gothic", sans-serif; margin: 24px; color: #222; }}
h1 {{ font-size: 22px; margin-bottom: 4px; }}
p.meta {{ color: #666; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; max-width: 1400px; }}
th, td {{ border-bottom: 1px solid #ddd; padding: 8px 10px; text-align: right; white-space: nowrap; }}
th {{ background: #f4f6f8; }}
td.kw, th.kw {{ text-align: left; font-weight: 600; }}
td.why, th.why {{ text-align: left; white-space: normal; min-width: 280px; color: #444; font-size: 14px; }}
.up {{ color: #c0392b; }} .down {{ color: #2c6fbb; }}
tr.must td {{ background: #fff8e1; }}
.picks {{ max-width: 1400px; margin: 16px 0 28px; }}
.picks h2 {{ font-size: 18px; margin: 0 0 10px; }}
.card {{ display: flex; gap: 14px; align-items: flex-start; border: 2px solid #f0b400; background: #fffdf5; border-radius: 10px; padding: 12px 16px; margin-bottom: 10px; }}
.card .n {{ flex: none; width: 30px; height: 30px; border-radius: 50%; background: #f0b400; color: #fff; font-weight: 700; display: flex; align-items: center; justify-content: center; }}
.card .mk {{ font-size: 19px; font-weight: 700; }}
.card .ml {{ color: #8a5a00; margin: 2px 0 4px; }}
.card .mm {{ color: #555; font-size: 14px; }}
.details {{ margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; white-space: normal; }}
.details .lbl {{ font-size: 12px; color: #666; font-weight: 400; margin-right: 2px; }}
.chip {{ font-size: 12.5px; font-weight: 500; background: #eef3fb; color: #1e4e8c; border-radius: 12px; padding: 2px 8px; }}
.chip em {{ font-style: normal; color: #5a6b85; font-size: 11.5px; }}
td.kw {{ min-width: 230px; max-width: 300px; white-space: normal; }}

.card > div:nth-child(2) {{ flex: 1; }}
button.w {{ font: inherit; font-size: 14px; padding: 6px 12px; border-radius: 8px; border: 1px solid #2e7d32; background: #fff; color: #2e7d32; cursor: pointer; white-space: nowrap; }}
button.w:hover {{ background: #e8f5e9; }}
.btns {{ display: flex; flex-direction: column; gap: 6px; align-items: stretch; }}
button.p {{ font: inherit; font-size: 14px; padding: 6px 12px; border-radius: 8px; border: 1px solid #2b6cb0; background: #2b6cb0; color: #fff; cursor: pointer; white-space: nowrap; }}
button.p:hover {{ background: #1e4e8c; }}
button.p.sent {{ background: #fff; color: #2b6cb0; }}
button.p:disabled {{ border-color: #bbb; color: #999; background: #f5f5f5; cursor: default; }}
button.w.on {{ background: #2e7d32; color: #fff; }}
button.w:disabled {{ border-color: #bbb; color: #999; background: #f5f5f5; cursor: default; }}
.done .kw, .done .mk {{ text-decoration: line-through; color: #666; }}
.policies {{ max-width: 1400px; margin: 0 0 28px; }}
.policies h2 {{ font-size: 18px; margin: 0 0 8px; }} .policies h2 span {{ font-weight: 400; color: #595959; font-size: 14px; }}
.policies ul {{ list-style: none; padding: 0; margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 10px; }}
.policies li {{ border: 1px solid #b7d3c0; background: #f6fbf7; border-radius: 10px; padding: 10px 14px; }}
.policies li a {{ font-weight: 700; color: #1d4d2c; text-decoration: none; }} .policies li a:hover {{ text-decoration: underline; }}
.policies button.own {{ font: inherit; font-size: 14px; padding: 6px 12px; border-radius: 8px; border: 1px solid #2e7d32; background: #fff; color: #2e7d32; cursor: pointer; }}
.policies button.own:hover {{ background: #e8f5e9; }}
.policies .pk {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }} .policies .pk span {{ font-size: 13px; color: #555; margin-right: 2px; }}
.policies .pm {{ color: #555; font-size: 13px; margin: 4px 0; }} .policies .pl {{ color: #444; font-size: 13px; margin-bottom: 8px; }}
.notice {{ max-width: 1400px; background: #fff3f3; border: 1px solid #f2b8b5; color: #8c1d18; border-radius: 8px; padding: 10px 14px; margin: 12px 0; }}
</style></head><body>
<h1>오늘의 블로그 키워드 · {today} <a href="/home#status" target="_top" style="font-size:15px;font-weight:normal">전체 진행 상황 보기 →</a></h1>
<p class="meta"><b>작년 시즌 {period_text} 검색수 기준</b> · 후보 {stats['candidates']}개 중 점수 상위 {len(rows)}개<br>
작년 시즌 검색수 = 현재 월 검색수 × 데이터랩 추이 비율(추정) · 기회 지수 = 작년 시즌 검색수 ÷ (블로그 + 카페 글 수) · 시즌 변화 = 작년 시즌 ÷ 최근 30일</p>
<div class="picks"><h2>오늘 꼭 쓸 키워드 {len(musts)}개</h2>
{cards}
</div>
{_policies_html(stats.get("policies")) if buttons else ""}<h2 style="font-size:18px">전체 추천 {len(rows)}개 <span style="font-weight:400;color: #666;font-size:14px">(★ = 꼭 쓸 키워드)</span></h2>
<table><tr><th>순위</th><th class="kw">키워드</th><th>작년 시즌<br>검색수(추정)</th><th>현재<br>월 검색수</th><th>블로그<br>문서 수</th><th>카페<br>글 수</th><th>기회 지수</th><th>시즌 변화</th><th>점수</th><th>광고 경쟁도</th><th class="why">추천 이유</th><th>블로그 검색</th><th>{'포스팅 · 작성 기록' if buttons else '복사'}</th></tr>
{body}
</table>
{_trends_html(stats.get("trends"))}
""" + ("""<div id="notice" class="notice" hidden>'오늘 썼어요'·'보내기' 버튼을 쓰려면 key 폴더의 <b>open_report.bat</b>을 더블클릭해 리포트를 여세요.</div>
""" + REPORT_SCRIPT if buttons else COPY_SCRIPT) + "</body></html>\n", encoding="utf-8")


def send_telegram(rows, today, keys):
    musts = [r for r in rows if r.get("must")]
    text = f"오늘의 블로그 키워드 ({today})\n\n[오늘 꼭 쓸 {len(musts)}개]\n" + "\n".join(
        f"★ {r['keyword']} - {r['must']}" for r in musts) + "\n\n[전체 추천]\n" + "\n".join(
        f"{i}. {r['keyword']} · 작년 시즌 검색 {r['volume']:,} · 점수 {r['score']}" for i, r in enumerate(rows, 1))
    url = f"https://api.telegram.org/bot{keys['TELEGRAM_BOT_TOKEN']}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": keys["TELEGRAM_CHAT_ID"], "text": text}).encode("utf-8")
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=15).close()
        log("텔레그램 전송 완료")
    except Exception as e:
        # 오류 메시지에 봇 토큰이 섞일 수 있어 내용은 출력하지 않습니다.
        log(f"[경고] 텔레그램 전송 실패 ({type(e).__name__})")


def print_rows(rows):
    for i, r in enumerate(rows, 1):
        print(f"  {i:>2}. {r['keyword']}  작년 시즌 {r['volume']:,} · 지금 {r.get('now_volume', 0):,} · "
              f"문서 {r['blog_total']:,} · 시즌 {(r['growth'] - 1) * 100:+.0f}% · 점수 {r['score']}")
        print(f"      └ {r['reason']}")
        if r.get("details"):
            print(f"      └ 세부: {', '.join(name for name, _ in r['details'])}")


# ---------- 실행 ----------

def normalize(keyword):
    return "".join(str(keyword).split())


def add_written(db, keyword):
    db.execute("INSERT OR REPLACE INTO written VALUES (?, ?)", (normalize(keyword), date.today().isoformat()))
    db.commit()


def remove_written(db, keyword):
    removed = db.execute("DELETE FROM written WHERE keyword = ?", (normalize(keyword),)).rowcount > 0
    db.commit()
    return removed


def add_sent(db, keyword):
    db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?)", (normalize(keyword), date.today().isoformat()))
    db.commit()


def sent_keywords(db):
    return [r[0] for r in db.execute("SELECT keyword FROM sent")]


def written_keywords(db):
    return [r[0] for r in db.execute("SELECT keyword FROM written ORDER BY day DESC, keyword")]


def mark_written(words):
    db = open_db()
    for w in words:
        add_written(db, w)
    print(f"작성 완료로 기록했습니다 (이후 추천에서 제외): {', '.join(words)}")


def unmark_written(words):
    db = open_db()
    removed = [w for w in words if remove_written(db, w)]
    missing = [w for w in words if w not in removed]
    if removed:
        print(f"작성 기록을 취소했습니다: {', '.join(removed)}")
    if missing:
        print(f"작성 기록에 없는 키워드입니다: {', '.join(missing)}")


def run(today=None, refresh=False, seeds=None, period=None, open_browser=True):
    """seeds: 직접 뽑기 — 이 씨앗으로 따로 뽑아 reports\직접뽑기\에 저장합니다. 매일 리포트·기록(history.db)은 그대로 둡니다.
    period: 직접 뽑기의 기준 기간 (시작일, 종료일 date). 없으면 매일 리포트와 같은 '작년 시즌'."""
    today = today or date.today()
    config = load_config()
    custom = bool(seeds)
    result_path = REPORT_DIR / f"{today.isoformat()}.json"
    if result_path.exists() and not refresh and not custom:
        # 같은 날 다시 실행하면 아침 첫 결과를 그대로 보여 줍니다 (API를 다시 부르지 않음).
        saved = json.loads(result_path.read_text(encoding="utf-8"))
        log("오늘 첫 결과를 그대로 보여 줍니다. 새로 뽑으려면 --refresh 를 붙여 실행하세요.")
        # 예전 기준으로 붙은 검색 없는 세부 키워드(검색수 10)도 다시 찾습니다.
        missing = [r for r in saved["top"]
                   if len([d for d in r.get("details", []) if d[1] >= MIN_DETAIL_VOLUME]) < 3]
        if missing:
            log(f"  세부 키워드가 모자란 {len(missing)}개만 다시 찾습니다.")
            keys = keywordstool.load_keys(required=keywordstool.REQUIRED_KEYS)
            add_details(missing, {}, load_seeds(), keys)
            result_path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        publish(saved["top"], today, saved["candidates"], config, saved.get("period"), saved.get("trends"),
                saved.get("policies"))
        return

    seeds = seeds or load_seeds()
    keys = keywordstool.load_keys(required=keywordstool.REQUIRED_KEYS + naver_api.OPENAPI_KEYS)
    db = open_db()

    start, end = period if custom and period else season_window(today, config["season_months_ahead"])
    period = [start.isoformat(), end.isoformat()]

    if not wait_for_internet():
        sys.exit("[오류] 10분 동안 인터넷에 연결되지 않아 오늘 키워드를 뽑지 못했습니다. 연결된 뒤 홈의 [지금 뽑기]를 눌러 주세요.")
    log(f"1/5 연관 키워드 수집 (씨앗 {len(seeds)}개)")
    found = collect_candidates(seeds, keys)
    banned = [b for b in config["banned_words"] + config.get("topic_banned", []) if b]
    # 직접 뽑기는 다른 블로그용이라 매일 리포트의 추천·작성 기록과 상관없이 모두 보여 줍니다.
    skip = set() if custom else excluded_keywords(db, today, config["skip_recommended_days"])
    if PROFILE in PROFILES and not custom:
        skip |= blog_done()
    # Keywords already sent or written also keep out their near twins (운전면허필기시험접수 → 운전면허필기시험).
    done = [] if custom else [normalize(k).upper() for k in sent_keywords(db) + written_keywords(db)]
    if PROFILE in PROFILES and not custom:
        done += sorted(blog_done())
    scan = sorted(
        ((kw, vol) for kw, (vol, _) in found.items()
         if vol >= config["min_now_volume"] and normalize(kw).upper() not in skip and not any(b in kw for b in banned)
         and not any(_same_topic(kw, d) for d in done)),
        key=lambda x: x[1], reverse=True)[:config["scan_limit"]]
    log(f"  연관 키워드 {len(found)}개 → 추정 대상 {len(scan)}개")

    log(f"2/5 작년 시즌({period[0]} ~ {period[1]}) 검색수 추정 (데이터랩)")
    season = estimate_season(dict(scan), keys, today, start, end, per_month=custom)
    pool = sorted(
        (kw for kw, (est, _) in season.items() if config["min_volume"] <= est <= config["max_volume"]),
        key=lambda kw: season[kw][0], reverse=True)[:config["candidate_limit"]]
    log(f"  추정 {len(season)}개 → 작년 시즌 검색수 {config['min_volume']:,}~{config['max_volume']:,} 후보 {len(pool)}개")
    if not pool:
        sys.exit("[오류] 조건에 맞는 후보가 없습니다. config.json의 검색수 범위나 seeds.txt를 확인해 주세요.")

    log(f"3/5 블로그·카페 글 수 조회 ({len(pool)}개)")
    totals = fetch_each(naver_api.blog_total, "블로그 문서 수", pool, keys)
    cafes = fetch_each(naver_api.cafe_total, "카페 글 수", pool, keys)

    rows = [
        {"keyword": kw, "volume": season[kw][0], "now_volume": found[kw][0], "comp": found[kw][1],
         "blog_total": totals[kw], "cafe_total": cafes.get(kw, 0),
         "opportunity": season[kw][0] / max(totals[kw] + cafes.get(kw, 0), 1), "growth": season[kw][1]}
        for kw in pool if kw in totals
    ]
    if not rows:
        sys.exit("[오류] 블로그 문서 수를 하나도 가져오지 못했습니다. NAVER_CLIENT_ID/SECRET을 확인해 주세요.")
    top = distinct_top(score_rows(rows, config["weights"]), config["top_n"])

    log("4/5 세부 키워드 수집")
    add_details(top, found, seeds, keys)

    log("5/5 리포트 저장")
    if custom:
        return publish_custom(top, today, len(rows), config, period, seeds, open_browser)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    trends = (TRENDS or [])[:config["google_trends"].get("show", 20)]
    policies = new_policies(today) if PROFILE == "blog" else []
    log(f"  새 정책 {len(policies)}개 (정책브리핑)")
    result_path.write_text(json.dumps({"top": top, "candidates": len(rows), "period": period, "trends": trends,
                                       "policies": policies},
                                      ensure_ascii=False, indent=1),
                           encoding="utf-8")
    # 같은 날 --refresh 로 다시 뽑으면 그날 기록을 새 결과로 바꿉니다.
    db.execute("DELETE FROM recommendations WHERE day = ?", (today.isoformat(),))
    db.executemany(
        "INSERT OR REPLACE INTO recommendations VALUES (?, ?, ?, ?, ?, ?)",
        [(today.isoformat(), r["keyword"], r["score"], r["volume"], r["blog_total"], r["growth"]) for r in top],
    )
    db.commit()

    publish(top, today, len(rows), config, period, trends, policies)
    if PROFILE == "blog" and all(keys.get(k) for k in TELEGRAM_KEYS):
        send_telegram(top, today.isoformat(), keys)


def publish(top, today, candidates, config, period=None, trends=None, policies=None):
    """꼭 쓸 키워드를 고르고, 리포트(HTML·CSV)를 쓰고 화면에 보여 준 뒤 브라우저로 엽니다.

    이미 블로그로 보냈거나 '오늘 썼어요'로 기록한 키워드는 꼭 쓸 키워드에서 빼고(전체 추천 목록에는 남김),
    리포트를 다시 열 때마다 다시 고릅니다."""
    db = open_db()
    try:
        done = {normalize(k) for k in sent_keywords(db) + written_keywords(db)}
    finally:
        db.close()
    for r in top:
        r["must"] = None
    musts = pick_must([r for r in top if normalize(r["keyword"]) not in done], config["must_n"])
    html_path = REPORT_DIR / f"{today.isoformat()}.html"
    csv_path = REPORT_DIR / f"{today.isoformat()}.csv"
    # life 리포트는 보기용: '블로그 4곳에 보내기'·'오늘 썼어요' 버튼 없음 (life 예약 작업이 .json을 읽고 --written으로 기록)
    write_html(top, html_path, today.isoformat(), {"candidates": candidates, "period": period, "trends": trends,
                                                   "policies": policies},
               buttons=PROFILE == "blog")
    write_csv(top, csv_path)

    print(f"\n★ 오늘 꼭 쓸 키워드 {len(musts)}개")
    for r in musts:
        print(f"  ★ {r['keyword']}  ({r['must']})")
    print(f"\n오늘의 추천 키워드 {len(top)}개")
    print_rows(top)
    print(f"\n리포트: {html_path}\nCSV:    {csv_path}")
    if config["open_report"]:
        import report_server
        report_server.open_report(html_path.name)


# 직접 뽑기 결과 페이지는 매일 리포트와 헷갈리지 않게 제목·문구·색을 바꿉니다.
CUSTOM_WORDS = (("오늘의 블로그 키워드", "직접 뽑은 키워드"), ("오늘 꼭 쓸 키워드", "꼭 쓸 키워드"),
                ("작년 시즌", "선택 기간"), ("작년 이 시기", "선택 기간"), ("시즌 변화", "기간 변화"),
                (' <a href="/home#status" target="_top" style="font-size:15px;font-weight:normal">전체 진행 상황 보기 →</a>', ""))
CUSTOM_STYLE = ("<style>body{background:#f3f6ff} h1{color:#1e4e8c} h1::before{content:'직접 뽑기 결과';display:block;"
                "font-size:13px;font-weight:700;color:#fff;background:#2b6cb0;border-radius:6px;padding:3px 10px;width:max-content;margin-bottom:6px}</style>")


def publish_custom(top, today, candidates, config, period, seeds, open_browser=True):
    """직접 뽑기 결과: reports\직접뽑기\날짜_시각_첫씨앗.html·.csv (매일 리포트와 따로). 파일 이름(확장자 없이)을 돌려줍니다."""
    out = REPORT_DIR / "직접뽑기"
    out.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now():%Y-%m-%d_%H%M}_{re.sub(r'[^0-9A-Za-z가-힣]+', '', seeds[0])[:20] or '키워드'}"
    musts = pick_must(top, config["must_n"])
    write_html(top, out / f"{name}.html", f"{today.isoformat()} · 씨앗: {', '.join(seeds)}",
               {"candidates": candidates, "period": period}, buttons=False)
    page = (out / f"{name}.html").read_text(encoding="utf-8")
    for old, new in CUSTOM_WORDS:
        page = page.replace(old, new)
    (out / f"{name}.html").write_text(page.replace("</head>", CUSTOM_STYLE + "</head>", 1), encoding="utf-8")
    write_csv(top, out / f"{name}.csv")
    print(f"\n★ 꼭 쓸 키워드 {len(musts)}개")
    for r in musts:
        print(f"  ★ {r['keyword']}  ({r['must']})")
    print(f"\n추천 키워드 {len(top)}개")
    print_rows(top)
    print(f"\n리포트: {out / (name + '.html')}\nCSV:    {out / (name + '.csv')}")
    if open_browser and config["open_report"]:  # through the report server, so its 보내기·썼어요 buttons work
        import report_server
        report_server.open_report(f"직접뽑기/{name}.html")
    return name


def main():
    keywordstool.setup_console()
    parser = argparse.ArgumentParser(description="매일 블로그 추천 키워드 리포트")
    parser.add_argument("--written", nargs="+", metavar="키워드", help="이미 글을 쓴 키워드로 기록 (이후 추천 제외)")
    parser.add_argument("--unwritten", nargs="+", metavar="키워드", help="잘못 기록한 작성 키워드 취소")
    parser.add_argument("--skip-if-done", action="store_true", help="오늘 리포트가 이미 있으면 실행하지 않음")
    parser.add_argument("--refresh", action="store_true", help="오늘 결과를 버리고 새로 뽑기")
    parser.add_argument("--seeds", nargs="*", metavar="씨앗", help="직접 뽑기: 이 씨앗 키워드로 따로 뽑기 (쉼표로 구분, 비우면 물어봄)")
    parser.add_argument("--profile", choices=["blog", *PROFILES], default="blog",
                        help="blog(기본): seeds.txt·history.db·reports / life: seeds_life.txt·history_life.db·reports/life")
    args = parser.parse_args()
    if args.profile != "blog":
        use_profile(args.profile)
    if args.seeds is not None:
        text = " ".join(args.seeds) or input("씨앗 키워드를 쉼표로 구분해 입력하세요 (예: 청년지원금, 전세대출): ")
        seeds = [s.strip() for s in re.split(r"[,\n]", text) if s.strip()]
        if not seeds:
            sys.exit("씨앗 키워드가 없습니다.")
        return run(seeds=seeds)
    if args.written:
        mark_written(args.written)
    elif args.unwritten:
        unmark_written(args.unwritten)
    elif args.skip_if_done and (REPORT_DIR / f"{date.today().isoformat()}.html").exists():
        log("오늘 리포트가 이미 있어 건너뜁니다.")
    elif PROFILE != "blog":  # the "뽑는 중" marker belongs to the blog report the home page shows
        run(refresh=args.refresh)
    else:
        global _making
        RUNNING_FILE.parent.mkdir(exist_ok=True)
        RUNNING_FILE.write_text(str(os.getpid()), encoding="utf-8")
        _making = True
        try:
            run(refresh=args.refresh)
        finally:
            _making = False
            try:
                RUNNING_FILE.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
