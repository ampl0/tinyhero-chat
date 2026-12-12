#!/usr/bin/env python3
"""Generate Play-style promo images + GitHub social preview from real screenshots.

Inputs : docs/screenshots/{mobile-chat,desktop-chat,desktop-connect}.png  (tools/shoot.py)
Outputs: docs/promo/promo-1.jpg, promo-2.jpg, promo-3.jpg, docs/social-preview.jpg
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
PROMO = ROOT / "docs" / "promo"
PROMO.mkdir(parents=True, exist_ok=True)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
def font(size):
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def gradient(w, h, top=(34, 20, 64), mid=(80, 52, 140), bot=(103, 80, 164)):
    small = Image.new("RGB", (1, 512))
    for y in range(512):
        t = y / 511
        if t < 0.5:
            c = tuple(int(top[i] + (mid[i] - top[i]) * t * 2) for i in range(3))
        else:
            c = tuple(int(mid[i] + (bot[i] - mid[i]) * (t - 0.5) * 2) for i in range(3))
        small.putpixel((0, y), c)
    return small.resize((w, h))

def rounded(img, radius):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.size[0], img.size[1]], radius, fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img.convert("RGBA"), (0, 0), mask)
    return out

def wrap(draw, text, fnt, width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=fnt) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines

def pill(draw, xy, text, fnt, fill, fg):
    pad_x, pad_y = 26, 12
    w = draw.textlength(text, font=fnt) + pad_x * 2
    draw.rounded_rectangle([xy[0], xy[1], xy[0] + w, xy[1] + pad_y * 2 + fnt.size], 999, fill=fill)
    draw.text((xy[0] + pad_x, xy[1] + pad_y - 2), text, font=fnt, fill=fg)
    return w

def promo(out_name, shot, kicker, headline, sub, footer, shot_w):
    W, H = 1080, 1920
    img = gradient(W, H).convert("RGBA")
    d = ImageDraw.Draw(img)
    pill(d, (64, 64), kicker.upper(), font(30), (234, 221, 255, 255), (34, 20, 64, 255))
    hf = font(84)
    y = 180
    for line in wrap(d, headline, hf, W - 128):
        d.text((64, y), line, font=hf, fill=(255, 255, 255, 255)); y += 100
    sf = font(38)
    for line in wrap(d, sub, sf, W - 128):
        d.text((64, y + 8), line, font=sf, fill=(216, 204, 245, 255)); y += 52
    shot_img = Image.open(SHOTS / shot)
    ratio = shot_w / shot_img.size[0]
    shot_img = shot_img.resize((shot_w, int(shot_img.size[1] * ratio)), Image.LANCZOS)
    shot_img = rounded(shot_img, 40)
    x = (W - shot_w) // 2
    top = y + 90
    # frame + shadow
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x - 6, top - 6, x + shot_w + 6, top + shot_img.size[1] + 6],
                                             48, outline=(255, 255, 255, 255), width=6)
    sh = Image.new("RGBA", (shot_w + 80, shot_img.size[1] + 80), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([40, 40, 40 + shot_w, 40 + shot_img.size[1]], 44, fill=(0, 0, 0, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(18)), (x - 40, top - 30))
    img.alpha_composite(shot_img, (x, top))
    # footer pill
    ff = font(34)
    txt = footer
    w = d.textlength(txt, font=ff) + 72
    d.rounded_rectangle([(W - w) // 2, H - 130, (W + w) // 2, H - 52], 999, fill=(255, 255, 255, 255))
    d.text(((W - d.textlength(txt, font=ff)) // 2, H - 118), txt, font=ff, fill=(52, 32, 92, 255))
    img.convert("RGB").save(PROMO / out_name, quality=88, optimize=True)
    print("wrote", PROMO / out_name)

def social():
    W, H = 1280, 640
    img = gradient(W, H, top=(34, 20, 64), mid=(62, 40, 120), bot=(28, 84, 96)).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([56, 56, 176, 176], 32, fill=(234, 221, 255, 255))
    d.polygon([(122, 76), (84, 128), (110, 128), (100, 160), (146, 106), (118, 106), (134, 76)], fill=(80, 52, 140, 255))
    d.text((200, 66), "TinyHero", font=font(76), fill=(255, 255, 255, 255))
    d.text((202, 158), "Chat + share any file, PC ↔ phone.", font=font(36), fill=(216, 204, 245, 255))
    d.text((202, 206), "One file. One click. Fully offline.", font=font(36), fill=(216, 204, 245, 255))
    x = 202
    for label in ("OFFLINE", "QR CONNECT", "VOICE + VIDEO CALLS", "ZERO DEPENDENCIES"):
        w = d.textlength(label, font=font(24)) + 40
        if x + w > 760:
            break
        d.rounded_rectangle([x, 280, x + w, 326], 999, outline=(234, 221, 255, 220), width=2)
        d.text((x + 20, 289), label, font=font(24), fill=(255, 255, 255, 255))
        x += w + 14
    d.text((56, 540), "No internet · No account · No install — scan the QR and go.", font=font(30),
           fill=(190, 220, 230, 255))
    shot_img = Image.open(SHOTS / "mobile-chat-top.png")
    shot_img = shot_img.resize((270, 550), Image.LANCZOS)
    shot_img = rounded(shot_img, 28)
    sh = Image.new("RGBA", (350, 630), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([40, 40, 310, 590], 32, fill=(0, 0, 0, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14)), (880, 20))
    img.alpha_composite(shot_img, (920, 45))
    img.convert("RGB").save(ROOT / "docs" / "social-preview.jpg", quality=88, optimize=True)
    print("wrote", ROOT / "docs" / "social-preview.jpg")

if __name__ == "__main__":
    promo("promo-1.jpg", "mobile-chat-top.png", "Fully offline · LAN superhero",
          "Chat between PC and phone. No internet needed.",
          "One tiny file starts the server. Scan the QR — text, photos, voice and any file sync live.",
          "One file · QR connect · Calls", 555)
    promo("promo-2.jpg", "desktop-chat.png", "Telegram-fast, local-first",
          "Your chats, synced on every device.",
          "Create chats, react, search, record voice notes — everything stays on your own network.",
          "SSE live sync · Works on hotspot & VPN", 940)
    promo("promo-3.jpg", "desktop-connect.png", "Made for weird networks",
          "Wi-Fi, hotspot, USB — or no network at all.",
          "TinyHero lists every address (even 169.254 link-local) and prints a scannable QR for each.",
          "127.0.0.1 always works", 940)
    social()
