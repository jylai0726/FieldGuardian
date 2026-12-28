"""Standards-based QR generation for local and long HTTPS addresses."""

import io
import sys
from pathlib import Path

try:
    import qrcode
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / ".vendor"))
    import qrcode
from qrcode.image.svg import SvgPathImage


def qr_svg(text, scale=5, border=4):
    code = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=scale, border=border
    )
    code.add_data(text)
    code.make(fit=True)
    out = io.BytesIO()
    code.make_image(image_factory=SvgPathImage).save(out)
    return out.getvalue().decode("utf-8")
