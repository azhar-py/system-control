"""Generate assets/agent.ico and assets/control.ico (run: python tools/make_icons.py)."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets"
S = 512  # draw large, then downsample for smooth edges


def monitor(d, body, screen):
    d.rounded_rectangle((40, 70, 472, 350), 44, fill=body)
    d.rounded_rectangle((68, 98, 444, 322), 24, fill=screen)
    d.rectangle((226, 350, 286, 408), fill=body)
    d.rounded_rectangle((150, 400, 362, 444), 20, fill=body)


def agent_icon() -> Image.Image:  # blue monitor + shield-like dot: "the PC being managed"
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    monitor(d, (37, 99, 235, 255), (219, 234, 254, 255))
    d.ellipse((206, 150, 306, 250), fill=(37, 99, 235, 255))
    d.polygon([(256, 270), (206, 270), (256, 300), (306, 270)], fill=(37, 99, 235, 255))
    return img


def control_icon() -> Image.Image:  # teal monitor + mouse pointer: "the controller"
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    monitor(d, (13, 148, 136, 255), (204, 251, 241, 255))
    d.polygon([(190, 140), (190, 290), (232, 252), (262, 318), (292, 304), (262, 240), (318, 240)],
              fill=(15, 23, 42, 255), outline=(255, 255, 255, 255))
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    for name, fn in (("agent", agent_icon), ("control", control_icon)):
        img = fn()
        img.save(OUT / f"{name}.ico", sizes=sizes)
        img.resize((256, 256), Image.LANCZOS).save(OUT / f"{name}.png")
        print("wrote", OUT / f"{name}.ico")
