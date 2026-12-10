# app — 봇 코드

```
Slack ──▶ router.py ──▶ places/ · lunch/ · coffee/ · pet/ ──▶ core.py ──▶ Slack
              ▲
scheduler.py ─┘ (30초마다: 점심 투표·출석체크·MVP)
```

| 파일 | 역할 |
|---|---|
| `router.py` | 슬래시 명령(`on_command`)·버튼(`on_action`)·창 제출(`handle_interactive`)을 기능으로 연결. 도움말 문구, 봇 시작(`main`) |
| `scheduler.py` | 시간 맞춰 도는 작업 |
| `core.py` | 설정(`CONFIG`)·토큰(`secret`)·로그·Slack 호출(`slack_api`, `respond`, `open_view`) |

## 코드 규칙

다른 파일의 함수는 **모듈 이름을 붙여** 부른다.

```python
from app import core
core.respond(url, "안녕")          # O
from app.core import respond       # X — 테스트에서 바꿔치기가 안 된다
```

## 새 슬래시 명령 추가

1. 기능 폴더에 처리 함수를 만든다.
2. `router.py`의 `on_command`에 분기를 넣는다.
3. `slack-manifest.json`의 `slash_commands`에 추가하고, Slack 앱 설정 → App Manifest에 저장한다.
4. `tests/`에 테스트를 넣고 봇을 재시작한다.

버튼은 `action_id`를 정해 `router.py`의 `on_action`에서 받는다. 한 `actions` 블록 안의 `action_id`는 서로 달라야 한다.

## Slack에서 주의할 점

- 슬래시 명령의 첫 답은 `replace_original`로 바꿀 수 없다. 돌아가는 화면이 필요하면 `chat.postMessage` + `chat.update`를 쓴다. 버튼 응답은 바꿀 수 있다.
- 봇 핸들에는 한글·대문자를 쓸 수 없다(매니페스트 저장이 막힌다).
- 링크가 있는 메시지는 `unfurl_links: false`로 보낸다(카카오맵 링크가 크게 펼쳐진다).
