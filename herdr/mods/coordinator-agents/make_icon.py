#!/usr/bin/env python3
"""Draw a project's icon with Nano Banana through the Antigravity CLI (agy).

make_icon.py "<what it shows>" <out.png> [--like <logo.png>]

--like gives the model a picture whose shapes the icon follows, such as the project's logo.

Prints the saved path. On failure it prints one sentence to stderr and exits 1.
"""

import argparse
import glob
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib

SIZE = 160
WORKING_SIZE = 512
# How far, in pixels, a soft edge looks for the subject's own color.
EDGE = 3
TRIES = 3
SECONDS_PER_TRY = 120
# An app opened from the Dock can lack these folders in its PATH. agy's installers use them.
INSTALL_FOLDERS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")
SAVED_IMAGES = "~/.gemini/antigravity-cli/brain/*/"
STYLE = "in the glossy, softly lit 3D style of a phone emoji, rich color, smooth rounded volumes"


class IconError(Exception):
    pass


class UnusableImage(IconError):
    pass


def request(subject, name, logo):
    reference = (
        f'Pass ImagePaths ["{logo}"]. In the prompt, say that the attached picture is the exact mark to follow: keep its '
        "shapes, their number, proportions, angles and arrangement, and change only the material and lighting. "
    ) if logo else ""
    return (
        f'Have your image-generator subagent call generate_image exactly once, with ImageName "{name}" and '
        'AspectRatio "1:1". No refinement, no second image. Run no shell commands. '
        f"{reference}"
        f"Prompt for it: One custom emoji of {subject}, {STYLE}. One bold, chunky, simple shape that still reads at "
        "20 pixels. Centered, filling 90% of the frame. Flat solid BACKGROUND, none of that color in the subject, "
        "no shadow on the background, no words, no border. "
        "In place of BACKGROUND write #00FF00 green background, or #FF00FF magenta background when the subject is usually "
        "green or the description or an attached picture holds any green."
    )


def saved_image(name):
    found = glob.glob(os.path.expanduser(SAVED_IMAGES) + name + "*")
    return found[0] if found else None


def is_complete(path):
    with open(path, "rb") as f:
        data = f.read()
    return data.endswith(b"\xff\xd9") or data.endswith(b"IEND\xaeB`\x82")


def stop(agy):
    for sign in (signal.SIGTERM, signal.SIGKILL):
        if agy.poll() is not None:
            return
        try:
            os.killpg(agy.pid, sign)
            agy.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass


def find_agy():
    folders = [os.environ.get("PATH", os.defpath), *map(os.path.expanduser, INSTALL_FOLDERS)]
    found = shutil.which("agy", path=os.pathsep.join(folders))
    if not found:
        raise IconError("The Antigravity CLI (agy) is not installed.")
    return found


def ask_agy(subject, folder, logo):
    """One request. Returns the image's path, or None with what agy said."""
    name = "icon_" + uuid.uuid4().hex[:12]
    log_path = os.path.join(folder, name + ".log")
    command = [find_agy(), "--model", "gemini-4-neon-low", "--print-timeout", f"{SECONDS_PER_TRY}s", "-p", request(subject, name, logo)]
    with open(log_path, "w") as log:
        agy = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.monotonic() + SECONDS_PER_TRY
    try:
        while time.monotonic() < deadline:
            has_ended = agy.poll() is not None
            image = saved_image(name)
            if image and is_complete(image):
                return image, ""
            if has_ended:
                break
            time.sleep(0.5)
    finally:
        stop(agy)
    with open(log_path) as log:
        return None, log.read()


def draw(subject, out, folder, logo=None):
    """Asks again when the model is busy or its picture has no plain background to cut out."""
    problem = None
    for attempt in range(TRIES):
        image, said = ask_agy(subject, folder, logo)
        if image:
            try:
                return make_icon(image, out, folder)
            except UnusableImage as e:
                problem = e
        elif "503" in said or "capacity" in said:
            problem = IconError("The image model is busy. Try again in a few minutes.")
            time.sleep(5 * (attempt + 1))
        else:
            raise IconError("agy made no image. " + " ".join(said.split())[-200:])
    raise problem


def read_png(path):
    """Width, height and rows of RGB tuples from an 8-bit PNG without interlacing."""
    with open(path, "rb") as f:
        data = f.read()
    at, packed = 8, b""
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            packed += body
        at += length + 12
    channels = {2: 3, 6: 4}.get(color)
    if depth != 8 or interlace or not channels:
        raise IconError("The image came back in a format this script cannot read.")
    raw, stride = zlib.decompress(packed), width * channels
    rows, above = [], bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = above[i]
            if kind == 1:
                guess = left
            elif kind == 2:
                guess = up
            elif kind == 3:
                guess = (left + up) >> 1
            elif kind == 4:
                corner = above[i - channels] if i >= channels else 0
                p = left + up - corner
                near = (abs(p - left), abs(p - up), abs(p - corner))
                guess = (left, up, corner)[near.index(min(near))]
            else:
                guess = 0
            line[i] = (line[i] + guess) & 255
        rows.append([tuple(line[i:i + 3]) for i in range(0, stride, channels)])
        above = line
    return width, height, rows


def write_png(path, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\0" + bytes(v for pixel in row for v in pixel) for row in rows)
    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 6, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def green_in(rgb):
    return rgb[1] - max(rgb[0], rgb[2])


def magenta_in(rgb):
    return min(rgb[0], rgb[2]) - rgb[1]


def cut_out(rows):
    """Turns the background clear, and takes its color out of the soft edges."""
    corners = [rows[y][x] for y in (2, -3) for x in (2, -3)]
    is_green = green_in(corners[0]) > 0
    background_in = green_in if is_green else magenta_in
    amounts = [background_in(c) for c in corners]
    if min(amounts) < 120:
        raise UnusableImage("The image came back without a plain background. Try again.")
    full = sum(amounts) / len(amounts)

    def pixel(rgb):
        extra = max(0, background_in(rgb))
        alpha = min(1, max(0, (1 - extra / full - 0.08) / 0.84))
        r, g, b = rgb
        clean = (r, g - extra, b) if is_green else (r - extra, g, b - extra)
        return (*clean, round(alpha * 255))
    cut = [[pixel(p) for p in row] for row in rows]
    alphas = [p[3] for row in cut for p in row]
    if sum(0 < a < 255 for a in alphas) > alphas.count(255):
        raise UnusableImage("The image's background is too close to the subject's own color. Try again.")
    return with_solid_edges(cut)


def with_solid_edges(rows):
    """Gives each soft edge pixel the color of the solid pixels near it, since its own is part background."""
    height, width = len(rows), len(rows[0])

    def near(x, y):
        return [rows[j][i] for j in range(max(0, y - EDGE), min(height, y + EDGE + 1))
                for i in range(max(0, x - EDGE), min(width, x + EDGE + 1)) if rows[j][i][3] == 255]

    def pixel(x, y):
        if rows[y][x][3] in (0, 255):
            return rows[y][x]
        solid = near(x, y)
        color = [sum(p[i] for p in solid) // len(solid) for i in range(3)] if solid else rows[y][x][:3]
        return (*color, rows[y][x][3])
    return [[pixel(x, y) for x in range(width)] for y in range(height)]


def square_around_subject(rows):
    ys = [y for y, row in enumerate(rows) if any(p[3] > 40 for p in row)]
    xs = [x for x in range(len(rows[0])) if any(row[x][3] > 40 for row in rows)]
    if not ys:
        raise UnusableImage("The image came back empty. Try again.")
    side = max(ys[-1] - ys[0], xs[-1] - xs[0]) + 1
    top, left = (ys[0] + ys[-1] + 1 - side) // 2, (xs[0] + xs[-1] + 1 - side) // 2
    clear = (0, 0, 0, 0)
    height, width = len(rows), len(rows[0])
    return [[rows[y][x] if 0 <= y < height and 0 <= x < width else clear for x in range(left, left + side)] for y in range(top, top + side)]


def sips(*args):
    """Runs sips with `--out <file>` as its last two arguments. It exits 0 even when it wrote nothing."""
    done = subprocess.run(["sips", *args], capture_output=True, text=True)
    if done.returncode or not os.path.exists(args[-1]):
        raise IconError("macOS could not convert the image. " + done.stderr.strip()[-200:])


def make_icon(image, out, folder):
    small, cut, sized = (os.path.join(folder, n) for n in ("small.png", "cut.png", "sized.png"))
    sips("-s", "format", "png", "-z", str(WORKING_SIZE), str(WORKING_SIZE), image, "--out", small)
    write_png(cut, square_around_subject(cut_out(read_png(small)[2])))
    sips("-z", str(SIZE), str(SIZE), cut, "--out", sized)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    beside = out + ".new"
    shutil.copyfile(sized, beside)
    os.replace(beside, out)


def main():
    parser = argparse.ArgumentParser(description="Draw a project's icon with Nano Banana through agy.")
    parser.add_argument("subject", help="what the icon shows")
    parser.add_argument("out", help="where to save the PNG")
    parser.add_argument("--like", help="a picture whose shapes the icon follows, such as the project's logo")
    args = parser.parse_args()
    # Turns a request to stop into an exit that also stops agy.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        if not shutil.which("sips"):
            raise IconError("Drawing an icon needs macOS.")
        with tempfile.TemporaryDirectory() as folder:
            logo = None
            if args.like:
                logo = os.path.join(folder, "reference.png")
                if not os.path.exists(args.like):
                    raise IconError(f"The logo {args.like} is gone. Pick it again.")
                sips("-s", "format", "png", "-Z", "1024", args.like, "--out", logo)
            draw(" ".join(args.subject.split()), args.out, folder, logo)
    except (IconError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
