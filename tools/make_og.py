#!/usr/bin/env python3
"""🎁 우리 동네 숨은 지원금·복지 찾기 — og-image.png (1200×630) 생성."""
from __future__ import annotations

import pathlib
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "public" / "og-image.png"
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"
BOLD = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Bold.ttf"
if not pathlib.Path(BOLD).exists():
    BOLD = FONT


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(BOLD if bold else FONT, size)


def main() -> None:
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), "#0f6b55")
    d = ImageDraw.Draw(img)
    c0, c1, c2 = (0x07, 0x3d, 0x30), (0x0f, 0x6b, 0x55), (0xe8, 0x87, 0x1e)
    for y in range(H):
        for x in range(0, W, 8):
            tx = (x / W) * 0.66 + (y / H) * 0.34
            if tx < 0.62:
                k = tx / 0.62
                r = int(c0[0] + (c1[0] - c0[0]) * k)
                g = int(c0[1] + (c1[1] - c0[1]) * k)
                b = int(c0[2] + (c1[2] - c0[2]) * k)
            else:
                k = (tx - 0.62) / 0.38
                r = int(c1[0] + (c2[0] - c1[0]) * k * 0.85)
                g = int(c1[1] + (c2[1] - c1[1]) * k * 0.85)
                b = int(c1[2] + (c2[2] - c1[2]) * k * 0.85)
            d.rectangle([x, y, x + 8, y], fill=(r, g, b))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.ellipse([W - 330, -190, W + 170, 310], fill=(255, 255, 255, 22))
    od.ellipse([-190, H - 250, 250, H + 160], fill=(255, 255, 255, 16))
    # 오른쪽 결과 카드 패널
    od.rounded_rectangle([600, 84, 1142, 548], radius=34, fill=(255, 255, 255, 240))
    od.rounded_rectangle([630, 112, 1112, 206], radius=18, fill=(0xE2, 0xF3, 0xEC, 255))
    # 두 번째 카드(작게)
    od.rounded_rectangle([630, 360, 1112, 430], radius=18, fill=(0xFF, 0xF2, 0xDF, 255))
    od.rounded_rectangle([630, 442, 1112, 512], radius=18, fill=(0xF6, 0xFA, 0xF7, 255))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    d = ImageDraw.Draw(img)

    # 왼쪽 타이틀
    d.text((60, 60), "무료 지원금·복지 매칭 · welfare.1yeol.com", font=font(25), fill="#bfeadb")
    d.text((56, 112), "우리 동네", font=font(72, True), fill="#ffffff")
    d.text((56, 196), "숨은 지원금·복지", font=font(72, True), fill="#ffe0a3")
    d.text((60, 300), "나이 · 지역 · 가구형태 · 직업", font=font(32, True), fill="#ffffff")
    d.text((60, 350), "4가지만 고르면 지금 신청 가능한 지원금을", font=font(27), fill="#d8f4e8")
    d.text((60, 392), "한 번에 찾아 드려요.", font=font(27), fill="#d8f4e8")

    chips = ["1만여 개 공공서비스", "마감 D-day", "온라인 신청 바로가기"]
    x = 60
    for c in chips:
        tw = d.textlength(c, font=font(21))
        d.rounded_rectangle([x, 462, x + tw + 36, 510], radius=24, fill=(255, 255, 255))
        d.text((x + 18, 472), c, font=font(21), fill="#0f6b55")
        x += tw + 46

    d.text((60, 560), "welfare.1yeol.com", font=font(30, True), fill="#ffe0a3")

    # 오른쪽 카드 (매칭 결과 목업)
    d.text((654, 128), "내 조건에 맞는 지원금", font=font(22), fill="#0a4d3d")
    d.text((654, 158), "서울 강남구 · 만 28세 · 1인 · 청년 · 직장인", font=font(16), fill="#46605a")
    d.text((654, 226), "서울시 청년 월세 지원", font=font(27, True), fill="#12302a")
    d.rounded_rectangle([980, 222, 1090, 262], radius=12, fill="#cf3d3d")
    d.text((1035, 242), "마감 D-7", font=font(18, True), fill="#ffffff", anchor="mm")
    d.text((654, 270), "서울특별시 · 주거·자립", font=font(18), fill="#7a908a")
    d.text((654, 302), "월세 부담을 덜어주는 청년 주거비 지원", font=font(19), fill="#46605a")
    d.text((654, 330), "1인 가구   청년   온라인 신청", font=font(16), fill="#0f6b55")
    d.text((654, 380), "근로·자녀장려금", font=font(23, True), fill="#7a4a00")
    d.text((654, 412), "국세청 · 상시신청", font=font(16), fill="#8a5a00")
    d.text((654, 460), "청년내일저축계좌", font=font(21, True), fill="#12302a")
    d.text((654, 488), "보건복지부 · 만 15~39세", font=font(15), fill="#7a908a")

    img.save(OUT, "PNG", optimize=True)
    print("wrote", OUT.relative_to(ROOT), img.size)


if __name__ == "__main__":
    main()
