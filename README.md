# keyword

네이버 API로 블로그 키워드를 찾는 도구입니다. 파이썬 표준 라이브러리만 사용합니다.

## 준비
`%USERPROFILE%\.config\naver-searchad.env`
```
NAVER_SEARCHAD_API_KEY=...       # 검색광고 API
NAVER_SEARCHAD_SECRET_KEY=...
NAVER_SEARCHAD_CUSTOMER_ID=...
NAVER_CLIENT_ID=...              # NAVER API HUB (네이버 클라우드 플랫폼: 블로그·카페 검색, 검색어 트렌드)
NAVER_CLIENT_SECRET=...
TELEGRAM_BOT_TOKEN=...           # 선택: 텔레그램 알림
TELEGRAM_CHAT_ID=...
```

## 사용법
| 명령 | 설명 |
| --- | --- |
| `python keywordstool.py "사주풀이,궁합"` | 키워드 검색수 조회 (최대 5개) |
| `python daily_keywords.py` | 작년 시즌(1년 전 기준 한 달 뒤 한 달) 검색수로 추천 10개 + 꼭 쓸 3개(★) → `reports\날짜.html`, `.csv` |
| 리포트의 **블로그 4곳에 보내기** | 메인 키워드 → 1번 블로그, 세부 키워드 3개 → 2~4번 블로그로 Blog Automator에 글 작성·임시저장 요청. 동시에 자동 포스팅 프로그램(8777)에 메인 키워드 + 이미지로 guidejung·gov 발행 요청. 두 프로그램이 모두 켜져 있어야 함 |
| 리포트 맨 아래 **내 키워드로 보내기** | 추천 목록에 없는 키워드를 직접 넣고 [세부 키워드 찾기] → 리포트와 같은 기준(한 달 30번 이상 검색)으로 세부 키워드를 찾아 [블로그 4곳에 보내기]. 보내기는 위 버튼과 똑같이 처리 (세부 키워드가 모자라면 남은 블로그는 메인 키워드). 예전 리포트에도 보임 |
| `open_report.bat` 더블클릭 | 오늘 리포트 열기 (없으면 먼저 만듦) — **'오늘 썼어요' 버튼으로 작성 기록** |
| `D:\guidejung\google_trends\구글트렌드.bat` 더블클릭 (`구글트렌드_7일.bat`) | 구글 트렌드 '지금 뜨는 검색어'만 따로 보기: 한국 최근 48시간(또는 7일), 글감 분야만 → 그 폴더의 `결과\날짜_시각_KR_48h.html`·`.csv` 저장 후 열기. 본체는 이 저장소의 `google_trends.py` (`--out 폴더`·`--hours 168`·`--active`·`--all`) |
| `python daily_keywords.py --refresh` | 오늘 결과를 버리고 새로 뽑기 (같은 날 다시 실행하면 첫 결과 유지) |
| (따로) 키워드 직접 뽑기 | 기존 흐름과 섞이지 않게 별도 폴더 `D:\guidejung\issue`의 독립 프로그램으로 옮김 (8766 포트, 업데이트.bat 대상 아님). 이 저장소의 `daily_keywords.py --seeds`/`run(seeds=, period=)`는 그 프로그램이 같은 계산을 쓰려고 남겨 둔 것 |
| `python daily_keywords.py --written 궁합` | 이미 쓴 키워드로 기록 (이후 추천 제외) |
| `python daily_keywords.py --unwritten 궁합` | 잘못 기록한 키워드 취소 |
| `setup_task.bat` 더블클릭 | 자동 실행 등록: 로그인할 때 + 매일 07:50 (하루 1번만). 실행할 때마다 먼저 4개 프로그램을 업데이트 |
| 바탕화면 **guidejung 시작** (`D:\guidejung\전체실행.bat` → `start_all.ps1`) | guidejung 홈(브라우저 탭 1개)을 열고 Local·Blog Automator·autopost·shot·블로그 크롬 4개·Flow용 크롬을 켬(켜진 것은 건너뜀). 프로그램 창은 띄우지 않고, 오늘 키워드도 창 없이 뽑아 홈에 보여 줌. 홈이 이미 열려 있으면 새 탭을 열지 않음 |
| guidejung 홈 `http://127.0.0.1:8775/home` (`home_page.py`) | 한 화면에서 탭으로: ① 오늘 키워드(리포트) · ② 진행 상황(`/status`, `status_page.py`) · 영상(shot 8790) · 사이트 글(autopost 8777) · 도움말. 리포트에서 보내면 진행 상황 탭으로 넘어감 |
| 바탕화면 **guidejung 끄기** (`D:\guidejung\모두끄기.bat` → `stop_all.ps1`) | Blog Automator·autopost·shot·리포트 서버·블로그/Flow 크롬을 끔 (작업 중이면 먼저 물어봄, Local은 그대로) |
| 바탕화면 **guidejung 업데이트** (`D:\guidejung\업데이트.bat`) | 4개 프로그램을 GitHub 최신 코드로. 바탕화면은 이 3개만 두고, 블로그·Flow 크롬 바로가기는 `D:\guidejung\바로가기`로 옮김 |
| `D:\guidejung\업데이트.bat` 더블클릭 | key·BlogAutomator·autopost·shot을 GitHub 최신으로 받고, 새 코드를 받은 프로그램이 켜져 있으면 다시 켬 (`update_all.ps1`, 기록 `logs\update.log`). 처음 한 번은 `update_all.bat`으로 실행하면 `업데이트.bat`이 만들어짐 |

- 씨앗 키워드: `seeds.txt` (한 줄에 하나)
- 새 정책: '오늘 꼭 쓸 키워드' 아래 **새 정책 · 먼저 쓰기** 칸(최대 12개, 최신순). 정책브리핑(korea.kr) 최근 7일 보도자료를 `policy_news.py`가 고릅니다(RSS는 중단돼 목록 페이지를 읽음). 기준: 1차 제목의 지원·신청 단어 → 2차 **Claude Code(구독)**가 '개인·가구·소상공인이 직접 신청하거나 받을 수 있는 지원인가'를 판단하고 정책 이름을 붙임(행사·성과·결과 발표·기관 대상 모집은 탈락). 판단은 `reports\policy_judged.json`에 남아 같은 보도자료는 다시 묻지 않음. Claude가 실패하면 1차 결과 8개. 통과한 정책은 7일 동안 계속 보이고, 그 정책 이름(비슷한 이름 포함)으로 블로그에 보냈거나 '오늘 썼어요'를 누르면 빠집니다. 카드마다 보도자료 제목과 **키워드 후보 2~3개**(제목의 공식 이름 먼저, 그다음 Claude가 제안한 검색어)가 버튼으로 나오고, 누른 후보가 맨 아래 '내 키워드로 보내기' 칸에 들어감([직접 입력]은 빈칸). 후보 중 하나라도 보내면 빠짐. 미리 보기 `python policy_news.py`
- 구글 트렌드: 매일 리포트 맨 아래에 **구글 트렌드 지금 뜨는 검색어** 칸(20개, 법·정부·비즈니스·금융·직업·교육·건강)을 **보여 주기만** 합니다. 씨앗으로는 쓰지 않습니다(2026-11-28: 씨앗으로 쓰니 회사 이름에서 주가 키워드만 나옴, `"seed": false`). 주가·ETF·지수·시세·코인 같은 키워드는 어느 씨앗에서 왔든 추천하지 않습니다(`topic_banned`).
- 다시 추천하지 않는 키워드: 최근 14일(`skip_recommended_days`) 추천한 것, **블로그로 보낸 것**, **작성 완료** 누른 것 (띄어쓰기·대소문자 무시). 보냈거나 쓴 키워드와 거의 같은 키워드(한쪽이 다른 쪽을 품거나 5글자 이상 겹침, 예: 재직증명서 → 재직증명서양식)도 빼고, 하루 10개 안에서도 같은 주제는 하나만 남깁니다. 그날 리포트는 아침 첫 결과를 유지하므로 바로 반영하려면 `python daily_keywords.py --refresh`
- 작년 시즌 검색수 = 현재 월 검색수 × 데이터랩 추이 비율 (추정값)
- 기회 지수 = 작년 시즌 검색수 ÷ (블로그 + 카페 글 수)
- 추천 키워드마다 실제로 검색되는 세부 키워드 3개를 함께 보여 줍니다
- 검색수 범위·가중치·추천 개수·꼭 쓸 개수(must_n)·금칙어: `config.json`
- 자동 실행 로그: `logs\daily.log`
- 리포트의 기록 버튼은 이 PC 안에서만 도는 작은 서버(`report_server.py`, 127.0.0.1:8775)를 통해 `history.db`에 저장됩니다. 6시간 동안 쓰지 않으면 스스로 꺼집니다.
- 이미지 폴더(`config.json`의 `image_dir`, 기본 `D:\guidejung\images`): 메인 키워드와 같은 이름의 이미지(예: `IRP세액공제.png`) 또는 이미지 1장. 이미지가 없으면 사이트 글은 이미지 없이 발행됩니다. 쓴 이미지는 `사용완료` 폴더로 옮겨집니다. 사이트 자동 포스팅을 끄려면 `autopost_enabled`를 `false`로.
- 썸네일: 보낼 때 `thumbnail.py`가 블로그 1~4번(1080×1080)·워프(1400×800) 5장을 만들어 `thumbnails\`에 저장합니다. 블로그 썸네일은 Blog Automator가 노란 표 바로 아래에 넣고, 워프 썸네일은 사이트 대표 이미지가 됩니다(이미지 폴더에 직접 넣은 이미지가 있으면 그게 우선). 가운데 문구는 Claude Code가 만들고, 보내기 전에 고칠 수 있습니다.
  - 준비: `thumbnail\` 폴더에 원본 틀 5장(`…_블로그 1번.png`~`_블로그 4번.png`, `…_워프.png`)과 글씨체 `Jalnan2.otf`, `BMDOHYEON_ttf.ttf` (git에 올리지 않음)
  - 직접 만들기: `python thumbnail.py 키워드` 또는 `python thumbnail.py 키워드 "가운데 문구" 확인하기`
