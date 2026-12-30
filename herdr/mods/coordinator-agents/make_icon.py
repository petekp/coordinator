#!/usr/bin/env python3
"""Draw a project's icon from a description of what it shows.

make_icon.py [--with=agy,codex,claude] [--like=<logo>] -- "<what it shows>" <out.png>

--with names the programs that may be used. Nano Banana through the Antigravity CLI (agy) draws first, then Codex's image
tool. When neither can, one of the programs writes the icon as SVG code.
--like gives them a picture whose shapes the icon follows, such as the project's logo.

Prints the saved path. On failure it prints one sentence to stderr and exits 1.
"""

import argparse
import glob
import os
import shutil
import signal
import struct
import sys
import tempfile
import time
import uuid
import zlib

import icon_svg
from icon_programs import (AGY_ALONE, AGY_CONVERSATIONS, NAMES, IconError, agy_agent, agy_result, agy_settings, allow_pictures, ask,
                           draw_with_codex, end_of, find_agy, forget_conversation, run, sips, without_mentions)

SIZE = 160
WORKING_SIZE = 512
# How far, in pixels, a soft edge looks for the subject's own color.
EDGE = 3
# The most opacity, of 255, that still counts as clear.
FAINT = 16
TRIES = 3
SECONDS_PER_TRY = 120
# Together under the 10 minutes that the projects list gives this script.
AGY_SECONDS, CODEX_SECONDS, SVG_SECONDS = 270, 150, 140
# The ones that write the best SVG code come first.
SVG_WRITERS = ("claude", "codex", "agy")
SEES_PICTURES = ("claude", "codex")
STYLE = "in the glossy, softly lit 3D style of a phone emoji, rich color, smooth rounded volumes"
SHAPE = "One bold, chunky, simple shape that still reads at 20 pixels. Centered, filling 90% of the frame."
KEEP_THE_MARK = ("the attached picture is the exact mark to follow: keep its shapes, their number, proportions, angles and arrangement, "
                 "and change only the material and lighting.")


class UnusableImage(IconError):
    pass


def request(subject, name, logo):
    reference = f'Pass ImagePaths ["{logo}"]. In the prompt, say that {KEEP_THE_MARK} ' if logo else ""
    return (
        f'Call generate_image exactly once, with ImageName "{name}" and AspectRatio "1:1". No refinement, no second image. '
        f"{reference}"
        f"Prompt for it: One custom emoji of {subject}, {STYLE}. {SHAPE} Flat solid BACKGROUND, none of that color in the "
        "subject, no shadow on the background, no words, no border. "
        "In place of BACKGROUND write #00FF00 green background, or #FF00FF magenta background when the subject is usually "
        "green or the description or an attached picture holds any green."
    )


def saved_image(name):
    found = glob.glob(os.path.join(os.path.expanduser(AGY_CONVERSATIONS), "*", name + "*"))
    return found[0] if found else None


def is_complete(path):
    with open(path, "rb") as f:
        data = f.read()
    return data.endswith(b"\xff\xd9") or data.endswith(b"IEND\xaeB`\x82")


def ask_agy(subject, folder, logo, seconds=SECONDS_PER_TRY):
    """One request. Returns the path of the image in `folder`, or None with what agy said."""
    name = "icon_" + uuid.uuid4().hex[:12]
    agy = find_agy()
    allow_pictures(folder, [logo] if logo else [])
    agent = agy_agent(folder, "icon-artist", "You draw one icon with generate_image.", ["generate_image"])
    command = [agy, AGY_ALONE, *agent, "--model", "gemini-4-neon-low", "--settings", agy_settings(), "--print-timeout", f"{seconds}s",
               "--output-format", "stream-json", "-p", request(subject, name, logo)]

    def finished_image():
        image = saved_image(name)
        return image if image and is_complete(image) else None
    printed = run(command, folder, seconds, is_done=finished_image)
    image = finished_image()
    drawn = shutil.copy(image, folder) if image else None
    forget_conversation(agy, printed, folder)
    return (drawn, "") if drawn else (None, agy_result(printed)[1])


def draw_with_agy(subject, out, folder, logo):
    """Asks again when the model is busy or its picture has no plain background to cut out."""
    problem = IconError("agy took too long.")
    deadline = time.monotonic() + AGY_SECONDS
    for attempt in range(TRIES):
        seconds = min(SECONDS_PER_TRY, int(deadline - time.monotonic()))
        if seconds <= 0:
            break
        image, said = ask_agy(subject, folder, logo, seconds)
        if image:
            try:
                return save_icon(cut_out(pixels(image, folder)), out, folder)
            except UnusableImage as e:
                problem = e
        elif "503" in said or "capacity" in said:
            problem = IconError("The image model is busy. Try again in a few minutes.")
            time.sleep(5 * (attempt + 1))
        else:
            raise IconError("agy made no image. " + end_of(said))
    raise problem


def draw_with_codex_tool(subject, out, folder, logo):
    reference = f"In the prompt, say that {KEEP_THE_MARK}\n" if logo else ""
    image = draw_with_codex(
        "Call the built-in image generation tool exactly once, then stop. No second image, no refinement.\n"
        f"{reference}"
        f"Prompt for it: One custom emoji of {subject}, {STYLE}. {SHAPE} Square. Transparent background, no shadow on the "
        "background, no words, no border.", folder, logo, CODEX_SECONDS)
    save_icon(without_background(pixels(image, folder)), out, folder)


def draw_as_svg(programs, subject, out, folder, logo):
    writers = [p for p in SVG_WRITERS if p in programs and (not logo or p in SEES_PICTURES)]
    problem = IconError("No program here can draw this icon.")
    deadline = time.monotonic() + SVG_SECONDS
    for writer in writers:
        seconds = int(deadline - time.monotonic())
        if seconds <= 0:
            break
        try:
            drawing = icon_svg.checked(ask(writer, icon_svg.INSTRUCTIONS, f"The object: {subject}", folder, logo, seconds))
            path = os.path.join(folder, "drawing.svg")
            with open(path, "w") as f:
                f.write(drawing)
            return save_icon(without_background(pixels(path, folder)), out, folder)
        except IconError as e:
            problem = e
    raise problem


def draw(programs, subject, out, folder, logo=None):
    """Tries each way of drawing. When all fail, the first one's reason is the one to tell."""
    ways = [("agy", draw_with_agy), ("codex", draw_with_codex_tool)]
    first_problem = None
    for program, way in ways:
        if program not in programs:
            continue
        try:
            return way(subject, out, folder, logo)
        except IconError as e:
            first_problem = first_problem or e
    try:
        draw_as_svg(programs, subject, out, folder, logo)
    except IconError as e:
        raise first_problem or e


def read_png(path):
    """Rows of RGB or RGBA tuples from an 8-bit PNG without interlacing."""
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
        rows.append([tuple(line[i:i + channels]) for i in range(0, stride, channels)])
        above = line
    return rows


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
        r, g, b = rgb[:3]
        clean = (r, g - extra, b) if is_green else (r - extra, g, b - extra)
        return (*clean, round(alpha * 255))
    cut = [[pixel(p) for p in row] for row in rows]
    alphas = [p[3] for row in cut for p in row]
    if sum(0 < a < 255 for a in alphas) > alphas.count(255):
        raise UnusableImage("The image's background is too close to the subject's own color. Try again.")
    return with_solid_edges(cut)


def without_background(rows):
    """For a picture that already has a clear background. Drops the faint specks that an image tool leaves on it."""
    corners = [rows[y][x] for y in (2, -3) for x in (2, -3)]
    if len(corners[0]) < 4 or any(c[3] > FAINT for c in corners):
        raise UnusableImage("The image came back without a clear background. Try again.")
    return [[p if p[3] > FAINT else (0, 0, 0, 0) for p in row] for row in rows]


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


def convert(*args, out):
    """Has sips write `out`. It exits 0 even when it wrote nothing."""
    said = sips(*args, "--out", out)
    if not os.path.exists(out):
        raise IconError("macOS could not convert the image. " + end_of(said))


def pixels(image, folder):
    small = os.path.join(folder, "small.png")
    convert("-s", "format", "png", "-z", str(WORKING_SIZE), str(WORKING_SIZE), image, out=small)
    return read_png(small)


def save_icon(rows, out, folder):
    cut, sized = (os.path.join(folder, n) for n in ("cut.png", "sized.png"))
    write_png(cut, square_around_subject(rows))
    convert("-z", str(SIZE), str(SIZE), cut, out=sized)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    beside = out + ".new"
    shutil.copyfile(sized, beside)
    os.replace(beside, out)


def main():
    parser = argparse.ArgumentParser(description="Draw a project's icon from a description.")
    parser.add_argument("subject", help="what the icon shows")
    parser.add_argument("out", help="where to save the PNG")
    parser.add_argument("--with", dest="programs", default=",".join(NAMES), help="the programs that may be used, such as agy,codex")
    parser.add_argument("--like", help="a picture whose shapes the icon follows, such as the project's logo")
    args = parser.parse_args()
    # Turns a request to stop into an exit that also stops the program it runs.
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
                convert("-s", "format", "png", "-Z", "1024", args.like, out=logo)
            draw(args.programs.split(","), " ".join(without_mentions(args.subject).split()), args.out, folder, logo)
    except (IconError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
