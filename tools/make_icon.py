"""Gera o icone branco do ninja (PNG + ICO) a partir da imagem original preta."""
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "ninja_source.png"


def main() -> None:
    gray = ImageOps.grayscale(Image.open(SRC))
    # Preto vira opaco, branco vira transparente.
    alpha = ImageOps.invert(gray).point(lambda v: 0 if v < 40 else min(255, int(v * 1.15)))
    bbox = alpha.getbbox()
    alpha = alpha.crop(bbox)

    side = max(alpha.size)
    pad = int(side * 0.04)
    canvas = side + pad * 2
    mask = Image.new("L", (canvas, canvas), 0)
    mask.paste(alpha, ((canvas - alpha.width) // 2, (canvas - alpha.height) // 2))

    icon = Image.new("RGBA", (canvas, canvas), (255, 255, 255, 0))
    icon.putalpha(mask)
    icon = icon.resize((256, 256), Image.LANCZOS)

    icon.save(ROOT / "assets" / "ninja_white.png")

    # Versao carmesim em alta resolucao para o README (aparece no tema claro e no escuro).
    logo = Image.new("RGBA", (canvas, canvas), (214, 40, 86, 0))
    logo.putalpha(mask)
    logo.resize((512, 512), Image.LANCZOS).save(ROOT / "assets" / "ninja.png")
    icon.save(
        ROOT / "assets" / "ninja_white.ico",
        sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("icone gerado em", ROOT / "assets")


if __name__ == "__main__":
    sys.exit(main())
