"""The scanned path's document cleanup: photographed/scanned sources get a
deterministic enhancement pass (grayscale → autocontrast → 2x upscale →
unsharp mask → paper whitening) so reviewers see a legible document next to
the fuzzy original. Production slot-in point for a dedicated image-restoration
model — the storage/UI contract stays the same.
"""
from __future__ import annotations

import io


def enhance_scan(data: bytes, filename: str) -> tuple[bytes, bytes] | None:
    """Return (original_png, enhanced_png) for a scanned source, or None.

    The original is the source image as-is (extracted from the PDF when
    needed) so the viewer can show fuzzy-vs-clean as plain images — PDF
    iframes render inconsistently across browsers."""
    try:
        from PIL import Image, ImageFilter, ImageOps
    except ImportError:
        return None

    name = filename.lower()
    img = None
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            for page in reader.pages[:1]:
                images = page.images
                if images:
                    img = Image.open(io.BytesIO(images[0].data))
                    break
        else:
            img = Image.open(io.BytesIO(data))
        if img is None:
            return None
        img = img.convert("RGB")

        original_out = io.BytesIO()
        img.save(original_out, "PNG")

        g = ImageOps.grayscale(img)

        # crop to the paper (bright region) using the original photo
        bbox = g.point(lambda p: 255 if p > 140 else 0).getbbox()
        if bbox:
            m = 6
            bbox = (max(0, bbox[0] - m), max(0, bbox[1] - m),
                    min(g.width, bbox[2] + m), min(g.height, bbox[3] + m))
            g = g.crop(bbox)

        # flat-field illumination correction: divide out a heavy-blur estimate
        # of the lighting, so the paper reads uniformly white
        from PIL import ImageMath

        small = g.resize((max(1, g.width // 8), max(1, g.height // 8)), Image.BILINEAR)
        background = small.filter(ImageFilter.BoxBlur(12)).resize(g.size, Image.BILINEAR)
        g = ImageMath.lambda_eval(
            lambda args: args["convert"](args["a"] * 235 / (args["b"] + 1), "L"),
            a=g, b=background,
        )

        # paper snap: near-paper grays go pure white (kills backdrop mottle),
        # text stays dark, gentle ramp between — no crunchy halos
        def levels(p: int) -> int:
            if p >= 205:
                return 255
            if p < 30:
                return 0
            return int((p - 30) * 255 / 175)

        g = g.point(levels)
        g = g.resize((g.width * 2, g.height * 2), Image.LANCZOS)
        g = g.filter(ImageFilter.UnsharpMask(radius=1.4, percent=60, threshold=3))
        out = io.BytesIO()
        g.save(out, "PNG")
        return original_out.getvalue(), out.getvalue()
    except Exception:
        return None  # enhancement is best-effort; the original always remains
