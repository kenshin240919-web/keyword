"""새 정부지원 정책: 정책브리핑(korea.kr) 보도자료 목록에서 지원금·신청 관련 새 소식을 고릅니다.

검색수가 쌓이기 전에 먼저 쓸 글감용 (매일 리포트의 '새 정책 · 먼저 쓰기' 칸). 정책브리핑 RSS는 서비스가 중단돼
목록 페이지를 읽습니다. 실패하면 빈 목록 (리포트는 그대로 만들어짐).

기준: 1차 제목 단어(pick) → 2차 Claude Code(구독, API 비용 없음)가 '개인·가구·소상공인이 직접 신청하거나 받는
지원인가'를 판단하고 정책 이름을 붙임(judge). 판단은 cache 파일에 남겨 같은 보도자료는 다시 묻지 않음.

    python policy_news.py          # 최근 7일 새 정책 미리 보기 (Claude 판단 포함)
"""
import html
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from datetime import date, timedelta

LIST_URL = "https://www.korea.kr/briefing/pressReleaseList.do?pageIndex={page}&startDate={start}&endDate={end}&period="
VIEW_URL = "https://www.korea.kr/briefing/pressReleaseView.do?newsId={id}"
ITEM_RE = re.compile(
    r'pressReleaseView\.do\?newsId=(\d+)[^"]*">\s*<span class="text">\s*<strong>(.*?)</strong>\s*'
    r'(?:<span class="lead">(.*?)</span>\s*)?<span class="source">\s*<span>([\d.]+)</span>\s*<span>(.*?)</span>', re.S)

# 제목에 이 말이 있어야 '받을 수 있는 지원'으로 봄. 본문(lead)에 '신청'이 있으면 점수 +.
BENEFIT = ("지원금", "수당", "바우처", "장려금", "보조금", "급여", "지원사업", "혜택", "감면", "환급", "지급",
           "신청", "모집", "대출", "쿠폰", "할인", "무료", "공제", "인상", "신설", "지원", "부담 없이", "부담 덜",
           "받는다", "받을 수", "드립니다", "준다", "깎아", "돌려", "접수")
# 받는 사람이 없는 소식: 시상·행사·단속·회의·인사 등
NOT_BENEFIT = ("수상", "시상", "공모전", "개최", "협약", "MOU", "간담회", "회의", "단속", "적발", "차관",
               "해외", "국제", "수출", "수주", "포럼", "세미나", "워크숍", "교류", "토론회", "계도", "예산",
               "위원회", "기업", "업계", "산업", "외교", "협력")


def fetch(days=7, today=None, max_pages=40):  # 하루 60~100건, 1쪽 20건
    """최근 days일 보도자료 [{id, title, lead, day, org}] (최신순). 실패하면 그때까지 받은 것."""
    today = today or date.today()
    start, end = (today - timedelta(days=days - 1)).isoformat(), today.isoformat()
    items, seen = [], set()
    for page in range(1, max_pages + 1):
        req = urllib.request.Request(LIST_URL.format(page=page, start=start, end=end),
                                     headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                text = resp.read().decode("utf-8", "replace")
        except Exception as e:
            print(f"  [건너뜀] 정책브리핑 {page}쪽: {type(e).__name__}")
            break
        found = [m for m in ITEM_RE.findall(text) if m[0] not in seen]
        if not found:
            break
        for nid, title, lead, day, org in found:
            seen.add(nid)
            items.append({"id": nid, "title": _clean(title), "lead": _clean(lead)[:300],
                          "day": day.replace(".", "-"), "org": _clean(org)})
        time.sleep(0.3)
    return items


def _clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def score(item):
    """0 = 고르지 않음. 제목의 지원 낱말 수 + 본문에 '신청'이 있으면 2."""
    title = item["title"]
    if any(w in title for w in NOT_BENEFIT):
        return 0
    hits = sum(w in title for w in BENEFIT)
    if not hits:
        return 0
    return hits + (2 if "신청" in item["lead"] else 0)


SITES = ("정부24", "복지로", "보조금24", "고용24", "홈택스", "손택스", "워크넷", "온라인청년센터", "원스톱")


def suggest_keyword(title):
    """제목에서 정책 이름 후보: 「」·‘’·''·""·<> 안의 말 (2~25자, 띄어쓰기 없앰). 없으면 ''."""
    for m in re.findall(r"[「『‘'\"“<〈]([^」』’'\"”>〉]{2,25})[」』’'\"”>〉]", title):
        name = "".join(m.split())
        if not re.fullmatch(r"[\d.,%~·-]+", name) and name not in SITES:
            return name
    return ""


def pick(items, n=8, skip_ids=()):
    """점수 순(같으면 최신)으로 n개. skip_ids: 이전 리포트에 이미 나온 보도자료."""
    rows = [dict(it, score=score(it), keyword=suggest_keyword(it["title"]), url=VIEW_URL.format(id=it["id"]))
            for it in items if it["id"] not in skip_ids]
    rows = [r for r in rows if r["score"]]
    rows.sort(key=lambda r: (r["score"], r["day"]), reverse=True)
    titles = set()  # 같은 보도자료가 여러 번 올라옴 (감사원 사전컨설팅 3건, 2026-12-03)
    key = lambda r: re.sub(r"[^0-9A-Za-z가-힣]", "", r["title"])  # 따옴표만 다른 같은 소식 (초등돌봄, 교육부·행안부)
    rows = [r for r in rows if not (key(r) in titles or titles.add(key(r)))]
    return rows[:n]


JUDGE_PROMPT = """정부 보도자료 제목·요약 목록입니다. 네이버 블로그에 '정부지원 정책 소개' 글로 쓸 만한지 판단하세요.

ok=true: 개인·가구·청년·노인·부모·학생·근로자·농어민·소상공인이 **직접 신청하거나 받을 수 있는** 지원금·수당·바우처·
대출·감면·환급·무료 서비스·혜택·참여자 모집이 새로 생기거나, 바뀌거나, 신청이 시작되는 소식.
ok=false: 행사·시상·회의·성과/사례 공유·결과 발표·통계·단속·예산 확정, 기관·대학·지자체·기업만 대상인 모집·선정,
정부 내부 제도 운영, 이미 끝난 일의 결과.

ok=true이면 keywords에 블로그 키워드 후보 2~3개를 띄어쓰기 없이 2~15자로: 보도자료에 정부가 붙인 공식 이름이 있으면
그것을 맨 앞에 (예: 사잇돌대출, 디지털관광주민증), 나머지는 사람들이 네이버에서 실제로 검색할 만한 말
(예: 대학생AI구독지원, 소상공인AI무료). who에 받는 사람을 10자 안으로 (예: 프리랜서, 대학생).

JSON 배열만 답하세요: [{{"id": "...", "ok": true, "keywords": ["...", "..."], "who": "..."}}, ...]

{items}"""


def judge(cands, cache, claude_cmd="claude", timeout=300):
    """cache(dict id→{ok, keyword, who})에 없는 후보만 Claude Code에 한 번에 묻고 cache를 채웁니다.
    claude가 없거나 실패하면 그대로 (그 후보는 판단 없음)."""
    todo = [c for c in cands if c["id"] not in cache]
    exe = shutil.which(claude_cmd)
    if not todo or not exe:
        return cache
    listing = "\n".join(f"- id {c['id']} | {c['title']} | {c['lead'][:150]}" for c in todo)
    # API 키 환경변수를 빼야 API 요금이 아니라 로그인한 Claude 구독으로 실행됩니다.
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")}
    try:
        p = subprocess.run([exe, "-p", "--output-format", "json"], input=JUDGE_PROMPT.format(items=listing),
                           capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env)
        text = json.loads(p.stdout).get("result", "")
        for j in json.loads(re.search(r"\[.*\]", text, re.S).group(0)):
            if str(j.get("id")) in {c["id"] for c in todo}:
                kws = j.get("keywords") or [j.get("keyword") or ""]
                cache[str(j["id"])] = {"ok": bool(j.get("ok")), "who": str(j.get("who") or "")[:15],
                                       "keywords": ["".join(str(k).split())[:20] for k in kws if str(k).strip()][:3]}
    except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError) as e:
        print(f"  [건너뜀] 새 정책 Claude 판단: {type(e).__name__}")
    return cache


def select(items, cache, done=lambda kw: False, n=12):
    """1차 단어 → 2차 Claude 판단을 통과한 것만, 최신순. done(keyword)=True(보냈거나 쓴 정책)는 뺌.
    Claude 판단이 하나도 없으면(꺼짐·실패) 1차 결과 8개를 judged=False로."""
    cands = pick(items, n=60)
    judge(cands, cache)
    judged = [c for c in cands if c["id"] in cache]
    if not judged:
        return [dict(c, keywords=[c["keyword"]] if c["keyword"] else [], judged=False) for c in cands[:8]]
    rows = []
    for c in judged:
        j = cache[c["id"]]
        if j["ok"]:  # keywords: the name quoted in the title first, then Claude's (older cache entries: "keyword")
            kws = list(dict.fromkeys(k for k in [c["keyword"], *j.get("keywords", [j.get("keyword", "")])] if k))
            rows.append(dict(c, keyword=kws[0] if kws else "", keywords=kws, who=j["who"], judged=True))
    rows = [r for r in rows if not any(done(k) for k in r["keywords"])]
    rows.sort(key=lambda r: r["day"], reverse=True)
    return rows[:n]


def _check():
    a = {"title": "청년 월세 지원 신청 접수 시작", "lead": "12일부터 복지로에서 신청"}
    assert score(a) >= 3
    assert score({"title": "2026 산재 보건의료 대상 수상", "lead": "지원"}) == 0
    assert score({"title": "산불 예방 계도", "lead": ""}) == 0
    assert suggest_keyword("「청년도약계좌」 가입 신청 받는다") == "청년도약계좌"
    assert suggest_keyword("'K-패스' 환급 확대") == "K-패스"
    assert suggest_keyword("아동수당 인상") == ""
    assert suggest_keyword("초등돌봄 신청, '정부24'에서 한 번에!") == ""
    assert [r["id"] for r in pick([dict(a, id="1", day="2026-12-06"), dict(a, id="2", day="2026-12-05")],
                                  skip_ids={"1"})] == ["2"]
    assert len(pick([dict(a, id="1", day="d"), dict(a, id="2", day="d", title="'청년' 월세 지원 신청 접수 시작")])) == 1
    items = [dict(a, id="1", day="2026-12-01"), dict(a, id="2", day="2026-12-02", title="청년 월세 지급 시작"),
             dict(a, id="3", day="2026-12-03", title="청년 바우처 신청")]
    cache = {"1": {"ok": True, "keywords": ["청년월세"], "who": ""}, "2": {"ok": False, "keywords": [], "who": ""},
             "3": {"ok": True, "keywords": ["청년바우처", "청년바우처신청"], "who": ""}}
    assert [r["id"] for r in select(items, dict(cache))] == ["3", "1"]  # 2는 탈락, 최신순
    assert [r["id"] for r in select(items, dict(cache), done=lambda k: k == "청년바우처신청")] == ["1"]  # 후보 중 하나라도 보내면 빠짐


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    _check()
    got = fetch()
    cache = {}
    rows = select(got, cache, n=30)
    print(f"보도자료 {len(got)}건 → 1차 {len(pick(got, n=60))}건 → 통과 {len(rows)}건")
    for r in rows:
        print(f"  {r['day']} {r['org']} | {r['title']} | 후보: {', '.join(r['keywords']) or '-'} · {r.get('who', '')}")
    print("탈락:", [c["title"][:30] for c in pick(got, n=60) if cache.get(c["id"], {}).get("ok") is False])
