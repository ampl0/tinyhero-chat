#!/usr/bin/env python3
"""Generate the TinyHero promo voiceover (English) with edge-tts.

Adapted from cleanvoice's tools/tts_fa.py role in the cinecode pipeline:
voiceover.mp3 + transcript (.txt/.srt) consumed by tools/make_promo_video.py.

Usage: pip install edge-tts && python3 tools/tts_en.py [--voice en-US-ChristopherNeural]
Output: docs/promo-video/audio/voiceover.mp3 (+ .srt/.txt transcript)
"""
import argparse
import asyncio
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "docs" / "promo-video" / "audio"

TEXT = (
    "Send a file from your PC to your phone. Again. "
    "With cables, cloud uploads, and accounts. TinyHero ends the struggle. "
    "One tiny file starts a private server on your own network. "
    "Scan the QR code, and you're chatting: text, photos, voice notes, and any file, "
    "synced live between phone and computer. Even with zero internet. "
    "Even on a hotspot, a USB cable, or a VPN. "
    "Set your own port, lock it with a PIN, and call right from the chat. "
    "Free, open source — and the phone itself can be the server. Download TinyHero today."
)


def srt_time(offset_100ns):
    ms = int(offset_100ns // 10000)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


async def main(voice):
    AUDIO.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(TEXT, voice)
    words = []  # (offset_100ns, duration_100ns, text)
    with open(AUDIO / "voiceover.mp3", "wb") as fh:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                words.append((chunk["offset"], chunk["duration"], chunk["text"]))
    # group words into cues (~7 words or >800 ms gap)
    cues, cur, cur_start, cur_end = [], [], None, None
    for off, dur, text in words:
        if cur and (len(cur) >= 7 or (off - cur_end) > 8000000):
            cues.append((cur_start, cur_end, " ".join(cur)))
            cur = []
        if not cur:
            cur_start = off
        cur.append(text)
        cur_end = off + dur
    if cur:
        cues.append((cur_start, cur_end, " ".join(cur)))
    with open(AUDIO / "voiceover.srt", "w", encoding="utf-8") as fh:
        for i, (a, b, text) in enumerate(cues, 1):
            fh.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n\n")
    (AUDIO / "voiceover.txt").write_text(TEXT + "\n", encoding="utf-8")
    print(f"wrote {AUDIO / 'voiceover.mp3'} ({(AUDIO / 'voiceover.mp3').stat().st_size // 1024} KB), {len(cues)} subtitle cues")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default="en-US-ChristopherNeural")
    args = ap.parse_args()
    asyncio.run(main(args.voice))
