"""Frames taken at twice the size in, one WebP out: a still, or a moving picture that loops.

encode.py <spec.json> with {"frames": [{"file": png, "ms": n}], "out": webp, "size": [w, h]}
"""
import json
import os
import sys

from PIL import Image

STILL_KB = 200  # a still picture stays about as heavy as the ones before it
MOVING_KB = 2000

spec = json.load(open(sys.argv[1]))
size, out, frames = tuple(spec["size"]), spec["out"], spec["frames"]


def load(f):
    return Image.open(f["file"]).convert("RGB").resize(size, Image.LANCZOS)


images = [load(f) for f in frames]
if len(images) == 1:
    images[0].save(out, "WEBP", lossless=True, method=6)
    for quality in (92, 86, 80, 74):
        if os.path.getsize(out) <= STILL_KB * 1000:
            break
        images[0].save(out, "WEBP", quality=quality, method=6)
else:
    # equal neighbours are one frame that stays longer
    kept, times = [images[0]], [frames[0]["ms"]]
    for image, f in zip(images[1:], frames[1:]):
        if image.tobytes() == kept[-1].tobytes():
            times[-1] += f["ms"]
        else:
            kept.append(image)
            times.append(f["ms"])
    for quality in (88, 82, 76, 70, 62):
        kept[0].save(out, "WEBP", save_all=True, append_images=kept[1:], duration=times, loop=0,
                     quality=quality, method=4, minimize_size=True)
        if os.path.getsize(out) <= MOVING_KB * 1000:
            break
    print(f"  {len(kept)} frames, {sum(times) / 1000:.2f} s")
print(f"  {os.path.basename(out)} {os.path.getsize(out) // 1000} KB")
