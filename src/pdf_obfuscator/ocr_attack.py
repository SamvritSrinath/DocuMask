"""Vector 2: OCR-focused noise via image XObject overlay or full-page raster."""

from __future__ import annotations

from enum import Enum
from io import BytesIO

import numpy as np
import pikepdf
from loguru import logger
from pdf2image import convert_from_bytes
from PIL import Image
from skimage.filters import threshold_local
from skimage.measure import label, regionprops
from skimage.morphology import binary_dilation, square

from pdf_obfuscator.noise_patterns import NoisePattern, get_noise_generator
from pdf_obfuscator.page_stream import flatten_page_contents, set_page_contents


class NoiseEmbedMode(str, Enum):
    """How noise pixels are embedded into the page."""

    OVERLAY = "overlay"
    RASTER = "raster"


def _pdf_to_bytes(pdf: pikepdf.Pdf) -> bytes:
    bio = BytesIO()
    pdf.save(bio)
    return bio.getvalue()


def _gray_image_xobject(pdf: pikepdf.Pdf, img: Image.Image) -> pikepdf.Stream:
    if img.mode != "L":
        img = img.convert("L")
    w, h = img.size
    encoded = BytesIO()
    # JPEG compression is much smaller than raw/flate for noise-like images.
    img.save(encoded, format="JPEG", quality=45, optimize=True)
    data = encoded.getvalue()
    return pikepdf.Stream(
        pdf,
        data,
        Type=pikepdf.Name("/XObject"),
        Subtype=pikepdf.Name("/Image"),
        Width=w,
        Height=h,
        ColorSpace=pikepdf.Name("/DeviceGray"),
        BitsPerComponent=8,
        Filter=pikepdf.Name("/DCTDecode"),
    )


def _ensure_xobject_dict(resources: pikepdf.Dictionary) -> pikepdf.Dictionary:
    xo = resources.get("/XObject", None)
    if xo is None or not isinstance(xo, pikepdf.Dictionary):
        xo = pikepdf.Dictionary()
        resources[pikepdf.Name("/XObject")] = xo
    return xo


def _ensure_resources(page: pikepdf.Page) -> pikepdf.Dictionary:
    if page.obj.get("/Resources", None) is None:
        page.obj[pikepdf.Name("/Resources")] = pikepdf.Dictionary()
    res = page.obj["/Resources"]
    if not isinstance(res, pikepdf.Dictionary):
        page.obj[pikepdf.Name("/Resources")] = pikepdf.Dictionary()
        res = page.obj["/Resources"]
    return res


def _register_extgstate_alpha(
    pdf: pikepdf.Pdf,
    resources: pikepdf.Dictionary,
    gs_name: str,
    stroke_alpha: float,
    fill_alpha: float,
) -> None:
    ext = resources.get("/ExtGState", None)
    if ext is None or not isinstance(ext, pikepdf.Dictionary):
        ext = pikepdf.Dictionary()
        resources[pikepdf.Name("/ExtGState")] = ext
    gs = pikepdf.Dictionary(
        Type=pikepdf.Name("/ExtGState"),
        CA=float(stroke_alpha),
        ca=float(fill_alpha),
    )
    ext[pikepdf.Name(f"/{gs_name}")] = pdf.make_indirect(gs)


def _overlay_stream(
    x0: float,
    y0: float,
    width: float,
    height: float,
    img_name: str,
    gs_name: str,
) -> bytes:
    return (
        f"q\n"
        f"/{gs_name} gs\n"
        f"{width:.4f} 0 0 {height:.4f} {x0:.4f} {y0:.4f} cm\n"
        f"/{img_name} Do\n"
        f"Q\n"
    ).encode("ascii")


def _text_region_mask(gray: np.ndarray, dpi: int) -> np.ndarray:
    """Estimate text regions from rendered grayscale page."""
    if gray.size == 0:
        return np.zeros_like(gray, dtype=bool)

    # Adaptive threshold to capture dark glyph pixels under varying backgrounds.
    block_size = max(15, int(round(dpi / 12.0)) | 1)
    local_thr = threshold_local(gray, block_size=block_size, offset=8)
    ink = gray < local_thr
    # Clamp to darker range so broad mid-tones are not treated as text.
    ink &= gray < np.percentile(gray, 72)

    labels = label(ink, connectivity=2)
    mask = np.zeros_like(ink, dtype=bool)
    min_area = max(4, int(round((dpi / 300.0) ** 2 * 6)))
    max_h = max(3, int(round(dpi * 0.18)))
    max_w = max(3, int(round(dpi * 1.25)))

    for region in regionprops(labels):
        if region.area < min_area:
            continue
        minr, minc, maxr, maxc = region.bbox
        h = maxr - minr
        w = maxc - minc
        # Keep word/glyph-scale components and avoid giant non-text blobs.
        if h <= max_h and w <= max_w:
            mask[labels == region.label] = True

    dilate_size = max(1, int(round(dpi / 200.0)))
    mask = binary_dilation(mask, square(2 * dilate_size + 1))
    return mask


def apply_ocr_noise(
    pdf: pikepdf.Pdf,
    mode: NoiseEmbedMode = NoiseEmbedMode.OVERLAY,
    pattern: NoisePattern | str = NoisePattern.FFT_BAND,
    strength: float = 0.08,
    seed: int | None = None,
    dpi: int = 200,
    overlay_alpha: float = 0.08,
    verbose: bool = False,
) -> None:
    """Embed FFT-domain noise per page (overlay preserves vector text; raster replaces content)."""
    base_seed = int(seed) if seed is not None else 0
    gen = get_noise_generator(pattern)

    for page_index, page in enumerate(pdf.pages):
        try:
            mb = page.mediabox
            x0 = float(mb[0])
            y0 = float(mb[1])
            x1 = float(mb[2])
            y1 = float(mb[3])
            width = max(x1 - x0, 1.0)
            height = max(y1 - y0, 1.0)
            px_w = max(1, int(round(width * dpi / 72.0)))
            px_h = max(1, int(round(height * dpi / 72.0)))
            rng = np.random.default_rng(base_seed + page_index * 104729)

            noise_arr = gen.generate(px_w, px_h, strength, rng, dpi=dpi)
            noise_img = Image.fromarray(noise_arr, mode="L")

            resources = _ensure_resources(page)
            xobj_dict = _ensure_xobject_dict(resources)

            if mode == NoiseEmbedMode.OVERLAY:
                img_name = f"DocMaskNoiseIm{page_index}"
                xobj_dict[pikepdf.Name(f"/{img_name}")] = pdf.make_indirect(
                    _gray_image_xobject(pdf, noise_img)
                )
                gs_name = f"DocMaskNoiseGS{page_index}"
                _register_extgstate_alpha(
                    pdf, resources, gs_name, overlay_alpha, overlay_alpha
                )
                base = flatten_page_contents(page)
                tail = _overlay_stream(x0, y0, width, height, img_name, gs_name)
                set_page_contents(pdf, page, base + tail)
            else:
                pdf_bytes = _pdf_to_bytes(pdf)
                pil_pages = convert_from_bytes(
                    pdf_bytes,
                    dpi=dpi,
                    first_page=page_index + 1,
                    last_page=page_index + 1,
                )
                if not pil_pages:
                    raise RuntimeError("Raster noise: failed to render page.")
                base_img = pil_pages[0].convert("L").resize(
                    (px_w, px_h), Image.Resampling.LANCZOS
                )
                base_arr = np.asarray(base_img, dtype=np.float32)
                noise_f = noise_arr.astype(np.float32) - 128.0
                text_mask = _text_region_mask(base_arr, dpi=dpi)
                mask_f = text_mask.astype(np.float32)
                blended = np.clip(
                    base_arr + (noise_f * float(strength) * mask_f),
                    0.0,
                    255.0,
                ).astype(np.uint8)
                out_img = Image.fromarray(blended, mode="L")
                raster_name = f"DocMaskRasterIm{page_index}"
                xobj_dict[pikepdf.Name(f"/{raster_name}")] = pdf.make_indirect(
                    _gray_image_xobject(pdf, out_img)
                )
                stream = (
                    f"q\n"
                    f"{width:.4f} 0 0 {height:.4f} {x0:.4f} {y0:.4f} cm\n"
                    f"/{raster_name} Do\n"
                    f"Q\n"
                ).encode("ascii")
                set_page_contents(pdf, page, stream)

            if verbose:
                logger.debug("Applied OCR noise on page {} mode={}", page_index, mode)
        except Exception as exc:  # pragma: no cover
            logger.exception("OCR noise failed on page {}: {}", page_index, exc)
            raise
