"""단색(마젠타) 배경 그림에서 배경만 오려 내 투명 PNG(256px)로 저장한다.

Meshy의 배경 제거는 흰 배·테두리를 구멍으로 처리해 다크 모드에서 깨지므로, 단색 배경으로 만들게 한 뒤
네 모서리에서 flood fill 로 '바깥 배경'만 지운다(캐릭터 안쪽은 그대로).
사용: python -m tools.cutout 입력.png 출력.png   (Pillow 필요 — 프로젝트 의존성이 아니라 이미지 제작용)
"""
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SIZE = 256


def cutout(src: str, dst: str, thresh: int = 90) -> None:
    im = Image.open(src).convert("RGB").resize((SIZE * 2, SIZE * 2), Image.LANCZOS)
    mark = (1, 2, 3)  # 바깥 배경 표시용 값(실제 그림에 없을 법한 색)
    for corner in [(0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)]:
        if im.getpixel(corner) != mark:
            ImageDraw.floodfill(im, corner, mark, thresh=thresh)
    # 바깥 = mark, 나머지 = 캐릭터. 가장자리를 살짝 부드럽게 한 알파
    outside = im.point(lambda v: 255 if v in mark else 0).convert("L") if False else None
    r, g, b = im.split()
    outside = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v == 1 else 0),
                                                      g.point(lambda v: 255 if v == 2 else 0)),
                                  b.point(lambda v: 255 if v == 3 else 0))
    # 캐릭터에 둘러싸여 flood fill이 못 닿은 배경 틈(날개 사이 등)의 순수 마젠타도 지운다
    orig = Image.open(src).convert("RGB").resize(im.size, Image.LANCZOS)
    r0, g0, b0 = orig.split()
    pocket = ImageChops.multiply(ImageChops.multiply(r0.point(lambda v: 255 if v > 200 else 0), g0.point(lambda v: 255 if v < 100 else 0)),
                                 b0.point(lambda v: 255 if v > 200 else 0)).filter(ImageFilter.MaxFilter(3))
    alpha = ImageChops.subtract(ImageChops.invert(outside), pocket).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    out = Image.open(src).convert("RGBA").resize(im.size, Image.LANCZOS)
    out.putalpha(alpha)
    # 가장자리 몇 픽셀 안쪽에 남은 마젠타 번짐은 흰 테두리색으로 바꾼다(그림 속 분홍색은 건드리지 않음)
    band = ImageChops.subtract(alpha, alpha.filter(ImageFilter.MinFilter(13)))
    px, bp = out.load(), band.load()
    for y in range(out.height):
        for x in range(out.width):
            if bp[x, y] > 30:
                r, g, b, a = px[x, y]
                if r - g > 45 and b - g > 45:
                    px[x, y] = (255, 255, 255, a)
    out.resize((SIZE, SIZE), Image.LANCZOS).save(dst)


if __name__ == "__main__":
    cutout(sys.argv[1], sys.argv[2])
