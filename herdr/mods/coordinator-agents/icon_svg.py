"""Checks an SVG that an agent program wrote for an icon, before macOS turns it into a picture."""

import re
import xml.etree.ElementTree as ElementTree

from icon_programs import IconError

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
SIZE = 512
MOST_CHARACTERS = 60000
SHAPES = ("path", "circle", "ellipse", "rect", "polygon", "polyline", "line")
ELEMENTS = ("svg", "g", "defs", "title", "desc", *SHAPES, "linearGradient", "radialGradient", "stop", "clipPath", "mask")
FUNCTIONS = ("url", "rgb", "rgba", "hsl", "hsla", "matrix", "translate", "scale", "rotate", "skewx", "skewy")

INSTRUCTIONS = f"""You draw icons as SVG code. Reply with one SVG file and nothing else.

Draw the object you are given as one custom emoji, in the glossy, softly lit 3D style of a phone emoji: rich color, smooth
rounded volumes. It has to look solid and still read at 20 pixels, so make it one bold, chunky silhouette of a few thick parts.

- Start with <svg xmlns="{SVG}" viewBox="0 0 {SIZE} {SIZE}">. The object is centered and fills 90% of the frame.
- Leave the background clear: no backdrop, no tile, no border, no shadow on the ground, no words.
- Light comes from the top left. Shade every part with its own gradient, from a light tint to a deep, saturated shade of its
  color. Add a darker edge along the lower right, a soft bounce of light near the bottom, and one or two crisp white highlights
  that follow the form.
- Use only these elements: {", ".join(ELEMENTS)}. No filters, no text, no images, no styles, no scripts, no links. The only
  references are fills, strokes, masks and clip paths such as url(#body)."""


def refuse(why):
    raise IconError(f"The drawing {why}.")


def check_value(name, value):
    if name.startswith("on") or name == "base" or name == "href" and not value.startswith("#"):
        refuse("holds a script or a link")
    # A backslash can spell `url` in a way that this check would miss.
    if "\\" in value or "@" in value:
        refuse("holds a style it should not")
    if any(function.lower() not in FUNCTIONS for function in re.findall(r"([\w-]*)\s*\(", value)):
        refuse("holds a style it should not")
    if len(re.findall(r"url\s*\(", value, re.I)) != len(re.findall(r"url\(\s*[\"']?#", value, re.I)):
        refuse("points outside itself")


def checked(answer):
    """The SVG in a program's answer, written out again from what was checked. Refuses all but plain shapes."""
    start, end = answer.find("<svg"), answer.rfind("</svg>")
    if start < 0 or end < start:
        refuse("is not an SVG")
    text = answer[start:end + len("</svg>")]
    if len(text) > MOST_CHARACTERS or "<!DOCTYPE" in text or "<!ENTITY" in text:
        refuse("is not a plain SVG")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as e:
        refuse(f"is not valid SVG: {e}")
    for element in root.iter():
        namespace, _, name = str(element.tag).rpartition("}")
        if namespace != "{" + SVG or name not in ELEMENTS:
            refuse(f"holds a {name} element")
        for key, value in element.attrib.items():
            check_value(key.rpartition("}")[2].lower(), value.strip())
    if not any(str(element.tag).endswith("}" + shape) for element in root.iter() for shape in SHAPES):
        refuse("is empty")
    root.set("width", str(SIZE))
    root.set("height", str(SIZE))
    ElementTree.register_namespace("", SVG)
    ElementTree.register_namespace("xlink", XLINK)
    try:
        return ElementTree.tostring(root, encoding="unicode")
    except RecursionError:
        refuse("is nested too deep")
