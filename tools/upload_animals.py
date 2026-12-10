"""assets/animals/<이름>_<나이>.png 를 Slack에 한 번 올리고, 이미지 블록에 쓸 파일 id를 data/animal_files.json에 저장한다.

형식: {"🦊": {"1": "F…", "10": "F…", …}}. 봇에 files:write 권한이 있어야 한다.
이미 올린 (동물, 나이)는 건너뛰므로 여러 번 실행해도 된다. 그림을 바꿨다면 json에서 해당 항목을 지우고 다시 실행한다.
"""
import json
import urllib.parse
import urllib.request

from app import core
from app.pet import logic as pet

OUT = core.ROOT / "data" / "animal_files.json"


def post(url: str, body: bytes, headers: dict[str, str]) -> bytes:
    req = urllib.request.Request(url, data=body, method="POST", headers={"User-Agent": core.USER_AGENT, **headers})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def upload(emoji: str, name: str, age: int, token: str) -> str:
    path = core.ROOT / "assets" / "animals" / f"{name}_{age}.png"
    data = path.read_bytes()
    form = urllib.parse.urlencode({"filename": path.name, "length": len(data)}).encode()
    res = json.loads(post("https://slack.com/api/files.getUploadURLExternal", form,
                          {"Authorization": f"Bearer {token}", "Content-Type": "application/x-www-form-urlencoded"}))
    if not res.get("ok"):
        raise RuntimeError(f"getUploadURLExternal: {res.get('error')}")
    post(res["upload_url"], data, {"Content-Type": "application/octet-stream"})
    done = json.loads(post("https://slack.com/api/files.completeUploadExternal",
                           json.dumps({"files": [{"id": res["file_id"], "title": f"{emoji} {name} {age}살"}]}).encode(),
                           {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"}))
    if not done.get("ok"):
        raise RuntimeError(f"completeUploadExternal: {done.get('error')}")
    return res["file_id"]


def main() -> None:
    token = core.secret("MATZIP_SLACK_BOT_TOKEN")
    saved = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for emoji, name in pet.ANIMAL_IMAGES.items():
        mine = saved.get(emoji)
        if isinstance(mine, str):  # 예전 형식(동물 하나에 파일 하나)은 1살 그림이었다
            mine = {"1": mine}
        mine = saved[emoji] = mine if isinstance(mine, dict) else {}
        for age in pet.STAGE_AGES[1:]:
            if str(age) in mine or not (core.ROOT / "assets" / "animals" / f"{name}_{age}.png").exists():
                continue
            mine[str(age)] = upload(emoji, name, age, token)
            OUT.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"올림 {emoji} {name} {age}살 → {mine[str(age)]}")
    total = sum(len(v) for v in saved.values())
    print(f"{total}/{len(pet.ANIMAL_IMAGES) * (len(pet.STAGE_AGES) - 1)}장 완료")


if __name__ == "__main__":
    main()
