"""Read a cropped rectangular top view with solid black circular hole marks."""

import base64
import hashlib
import io
import math
import re

import numpy as np
from PIL import Image

MAX_BYTES = 1_048_576


def read_plate(text, encoded):
    """Return user units and image-derived measurements, never forward pixels."""
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * (
        (MAX_BYTES + 2) // 3
    ):
        raise ValueError("请上传不超过 1 MiB 的 PNG 俯视图。")
    dims = re.search(
        r"(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+(?:\.\d+)?)\s*(mm|毫米)",
        text,
        re.I,
    )
    if not dims or "通孔" not in text or "板" not in text or "盲孔" in text:
        raise ValueError("请用长×宽×厚 mm 指明矩形板尺寸，并确认黑色圆点均为通孔。")
    length, width, thickness = map(float, dims.groups()[:3])
    if not all(math.isfinite(v) and v > 0 for v in (length, width, thickness)):
        raise ValueError("请确认板材尺寸为正数。")
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as source:
            w, h = source.size
            if (
                len(raw) > MAX_BYTES
                or w * h > 2_000_000
                or min(w, h) < 64
                or source.n_frames != 1
            ):
                raise ValueError
            rgba = source.convert("RGBA")
            canvas = Image.new("RGB", source.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            mask = np.asarray(canvas.convert("L")) < 128
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("请提供 64 像素以上、200 万像素以内的单帧 PNG。") from exc
    sx, sy = length / w, width / h
    if not math.isclose(sx, sy, rel_tol=0.005) or max(sx, sy) > 0.2:
        raise ValueError("请按板边裁切等比例俯视图，分辨率至少 5 像素/mm。")
    if mask.mean() > 0.35 or mask[[0, -1], :].any() or mask[:, [0, -1]].any():
        raise ValueError("请使用白底黑色实心圆，不要边框、尺寸线或文字。")
    image = Image.fromarray(mask.astype("uint8")).copy()
    from PIL.ImageDraw import floodfill

    centers, diameters = [], []
    while image.getbbox():
        if len(centers) >= 32:
            raise ValueError("请使用不超过 32 个清晰的等径通孔。")
        # Label only this connected region; erase it after computing its bounds.
        y = image.getbbox()[1]
        x = int(np.flatnonzero(np.asarray(image)[y])[0])
        floodfill(image, (x, y), 2)
        rows, cols = np.nonzero(np.asarray(image) == 2)
        a, b, c, d = map(int, (cols.min(), rows.min(), cols.max() + 1, rows.max() + 1))
        dx, dy = c - a, d - b
        radius = (dx + dy) / 4
        distance = np.hypot(cols + 0.5 - (a + c) / 2, rows + 0.5 - (b + d) / 2)
        if (
            min(dx, dy) < 10
            or abs(dx - dy) > 1
            or distance.max() > radius + 1
            or abs(len(rows) / (math.pi * radius**2) - 1) > 0.06
        ):
            raise ValueError("请核对图中标记，仅支持白底、相互分离的实心圆孔。")
        centers.append([round((a + c - w) * sx / 2, 4), round((h - b - d) * sy / 2, 4)])
        diameters.append((dx * sx + dy * sy) / 2)
        floodfill(image, (x, y), 0)
    if not centers or max(diameters) - min(diameters) > 0.1:
        raise ValueError("请确认孔径相同，并用实心黑圆标出各通孔。")
    diameter = round(sum(diameters) / len(diameters), 4)
    count = re.search(
        r"([一二两三四五六七八九]|\d+)\s*个(?:\s*(?:直径|孔径|[ØΦ⌀])\s*(?:为)?\s*"
        r"\d+(?:\.\d+)?\s*(?:mm|毫米)?)?\s*(?:通)?孔",
        text,
        re.I,
    )
    if not count:
        count = re.search(
            r"(?:^|[，。\s,]|开|做|共)([一二两三四五六七八九]|\d+)\s*(?:通)?孔", text
        )
    if count:
        n = (
            count[1].lstrip("0")
            if count[1].isdigit()
            else str("零一二三四五六七八九".index(count[1].replace("两", "二")))
        )
        if n != str(len(centers)):
            raise ValueError(
                f"图片中识别到 {len(centers)} 孔，与文字冲突，请核对并重新提交。"
            )
    for size in re.finditer(
        r"(孔径|直径|半径|[ØΦ⌀])\s*(?:为|=)?\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)?",
        text,
        re.I,
    ):
        value = float(size[2]) * (2 if size[1] == "半径" else 1)
        if (size[3] or "").lower() in ("cm", "厘米"):
            value *= 10
        if abs(value - diameter) > 0.1:
            raise ValueError(f"图中孔径约 {diameter:g} mm，请确认文字和图片尺寸。")
    if re.search("孔距|孔心|孔中心|距边|边距|间距|坐标", text):
        raise ValueError(
            "请核对孔位。当前仅支持从图中测量孔心，请确认后随板材尺寸和图片重新提交。"
        )
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "pixels": [w, h],
        "plate": dict(
            length=length,
            width=width,
            thickness=thickness,
            centers=centers,
            hole=diameter,
            count=len(centers),
        ),
    }
