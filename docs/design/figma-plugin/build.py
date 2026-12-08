"""Собирает code.js плагина: обложки из images/ в base64 + src.js."""

import base64
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
images = {
    p.stem: base64.b64encode(p.read_bytes()).decode("ascii")
    for p in sorted((HERE / "images").glob("*.jpg"))
}
code = (
    "const IMAGES = " + json.dumps(images) + ";\n" + (HERE / "src.js").read_text(encoding="utf-8")
)
(HERE / "code.js").write_text(code, encoding="utf-8")
print(f"code.js: {len(code) // 1024} КБ, обложек {len(images)}")
