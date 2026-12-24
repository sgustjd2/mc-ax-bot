# mc-ax-bot

회사 주변 맛집을 찾고, 점심을 같이 정하고, 커피 당번을 뽑고, 펫을 키우는 팀 Slack 봇.

## 기능

| 기능 | Slack 명령 | 하는 일 | 설명서 |
|---|---|---|---|
| 🍜 맛집 | `/맛집` `/맛집추가` `/뽑기`<br>`/한식` `/중식` `/일식` 등 | 도보 시간·가격·포장으로 찾기, 랜덤 뽑기 | [app/places](app/places/README.md) |
| 🍽️ 점심 투표 | `/같이점심 @이름` · `/점심` | 부른 사람을 멘션해 후보 3곳 투표 | [app/lunch](app/lunch/README.md) |
| ☕ 커피 뽑기 | `/커피` | 고른 사람 중 한 명이 쏘기 | [app/coffee](app/coffee/README.md) |
| 🎲 이벤트 | `/펫 이벤트` · `/펫 퀴즈` · `/펫 소수결` | 함께 놀고 펫 XP 받기 | [app/events](app/events/README.md) |
| 🧰 업무 도구 | `/투표` `/메모` `/프롬프트` `/리뷰어` `/대비` | 빠른 투표, 나만 보는 할 일 알림, 생성 프롬프트 검색, 리뷰어 뽑기, 색 대비 검사 | [app/desk](app/desk/README.md) |
| 🐣 다마고치 | `/펫` | 활동하면 자라는 동물, 퀘스트·상점·대결 | [app/pet](app/pet/README.md) |

## 폴더 구조

```
mc-ax-bot/
├── mc_ax_bot.py          실행 파일 (여기서 시작)
├── app/
│   ├── router.py         명령·버튼을 각 기능으로 나눠 줌
│   ├── scheduler.py      시간 맞춰 도는 자동 작업
│   ├── core.py           공통: 설정·토큰·Slack 호출
│   ├── places/           🍜 맛집 · 뽑기
│   ├── lunch/            🍽️ 점심 투표
│   ├── events/           🎲 퀴즈 · 소수결
│   ├── coffee/           ☕ 커피 뽑기
│   └── pet/              🐣 다마고치
├── tools/                가끔 손으로 돌리는 도구
├── tests/                기능별 테스트
├── assets/animals/       동물 그림 140장
└── slack-manifest.json   Slack 앱 설정
```

## 어디를 고치면 되나

| 바꾸고 싶은 것 | 파일 |
|---|---|
| 목록·가게 카드 모양 | `app/places/views.py` |
| 검색 조건 (`도보 5분`, `별점4` …) | `app/places/finder.py` |
| 맛집 추가·수정 창 | `app/places/forms.py` |
| 점심 투표 시각·후보 수 | `app/lunch/polls.py` 맨 위 |
| 커피 뽑기 화면 | `app/coffee/roulette.py` |
| 펫 XP·상점 가격·성장 단계 | `app/pet/logic.py` 맨 위 |
| 새 슬래시 명령 | `app/router.py` + `slack-manifest.json` ([방법](app/README.md)) |

## 시작하기

**1. 설정** — 회사 위치와 채널 ID는 저장소에 없다. 예시를 복사해 채운다.

```bash
cp config.example.json config.local.json
```

| 키 | 내용 |
|---|---|
| `office` | 기준 위치 `{"name": 화면에 보일 이름, "lat": 위도, "lon": 경도}` |
| `district` | 주소를 짧게 보일 때 떼는 구 이름 (`서울 ○○구` 생략) |
| `coffee_channel` | 커피 뽑기 결과를 올릴 Slack 채널 ID |

**2. 파이썬 환경**

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install slack_sdk==3.49.0
```

**3. 토큰** — Bitwarden Secrets Manager에 저장하면 봇이 `agent-secret`으로 읽는다.

| 이름 | 내용 |
|---|---|
| `MATZIP_SLACK_APP_TOKEN` | 앱 수준 토큰 `xapp-…` (scope `connections:write`) |
| `MATZIP_SLACK_BOT_TOKEN` | 봇 토큰 `xoxb-…` (scope `commands`, `chat:write`, `files:write`) |
| `KAKAO_REST_API_KEY` | 카카오 REST API 키 (카카오맵 사용 설정 ON) |

**4. 상시 실행 (macOS launchd)** — `local.hermes.mc-ax-bot.plist.example`을 `local.hermes.mc-ax-bot.plist`로 복사하고 `/PATH/TO/mc-ax-bot`을 실제 경로로 바꾼 뒤:

```bash
cp local.hermes.mc-ax-bot.plist ~/Library/LaunchAgents/
```

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.hermes.mc-ax-bot.plist
```

## 운영

재시작 (코드를 고친 뒤에도):

```bash
launchctl kickstart -k gui/$(id -u)/local.hermes.mc-ax-bot
```

실행 중인지 확인:

```bash
launchctl list | grep mc-ax
```

로그 보기:

```bash
tail -f logs/mc-ax-bot.log
```

테스트 (네트워크 없이 돈다):

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

| 증상 | 확인할 것 |
|---|---|
| Slack에 `dispatch_failed` | 봇이 꺼져 있다 → 재시작 |
| 가게 검색칸에 아무것도 안 뜸 | 카카오 키·카카오맵 사용 설정 (로그에 `카카오 검색 실패`) |
| 자동 글이 안 올라옴 | 그 채널에 `/invite @mc-ax` 했는지, `/점심 여기`로 채널을 정했는지 |

퇴근알리미 봇과는 Slack 앱·토큰·코드·프로세스가 모두 따로다.

## 저장소에 올리지 않는 것

`config.local.json` · `data/`(맛집·펫·투표 데이터, Slack ID) · `logs/` · `.venv/` · 실제 plist — 모두 `.gitignore`에 있다.
