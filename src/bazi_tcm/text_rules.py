"""条文清洗与比对规则：入库、清库与检索去重共用同一口径。"""

from __future__ import annotations

import re

# 旧电子版插图代码，如 \r羚羊角\ph404.bmp\r；保留图名，去除文件名（个别条目缺扩展名或缺结尾 \r）
_IMAGE_CODE = re.compile(r"\\r([^\\]{0,40})\\[A-Za-z][\w.\-]*(?:\\r|(?<=\.bmp))", re.ASCII)
# 旧电子版标题/强调标记，如 \x补肝散\x
_LAYOUT_CODE = re.compile(r"\\[xXk]")
_NON_TEXT = re.compile(r"[^\u3400-\u9fff\U00020000-\U0003ffff0-9A-Za-z]")


def strip_image_codes(text: str) -> str:
    """去除插图代码，保留其中的图名或药名。"""
    return _IMAGE_CODE.sub(r"\1", text)


def strip_source_codes(text: str) -> str:
    """去除旧电子版的插图代码与排版标记，正文文字不变。"""
    return _LAYOUT_CODE.sub("", strip_image_codes(text))


def comparison_key(text: str) -> str:
    """仅保留汉字、字母与数字，用于忽略标点与空白的重复比对。"""
    return _NON_TEXT.sub("", text)
