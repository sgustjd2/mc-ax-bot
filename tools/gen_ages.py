"""동물 나이 단계 그림 한 장을 Meshy image-to-image로 만들고 배경을 오려 assets/animals/에 저장한다.

    agent-secret run -- python -m tools.gen_ages fox 40     # MESHY_API_KEY 필요, 한 장에 3 크레딧, Pillow 필요

1살 그림(assets/animals/<이름>_1.png)을 기준으로 10·20·40·60·80·100살을 만든다. 원본은 data/ages_raw/에 남는다.
"""
import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from app.pet.logic import ANIMAL_IMAGES
from tools.cutout import cutout

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "animals"
RAW = ROOT / "data" / "ages_raw"
AGES = {
    10: "slightly bigger than the baby, with slightly brighter and more confident eyes. Nothing else changes",
    20: "wearing a small stylish scarf around the neck, with slightly more confident eyes and a small confident smile. Nothing else changes",
    40: "wearing a neat necktie, with a calm, reliable expression and a very slightly stockier body. Nothing else changes",
    60: "now 60 years old (a gentle senior): a little gray fur around the muzzle, kind relaxed expression, wearing a cozy cardigan",
    80: "now 80 years old (an elder): gray fur patches, tiny round glasses, a knitted vest, a warm tired smile",
    100: "now 100 years old (a very old wise elder): whitish-gray fur, tiny round glasses, a small wooden cane, a gentle sleepy smile, slightly hunched",
}
STYLE = ("Same kawaii sticker style with a thick solid white outline around the whole character, centered, simple flat shading, no circular badge or frame. "
         "Place it on a plain flat solid pure magenta (#FF00FF) background with nothing else in it.")
# 젊은 단계: 자세·체형을 고정해야 같은 캐릭터로 보인다(안 그러면 사람처럼 서 있는 모습으로 바뀐다)
TEMPLATE_SAME = ("Use the reference image as an exact template of the same character, now a few years older. Keep the IDENTICAL pose (if it is sitting, it stays sitting), "
                 "identical chubby round body proportions, identical face shape, identical art style and identical colors. Do NOT change the pose or the body shape, "
                 "do NOT make it taller, slimmer or humanlike, do NOT make it stand up. The ONLY change: it is {desc}. " + STYLE)
TEMPLATE_OLD = "The same character grown older, {desc}. Keep the same species and same base colors. " + STYLE


def call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request("https://api.meshy.ai/openapi/v1/" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {os.environ['MESHY_API_KEY']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def make(name: str, age: int) -> Path:
    uri = "data:image/png;base64," + base64.b64encode((ASSETS / f"{name}_1.png").read_bytes()).decode()
    template = TEMPLATE_SAME if age <= 40 else TEMPLATE_OLD
    task = call("POST", "image-to-image", {"ai_model": "nano-banana-2-lite", "prompt": template.format(desc=AGES[age]),
                                          "reference_image_urls": [uri]})["result"]
    for _ in range(120):
        time.sleep(5)
        t = call("GET", f"image-to-image/{task}")
        if t["status"] == "SUCCEEDED":
            break
        if t["status"] in ("FAILED", "CANCELED"):
            raise SystemExit(f"생성 실패: {t.get('task_error')}")
    else:
        raise SystemExit(f"시간 초과 (task {task})")
    RAW.mkdir(parents=True, exist_ok=True)
    raw = RAW / f"{name}_{age}.png"
    with urllib.request.urlopen(t["image_urls"][0], timeout=60) as r:
        raw.write_bytes(r.read())
    out = ASSETS / f"{name}_{age}.png"
    cutout(str(raw), str(out))
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) != 2 or args[0] not in ANIMAL_IMAGES.values() or args[1] not in map(str, AGES):
        raise SystemExit(__doc__)
    print(f"저장: {make(args[0], int(args[1]))}  → data/animal_files.json에서 이 항목을 지우고 python -m tools.upload_animals 실행")
