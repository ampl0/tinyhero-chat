#!/usr/bin/env python3
"""Render the TinyHero promo video (1080x1920 vertical, ~45 s).

Cinecode method (adapted from ampl0/cleanvoice tools/make_promo_video.py):
screenplay -> PIL scene stills -> contact-sheet check -> ffmpeg Ken-Burns
zoompan segments -> xfade chain -> voice-ducked synthesized music mix
with loudnorm.

Inputs:
  docs/screenshots/{mobile-chat-top,desktop-chat,desktop-files,desktop-connect}.png
  docs/promo-video/audio/voiceover.mp3   (tools/tts_en.py)
Outputs:
  docs/promo-video/tinyhero-promo.mp4
  docs/promo-video/contact-sheet.jpg     (QA stills grid)
  docs/promo-video/audio/music.mp3       (synthesized bed, replaceable)
Deps: pillow, numpy, segno, ffmpeg/ffprobe.  Voice: pip install edge-tts,
then run tools/tts_en.py once.

Usage:
  python3 tools/make_promo_video.py [--stills-only] [--keep-stills]
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
PROMO_DIR = ROOT / "docs" / "promo-video"
AUDIO_DIR = PROMO_DIR / "audio"
W, H = 1080, 1920
WHITE = (255, 255, 255)
SOFT = (216, 204, 245)      # primary-container-ish lavender text
ACCENT = (234, 221, 255)    # M3 primary-container
DEEP = (34, 20, 64)

_FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
_FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
_FONT_ALT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
_FONT_ALT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(size, weight=400):
    candidates = ([_FONT_BOLD, _FONT_ALT_BOLD] if weight >= 600
                  else [_FONT_REG, _FONT_ALT_REG, _FONT_BOLD])
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    sys.exit("No usable TTF found — install fonts-liberation (apt install fonts-liberation)")


def gradient(w, h, top, bottom):
    strip = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        strip.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return strip.resize((w, h)).convert("RGBA")


def decorations(img, bars=True):
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    w, h = img.size
    d.ellipse([w - 260, -180, w + 180, 260], fill=(255, 255, 255, 16))
    d.ellipse([-220, h - 320, 120, h + 20], outline=(255, 255, 255, 42), width=6)
    d.ellipse([w - 140, h - 180, w + 60, h + 20], fill=(255, 255, 255, 12))
    if bars:
        for i in range(5):
            x = 90 + i * 46
            bh = 26 + (i * 23) % 58
            d.rounded_rectangle([x, 96 - bh, x + 18, 96], radius=8, fill=(255, 255, 255, 70))
    return Image.alpha_composite(img.convert("RGBA"), ov)


def draw_text(draw, text, fnt, fill, x, y, align="center"):
    tw = draw.textlength(text, font=fnt)
    if align == "center":
        x = x - tw / 2
    elif align == "right":
        x = x - tw
    draw.text((x + 3, y + 3), text, font=fnt, fill=(0, 0, 0, 110))
    draw.text((x, y), text, font=fnt, fill=fill)
    return y + fnt.size


def wrap(draw, text, fnt, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def pill(img, cx, y, text, fnt, fill=(255, 255, 255, 38)):
    d = ImageDraw.Draw(img)
    tw = d.textlength(text, font=fnt)
    pad_x, pad_y = 30, 13
    box = [cx - tw / 2 - pad_x, y, cx + tw / 2 + pad_x, y + 2 * pad_y + fnt.size]
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle(box, radius=30, fill=fill)
    img.alpha_composite(ov)
    d = ImageDraw.Draw(img)
    d.text((cx - tw / 2, y + pad_y - 2), text, font=fnt, fill=WHITE)
    return box[3]


def _frame_shot(img, shot_path, cx, top, w, radius=52):
    shot = Image.open(shot_path).convert("RGB")
    h = int(w * shot.height / shot.width)
    shot = shot.resize((w, h), Image.LANCZOS)
    x = int(cx - w / 2)
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [x + 18, top + 28, x + w + 18, top + h + 28], radius=radius, fill=(0, 0, 0, 120))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(24)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
    img.paste(shot, (x, top), mask)
    ImageDraw.Draw(img).rounded_rectangle(
        [x, top, x + w, top + h], radius=radius, outline=(255, 255, 255, 235), width=8)
    return top + h


def phone(img, shot_path, cx, top, w=640):
    # cap height so tall phone screenshots (aspect ~2.0) keep their footer on-canvas
    probe = Image.open(shot_path)
    h = int(w * probe.height / probe.width)
    if h > 1080:
        w = int(1080 * probe.width / probe.height)
    return _frame_shot(img, shot_path, cx, top, w, radius=52)


def desktop_frame(img, shot_path, cx, top, w=940):
    return _frame_shot(img, shot_path, cx, top, w, radius=36)


def bolt(draw, cx, cy, scale, fill=WHITE):
    pts = [(104, 22), (52, 108), (86, 108), (72, 170), (138, 78), (102, 78), (124, 22)]
    scaled = [(cx + (x - 95) * scale, cy + (y - 96) * scale) for x, y in pts]
    draw.polygon(scaled, fill=fill)


def base(top=(26, 16, 54), bottom=(88, 64, 160), bars=True):
    return decorations(gradient(W, H, top, bottom), bars=bars)


def headline_block(img, kicker, lines, sub):
    y = pill(img, W // 2, 104, kicker, font(31, 700))
    y += 42
    d = ImageDraw.Draw(img)
    for line in lines:
        draw_text(d, line, font(80, 800), WHITE, W // 2, y)
        y += 98
    y += 12
    for line in wrap(d, sub, font(38, 400), 860):
        draw_text(d, line, font(38, 400), SOFT, W // 2, y)
        y += 54
    return y


# ---------------------------------------------------------------- scenes

def scene_hook():
    img = base(top=(30, 16, 14), bottom=(74, 30, 24), bars=False)
    rng = np.random.default_rng(7)
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    x = 56
    while x < W - 60:
        bh = int(rng.integers(90, 430))
        col = (232, 87, 46, 190) if rng.random() < 0.22 else (190, 205, 198, 115)
        od.rounded_rectangle([x, 1080 - bh, x + 24, 1080], radius=10, fill=col)
        x += 44
    img.alpha_composite(ov)
    pill(img, W // 2, 150, "THE SAME STRUGGLE?", font(32, 700), fill=(232, 87, 46, 210))
    d = ImageDraw.Draw(img)
    y = 300
    for line in ["Cables. Cloud uploads.", "Accounts again?"]:
        draw_text(d, line, font(84, 800), WHITE, W // 2, y)
        y += 112
    draw_text(d, "Sending one file to your phone shouldn't be a chore.", font(40, 400), SOFT, W // 2, y + 16)
    draw_text(d, "Cables that don't connect… apps that crush your photos…", font(36, 400), SOFT, W // 2, 1690)
    return img


def _row_card(img, y, text, ok=False):
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([90, y, 990, y + 190], radius=36, fill=(255, 255, 255, 18),
                         outline=(255, 255, 255, 60), width=3)
    img.alpha_composite(ov)
    d = ImageDraw.Draw(img)
    cx, cy, r = 905, y + 95, 36
    if ok:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(15, 157, 110, 255))
        d.line([cx - 17, cy, cx - 5, cy + 13, cx + 18, cy - 14], fill=WHITE, width=9, joint="curve")
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(220, 64, 46, 255))
        d.line([cx - 15, cy - 15, cx + 15, cy + 15], fill=WHITE, width=9)
        d.line([cx - 15, cy + 15, cx + 15, cy - 15], fill=WHITE, width=9)
    size = 44
    while size > 28 and d.textlength(text, font=font(size, 700)) > 700:
        size -= 2
    draw_text(d, text, font(size, 700), WHITE, 845, y + 62, align="right")


def scene_pain():
    img = base()
    y = pill(img, W // 2, 130, "EVERY DAY, EVERYWHERE", font(32, 700))
    y += 50
    d = ImageDraw.Draw(img)
    draw_text(d, "Sound familiar?", font(84, 800), WHITE, W // 2, y)
    _row_card(img, 560, "Cloud drives need an account")
    _row_card(img, 800, "Cables that never connect")
    _row_card(img, 1040, "Chat apps that crush quality")
    draw_text(d, "There's a faster, local way.", font(40, 400), SOFT, W // 2, 1400)
    return img


def scene_reveal():
    img = base(bars=False)
    d = ImageDraw.Draw(img)
    bolt(d, W // 2, 640, 1.5)
    d = ImageDraw.Draw(img)
    tw = d.textlength("TinyHero", font=font(92, 800))
    d.text(((W - tw) / 2 + 3, 833), "TinyHero", font=font(92, 800), fill=(0, 0, 0, 110))
    d.text(((W - tw) / 2, 830), "TinyHero", font=font(92, 800), fill=WHITE)
    draw_text(d, "One file. One click.", font(64, 800), WHITE, W // 2, 1000)
    draw_text(d, "Chat & files between PC and phone — fully offline", font(40, 400), SOFT, W // 2, 1120)
    return img


def shot_scene(shot, landscape, kicker, headline, sub, footer):
    img = base()
    y = headline_block(img, kicker, headline, sub)
    if landscape:
        bottom = desktop_frame(img, SHOTS / shot, W // 2, max(740, y + 70), w=980)
    else:
        bottom = phone(img, SHOTS / shot, W // 2, max(600, y + 40))
    pill(img, W // 2, bottom + 44, footer, font(30, 700), fill=(255, 255, 255, 30))
    return img


def scene_features():
    img = base()
    y = pill(img, W // 2, 130, "WHY TINYHERO?", font(32, 700))
    y += 60
    d = ImageDraw.Draw(img)
    draw_text(d, "Everything in your pocket", font(76, 800), WHITE, W // 2, y)
    rows = [
        "Fully offline — nothing leaves your network",
        "Voice notes + video calls built in",
        "Custom port, PIN lock, VPN bypass",
        "Android app — the phone is the server",
    ]
    top = 560
    for i, text in enumerate(rows):
        _row_card(img, top + i * 250, text, ok=True)
    return img


def scene_cta():
    import segno
    img = base(bars=False)
    d = ImageDraw.Draw(img)
    bolt(d, W // 2, 330, 1.3)
    d = ImageDraw.Draw(img)
    tw = d.textlength("TinyHero", font=font(80, 800))
    d.text(((W - tw) / 2, 470), "TinyHero", font=font(80, 800), fill=WHITE)
    draw_text(d, "Download TinyHero free", font(68, 800), WHITE, W // 2, 620)
    pill(img, W // 2, 760, "Free · Open source · Zero dependencies", font(34, 700), fill=(255, 255, 255, 30))
    buf = io.BytesIO()
    segno.make("https://github.com/ampl0/tinyhero-chat/releases/latest", error="m").save(
        buf, kind="png", scale=12, border=1, dark="#22005D")
    qr = Image.open(buf).convert("RGB")
    card_w, card_h, card_y = 420, 500, 980
    x0 = (W - card_w) // 2
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle([x0, card_y, x0 + card_w, card_y + card_h], radius=36, fill=(255, 255, 255, 255))
    img.alpha_composite(ov)
    qw = 300
    qr = qr.resize((qw, qw), Image.NEAREST)
    img.paste(qr, ((W - qw) // 2, card_y + 34))
    d = ImageDraw.Draw(img)
    draw_text(d, "Scan to download", font(38, 700), (34, 20, 64), W // 2, card_y + 356)
    draw_text(d, "github.com/ampl0/tinyhero-chat", font(30, 400), (73, 69, 79), W // 2, card_y + card_h + 36)
    return img


SCENES = [
    ("scene1-hook", scene_hook, 4.0),
    ("scene2-pain", scene_pain, 5.0),
    ("scene3-reveal", scene_reveal, 4.0),
    ("scene4-phone", lambda: shot_scene("mobile-chat-top.png", False, "SCAN · CHAT · DONE",
                                        ["Scan the QR.", "You're in."],
                                        "Text, photos and voice notes sync live across devices.",
                                        "No internet · No account"), 6.0),
    ("scene5-desktop", lambda: shot_scene("desktop-chat.png", True, "SAME CHAT, EVERYWHERE",
                                          ["Your chats,", "on every screen."],
                                          "Create chats, react, search — PC and phone stay in sync.",
                                          "Live sync · Typing · Reactions"), 6.0),
    ("scene6-files", lambda: shot_scene("desktop-files.png", True, "EVERY FILE. BOTH WAYS.",
                                        ["Drag it. Drop it.", "Done."],
                                        "Photos, videos, voice — any file, full quality.",
                                        "Built-in file manager"), 6.0),
    ("scene7-connect", lambda: shot_scene("desktop-connect.png", True, "WEIRD NETWORKS?",
                                          ["Hotspot. USB. VPN.", "It just works."],
                                          "A QR for every address — even with no network at all.",
                                          "127.0.0.1 always works · Port 4444 OK"), 5.0),
    ("scene8-features", scene_features, 5.0),
    ("scene9-cta", scene_cta, 4.5),
]


# ---------------------------------------------------------------- music

def synth_music(duration, out_path):
    """Deterministic uplifting bed: Am–F–C–G pads, soft kick/hats/bass,
    gentle pluck melody. (Same recipe family as cleanvoice's synth bed;
    replace audio/music.mp3 + PROMO_USE_SUPPLIED_MUSIC=1 to re-render
    with a supplied track of the same length.)"""
    sr = 44100
    n = int(duration * sr)
    t = np.arange(n) / sr
    out = np.zeros((n, 2))
    chords = [
        (110.00, [220.00, 261.63, 329.63]),
        (87.31, [174.61, 220.00, 261.63]),
        (98.00, [196.00, 261.63, 329.63]),
        (110.00, [220.00, 329.63, 392.00]),
    ]
    bar = 60 / 105 * 4
    rng = np.random.default_rng(11)
    for start in np.arange(0, duration, bar * 2):
        ci = int(start // (bar * 2)) % len(chords)
        root, freqs = chords[ci]
        seg_len = int(min(bar * 2, duration - start) * sr)
        if seg_len <= 0:
            break
        tt = np.arange(seg_len) / sr
        env = np.minimum(1, tt / 0.6) * np.minimum(1, (seg_len / sr - tt) / 0.8 + 0.15)
        pad = sum(np.sin(2 * np.pi * f * tt + rng.random() * 0.02) for f in freqs) / len(freqs)
        pad += 0.5 * np.sin(2 * np.pi * root * tt)
        out[int(start * sr):int(start * sr) + seg_len] += (pad * env * 0.20)[:, None]
        for beat in range(8):
            bt = start + beat * (bar / 4)
            if bt >= duration:
                break
            if rng.random() < 0.3:
                continue
            f = float(rng.choice(freqs)) * (2 if rng.random() < 0.35 else 1)
            idx = int(bt * sr)
            ln = int(0.5 * sr)
            if idx + ln > n:
                ln = n - idx
            tt2 = np.arange(ln) / sr
            note = (np.sin(2 * np.pi * f * tt2) + 0.35 * np.sin(4 * np.pi * f * tt2)) * np.exp(-tt2 * 6) * 0.13
            out[idx:idx + ln] += note[:, None]
    for bt in np.arange(0, duration, bar / 4):
        idx = int(bt * sr)
        ln = int(0.14 * sr)
        if idx + ln <= n:
            tt = np.arange(ln) / sr
            freq = 48 + 110 * np.exp(-tt * 30)
            kick = np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-tt * 22) * 0.30
            out[idx:idx + ln] += kick[:, None]
        root = chords[int(bt // (bar * 2)) % len(chords)][0]
        ln2 = int(0.5 * sr)
        if idx + ln2 <= n:
            tt = np.arange(ln2) / sr
            bass = np.sin(2 * np.pi * root * tt) * np.exp(-tt * 3) * 0.16
            out[idx:idx + ln2] += bass[:, None]
        hat_idx = int((bt + bar / 8) * sr)
        ln3 = int(0.05 * sr)
        if hat_idx + ln3 <= n:
            noise = rng.standard_normal(ln3)
            hat = np.diff(np.concatenate([[0], noise])) * np.exp(-np.arange(ln3) / sr * 90) * 0.05
            out[hat_idx:hat_idx + ln3] += hat[:, None]
    fade_in = int(1.0 * sr)
    fade_out = int(2.0 * sr)
    out[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    out[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    peak = np.max(np.abs(out)) or 1
    out *= 0.55 / peak
    pcm = (np.clip(out, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_path


# ---------------------------------------------------------------- render

def probe_duration(path):
    if str(path).endswith(".wav"):
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / w.getframerate()
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], text=True)
    return float(out.strip())


def run(cmd):
    print("+", " ".join(cmd[:8]), "…")
    subprocess.run(cmd, check=True)


def make_contact_sheet(stills, names):
    thumb_w, label_h, cols = 360, 34, 3
    thumb_h = int(thumb_w * H / W)
    rows = (len(names) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w, rows * (thumb_h + label_h)), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    for i, (name, still) in enumerate(zip(names, stills)):
        x, y = (i % cols) * thumb_w, (i // cols) * (thumb_h + label_h)
        sheet.paste(still.resize((thumb_w, thumb_h), Image.LANCZOS), (x, y))
        d.text((x + 10, y + thumb_h + 8), name, font=font(19, 700), fill=(255, 255, 255))
    out = PROMO_DIR / "contact-sheet.jpg"
    sheet.save(out, quality=86)
    print("contact sheet:", out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default=str(AUDIO_DIR / "voiceover.mp3"))
    ap.add_argument("--out", default=str(PROMO_DIR / "tinyhero-promo.mp4"))
    ap.add_argument("--keep-stills", action="store_true")
    ap.add_argument("--stills-only", action="store_true", help="render stills + contact sheet, skip ffmpeg")
    args = ap.parse_args()

    voice = Path(args.voice)
    if not voice.is_file():
        sys.exit(f"voiceover not found ({voice}); run tools/tts_en.py first")
    voice_dur = probe_duration(voice)
    total = voice_dur + 2.5
    fade = 0.6
    n = len(SCENES)
    weights = [w for _, _, w in SCENES]
    seg_total = total + fade * (n - 1)
    durs = [w / sum(weights) * seg_total for w in weights]
    print(f"voice {voice_dur:.1f}s, target total {total:.1f}s, segments:", [round(d, 1) for d in durs])

    work = Path("/tmp") / "tinyhero-promo-work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    stills = work / "stills"
    stills.mkdir()

    still_paths, still_images = [], []
    for name, render, _ in SCENES:
        img = render().convert("RGB")
        still = stills / f"{name}.png"
        img.save(still)
        still_paths.append(still)
        still_images.append(img)
    make_contact_sheet(still_images, [name for name, _, _ in SCENES])
    if args.stills_only:
        print("stills-only: inspected contact sheet, skipping render")
        return

    seg_files = []
    for i, ((name, _render, _), dur, still) in enumerate(zip(SCENES, durs, still_paths)):
        frames = max(1, int(round(dur * 30)))
        zoom_in = (i % 2 == 0)
        zexpr = (f"1+0.10*on/{frames}" if zoom_in
                 else f"max(1.10-0.10*on/{frames},1.0)")
        seg = work / f"seg{i:02d}.mp4"
        vf = (f"scale=2160:3840:flags=lanczos,"
              f"zoompan=z='{zexpr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30")
        if i == 0:
            vf += ",fade=t=in:st=0:d=0.4"
        if i == n - 1:
            vf += f",fade=t=out:st={dur - 0.6:.2f}:d=0.6"
        vf += ",format=yuv420p"
        run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(still),
             "-vf", vf, "-t", f"{dur:.3f}", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "20", str(seg)])
        seg_files.append(seg)

    inputs = []
    for seg in seg_files:
        inputs += ["-i", str(seg)]
    fc = []
    cur = "0"
    for i in range(n - 1):
        offset = sum(durs[:i + 1]) - fade * (i + 1)
        nxt = f"v{i + 1}" if i < n - 2 else "vout"
        fc.append(f"[{cur}][{i + 1}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[{nxt}]")
        cur = nxt
    filter_complex = ";".join(fc)

    supplied_music = AUDIO_DIR / "music.mp3"
    if supplied_music.is_file() and os.environ.get("PROMO_USE_SUPPLIED_MUSIC") == "1":
        music_path = supplied_music
    else:
        music_path = synth_music(total, work / "music-bed.wav")
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-y", "-v", "error", "-i", str(music_path),
             "-codec:a", "libmp3lame", "-q:a", "3", str(AUDIO_DIR / "music.mp3")])

    v_in = n
    a_voice = n + 1
    audio_fc = (
        f"[{v_in}:a]aresample=44100,apad,atrim=0:{total:.3f},asplit=2[voiceMix][voiceSC];"
        f"[{a_voice}:a]aresample=44100,atrim=0:{total:.3f}[music];"
        f"[music][voiceSC]sidechaincompress=threshold=0.02:ratio=8:attack=80:release=300:makeup=1[duck];"
        f"[voiceMix][duck]amix=inputs=2:duration=first:weights=1 0.9:normalize=0,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st={total - 1.5:.3f}:d=1.5[aout]"
    )
    full_fc = filter_complex + ";" + audio_fc
    out_path = Path(args.out)
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-i", str(voice), "-stream_loop", "-1", "-i", str(music_path),
         "-filter_complex", full_fc,
         "-map", "[vout]", "-map", "[aout]",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
         "-pix_fmt", "yuv420p", "-r", "30",
         "-c:a", "aac", "-b:a", "160k",
         "-t", f"{total:.3f}", "-movflags", "+faststart", str(out_path)])
    print("wrote", out_path, f"({out_path.stat().st_size // 1024} KB)")
    if args.keep_stills:
        dest = PROMO_DIR / "stills"
        shutil.copytree(stills, dest, dirs_exist_ok=True)
        print("stills copied to", dest)


if __name__ == "__main__":
    main()
