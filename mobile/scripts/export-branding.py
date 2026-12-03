"""Rasterize the branding SVG polygons. Run with Python and Pillow."""
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageCms, ImageDraw

directory = Path(__file__).resolve().parents[1] / "assets" / "branding"
logo = ElementTree.parse(directory / "logo.svg").getroot()
size = 4096
scale = size / 100
profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
for name, mode, background in (
    ("app-icon", "RGB", "#FF6E3A"),
    ("splash-icon", "RGBA", (0, 0, 0, 0)),
):
    image = Image.new(mode, (size, size), background)
    canvas = ImageDraw.Draw(image)
    for shape in logo:
        points = [tuple(round(float(axis) * scale) for axis in pair.split(","))
                  for pair in shape.attrib["points"].split()]
        canvas.polygon(points, shape.attrib["fill"])
    image.resize((1024, 1024), Image.Resampling.LANCZOS).save(
        directory / f"{name}.png", icc_profile=profile)
