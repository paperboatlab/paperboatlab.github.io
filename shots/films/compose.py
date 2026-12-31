"""The film from what record.mjs wrote down: close-ups cut out, the pointer drawn, the end faded into the beginning.

compose.py <spec.json> with {"parts": [folder, ...], "size": [w, h], "mp4": file, "webp": file, "max_kb": n}
Each folder holds screenshots and a timeline.json. Several parts make one film, each faded into the next.
"""
import json
import math
import os
import subprocess
import sys
import tempfile
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

spec = json.load(open(sys.argv[1]))
FFMPEG = spec["ffmpeg"]
W, H = spec["size"]
FADE = 15  # frames of the loop's and the parts' cross-fade


@lru_cache(maxsize=4)
def load(path):
    return Image.open(path).convert("RGB")


@lru_cache(maxsize=4)
def ghost_image(path):
    return Image.open(path).convert("RGBA")


def arrow(size):
    """A pointer `size` pixels high, drawn large and shrunk so its edges are smooth."""
    big = size * 8
    k = big / 28
    img = Image.new("RGBA", (int(24 * k), int(30 * k)), (0, 0, 0, 0))
    shape = [(2, 2), (2, 22), (7, 17.4), (10.4, 25.2), (14, 23.6), (10.6, 16), (17.6, 16)]
    pts = [(x * k + 1 * k, y * k + 1 * k) for x, y in shape]
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(x + 0.5 * k, y + 1.2 * k) for x, y in pts], fill=(0, 0, 0, 70))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(k)))
    d = ImageDraw.Draw(img)
    d.polygon(pts, fill=(17, 17, 17, 255))
    d.line(pts + pts[:2], fill=(255, 255, 255, 255), width=round(1.7 * k), joint="curve")
    out = img.resize((round(img.width / 8), round(img.height / 8)), Image.LANCZOS)
    return out, (round(3 * k / 8), round(3 * k / 8))  # where its tip is


ARROW, TIP = arrow(round(24 * W / 1056))


def trail(img, points, accent):
    """A short tapering streak behind a pointer that moves fast, in the app's colour."""
    if len(points) < 2:
        return
    far = math.dist(points[0], points[-1])
    if far < 30 * W / 1056:
        return
    ss = 2
    layer = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rgb = tuple(int(accent[i:i + 2], 16) for i in (1, 3, 5))
    # from the oldest point to the newest, ever wider and stronger
    path = [points[0]]
    for a, b in zip(points, points[1:]):
        path += [(a[0] + (b[0] - a[0]) * t / 8, a[1] + (b[1] - a[1]) * t / 8) for t in range(1, 9)]
    n = len(path)
    for i, (a, b) in enumerate(zip(path, path[1:])):
        f = (i + 1) / n
        d.line([(a[0] * ss, a[1] * ss), (b[0] * ss, b[1] * ss)], fill=rgb + (round(150 * f * f),),
               width=max(1, round(7 * f * ss * W / 1056)))
    img.paste(Image.alpha_composite(img.convert("RGBA"), layer.resize((W, H), Image.LANCZOS)).convert("RGB"))


def render(folder, meta, frames, i):
    f = frames[i]
    scale = meta["scale"]
    cx, cy, cw, ch = f["cam"]
    img = load(os.path.join(folder, f["png"])).resize((W, H), Image.LANCZOS, reducing_gap=3.0,
                                                      box=(cx * scale, cy * scale, (cx + cw) * scale, (cy + ch) * scale))
    k = W / cw  # film pixels per CSS pixel of the page

    def on_film(p):
        return ((p[0] - cx) * k, (p[1] - cy) * k)

    ghost = f.get("ghost")
    if ghost and f["pointer"]:
        g = ghost_image(os.path.join(folder, ghost["png"]))
        gw = ghost["width"] * k
        g = g.resize((round(gw), round(g.height * gw / g.width)), Image.LANCZOS)
        g.putalpha(g.getchannel("A").point(lambda a: a * 0.88))
        x, y = on_film((f["pointer"][0] + ghost["at"][0], f["pointer"][1] + ghost["at"][1]))
        x, y = round(x), round(y)
        shadow = Image.new("RGBA", (g.width + 40, g.height + 40), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((20, 24, g.width + 20, g.height + 24), radius=10, fill=(0, 0, 0, 75))
        shadow = shadow.filter(ImageFilter.GaussianBlur(8))
        base = img.convert("RGBA")
        base.alpha_composite(shadow, (max(0, x - 20), max(0, y - 20)))
        base.alpha_composite(g, (max(0, x), max(0, y)))
        img = base.convert("RGB")
    if f["pointer"]:
        points = [on_film(frames[j]["pointer"]) for j in range(i, max(-1, i - 4), -1) if frames[j]["pointer"]]
        trail(img, points[::-1], meta["accent"])
        x, y = on_film(f["pointer"])
        img.paste(ARROW, (round(x) - TIP[0], round(y) - TIP[1]), ARROW)
    return img


def film():
    """Every frame of the film in turn, as an image."""
    parts = []
    for folder in spec["parts"]:
        meta = json.load(open(os.path.join(folder, "timeline.json")))
        parts.append((folder, meta, meta["frames"]))
    opening = render(*parts[0], 0)
    for p, (folder, meta, frames) in enumerate(parts):
        following = render(*parts[p + 1], 0) if p + 1 < len(parts) else opening
        # the next part has its first frames faded in already
        for i in range(FADE if p else 0, len(frames)):
            yield render(folder, meta, frames, i)
        last = render(folder, meta, frames, len(frames) - 1)
        for j in range(1, FADE + 1):
            a = j / (FADE + 1) if p + 1 == len(parts) else j / FADE
            yield Image.blend(last, following, a * a * (3 - 2 * a))


def ffmpeg(*args, **kw):
    return subprocess.Popen([FFMPEG, "-v", "error", "-y", *args], **kw)


with tempfile.TemporaryDirectory(dir="/var/tmp") as work:
    master = os.path.join(work, "master.mkv")
    pipe = ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
                  "-c:v", "libx264rgb", "-preset", "ultrafast", "-qp", "0", master, stdin=subprocess.PIPE)
    count = 0
    for image in film():
        if count == 0:
            image.save(spec["webp"], "WEBP", quality=82, method=6)
        pipe.stdin.write(image.tobytes())
        count += 1
    pipe.stdin.close()
    if pipe.wait():
        sys.exit("ffmpeg failed")
    # the best quality that stays under the weight
    for crf in (20, 22, 24, 26, 28, 30, 32):
        out = os.path.join(work, "out.mp4")
        if ffmpeg("-i", master, "-an",
                  "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                         "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1",
                  "-c:v", "libx264", "-preset", "veryslow", "-crf", str(crf),
                  "-movflags", "+faststart", out).wait():
            sys.exit("ffmpeg failed")
        if os.path.getsize(out) <= spec["max_kb"] * 1000:
            break
    with open(out, "rb") as src, open(spec["mp4"], "wb") as dst:
        dst.write(src.read())
print(f"  {os.path.basename(spec['mp4'])}: {count} frames, {count / 30:.2f} s, crf {crf}, "
      f"{os.path.getsize(spec['mp4']) // 1000} KB")
