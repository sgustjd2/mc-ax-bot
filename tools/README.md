# tools — 가끔 손으로 돌리는 도구

모두 저장소 맨 위 폴더에서 `python -m tools.이름`으로 실행한다.

## 맛집 한꺼번에 등록

회사 반경 안 음식점 중 카카오맵 별점 2.5 이상·후기 3개 이상인 곳을 등록한다.

```bash
.venv/bin/python -m tools.import_kakao candidates 500
```

별점은 카카오 로컬 API에 없어서 카카오맵 장소 페이지에서 읽어 `ID:별점:후기수,...` 형식의 파일로 만든 뒤 합친다.

```bash
.venv/bin/python -m tools.merge_ratings 읽은결과.txt
```

```bash
.venv/bin/python -m tools.import_kakao register data/ratings.json
```

이미 있는 가게는 별점만 갱신하고, 사람이 넣은 값은 건드리지 않는다.

## 동물 그림

| 파일 | 하는 일 |
|---|---|
| `gen_ages.py` | Meshy로 그림 한 장 생성 (3 크레딧) |
| `cutout.py` | 마젠타 배경을 오려 투명 PNG로 |
| `upload_animals.py` | 그림을 Slack에 올리고 파일 ID 저장 |

한 장 다시 만들기 (Pillow가 있는 파이썬으로):

```bash
agent-secret run -- python -m tools.gen_ages fox 40
```

그다음 `data/animal_files.json`에서 그 항목을 지우고 올린다(이미 있는 항목은 건너뛴다).

```bash
.venv/bin/python -m tools.upload_animals
```

Meshy 자체 배경 제거는 흰 배와 테두리에 구멍이 나서 다크 모드에서 깨진다. 그래서 단색 배경으로 만든 뒤 `cutout.py`로 오린다.
