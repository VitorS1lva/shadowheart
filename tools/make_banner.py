"""Gera assets/rentry_header.png: banner do topo da pagina do rentry (ninja + nome)."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1200, 300
FONTS = ["C:/Windows/Fonts/seguibl.ttf", "C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/arialbd.ttf"]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def main() -> None:
    # fundo: gradiente escuro com um brilho vinho atras do ninja
    bg = Image.new("RGB", (W, H))
    px = bg.load()
    for x in range(W):
        for y in range(H):
            t = x / W
            px[x, y] = (int(18 + 10 * (1 - t)), int(12 + 4 * (1 - t)), int(20 + 12 * t))
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((40, 10, 320, 290), fill=150)
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    bg.paste((140, 20, 60), (0, 0), glow)

    ninja = Image.open(ROOT / "assets" / "ninja_white.png").convert("RGBA")
    ninja = ninja.resize((250, 250), Image.LANCZOS)
    bg.paste(ninja, (55, 25), ninja)

    draw = ImageDraw.Draw(bg)
    x0 = 345
    size = 118
    while size > 40 and draw.textlength("SHADOWHEART", font=_font(size)) > W - x0 - 50:
        size -= 2  # encolhe ate caber
    title = _font(size)
    y0 = 150 - size
    # texto com degrade vermelho -> vinho, como no console
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).text((x0, y0), "SHADOWHEART", font=title, fill=255)
    grad = Image.new("RGB", (W, H))
    gp = grad.load()
    for y in range(H):
        t = min(1.0, max(0.0, (y - y0) / 140))
        col = (int(255 - 120 * t), int(60 - 45 * t), int(90 - 20 * t))
        for x in range(W):
            gp[x, y] = col
    bg.paste(grad, (0, 0), mask)
    draw.text((x0 + 6, 205), "print da tela  •  IA local com visão  •  respostas na hora",
              font=_font(30), fill=(200, 200, 210))
    draw.line((x0 + 6, 192, W - 60, 192), fill=(90, 30, 55), width=3)

    out = ROOT / "assets" / "rentry_header.png"
    bg.save(out, optimize=True)
    print("banner gerado em", out)


if __name__ == "__main__":
    sys.exit(main())
