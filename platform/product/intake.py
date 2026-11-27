"""采集门禁：上传件落盘前的五项检查（docs/16 §2 第 13 条 / ADR-D79）。

为什么要有这一层：原先采集只做「重名按序号另存」，任意后缀、0 字节、改了扩展名的
压缩包都能进库，问题要等到解析阶段才以「0 个切片」暴露，而且看不出是采集的问题。
本模块只回答一个问题——**这份文件能不能收**；收下之后的落盘、登记、解析、定级
一律仍走原路径，行为与旧版逐字一致。

检查顺序按「先便宜后昂贵」排：文件名 → 空/体积 → 后缀白名单 → 文件头与结构 → 编码。
逐文件判定，一个坏文件不影响同批其余文件（调用方按 `ok=False` 收进 `failed[]`）。

边界（明确不做）：病毒扫描（离线环境无引擎）、内容语义审核、PDF 加密检测
（加密 PDF 能否解开交给解析阶段如实报错）。
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

#: 单文件上限：与资产模块同口径（ADR-D73 的 200 MB）
MAX_BYTES = 200 * 1024 * 1024

#: 扩展名 → 校验类型。前端 `accept` 必须与这里的键一致（多一个少一个都会让现场"选得到却传不上"）
KIND_OF: Dict[str, str] = {
    ".docx": "zip-word",
    ".xlsx": "zip-excel",
    ".xls": "ole",
    ".pdf": "pdf",
    ".txt": "text",
    ".md": "text",
    ".markdown": "text",
    ".csv": "text",
}

#: 压缩包内必须存在的路径：docx 与 xlsx 魔数相同，只认魔数分不出「zip 包改名成 .docx」
ZIP_REQUIRED = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml"}

ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PDF_MAGIC = b"%PDF-"

#: 文件名里必须剔除的字符：路径分隔符（防穿越）、Windows 非法字符、控制字符
_ILLEGAL = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass
class Verdict:
    """一份上传件的判定结果。`name` 是**清洗后**的文件名，调用方必须用它落盘。"""

    ok: bool
    name: str
    code: str = ""
    message: str = ""
    charset: str = ""

    def as_failed(self) -> Dict[str, str]:
        return {"name": self.name, "code": self.code, "error": self.message}


def _clean(raw: str) -> str:
    """只留文件名本身：去目录、去非法字符、去首尾点与空格。清洗后可能为空串。"""
    name = str(raw or "").replace("\\", "/").split("/")[-1]
    return _ILLEGAL.sub("_", name).strip().strip(".")


def sanitize_name(raw: str, fallback: str = "未命名文件") -> str:
    """`_clean` 的非空版本：调用方拿它落盘，保证一定有个能用的名字。

    原先 `save_upload` 直接 `destination / name`，文件名写成 `..\\..\\x.docx`
    就会把文件写到数据目录之外——清洗放在这里，落盘处还有一道目录内断言。
    """
    name = _clean(raw)
    if not name:
        return fallback
    suffix = Path(name).suffix
    if len(name) > 180:
        stem = name[: max(1, 180 - len(suffix))]
        name = stem + suffix
    return name


def _mb(size: int) -> str:
    return f"{size / 1024 / 1024:.1f} MB"


def _check_pdf(content: bytes) -> Verdict:
    if not content.startswith(PDF_MAGIC):
        return Verdict(False, "", "mismatch", "文件头与扩展名不一致：.pdf 应以 %PDF- 开头")
    # 结构完整性：正常 PDF 以 %%EOF 收尾；只认尾部 2 KB，避免正文里出现同样字样的误判
    if b"%%EOF" not in content[-2048:]:
        return Verdict(False, "", "corrupt", "PDF 结构不完整（缺少 %%EOF 收尾），疑似传输截断")
    return Verdict(True, "")


def _check_zip(content: bytes, suffix: str) -> Verdict:
    if not content.startswith(ZIP_MAGIC):
        return Verdict(False, "", "mismatch",
                       f"文件头与扩展名不一致：{suffix} 应是 zip 容器（PK\\x03\\x04）")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
            bad = archive.testzip()
    except zipfile.BadZipFile:
        return Verdict(False, "", "corrupt", "压缩包无法打开（中央目录缺失或已损坏）")
    if bad:
        return Verdict(False, "", "corrupt", f"压缩包内的 {bad} 校验失败，文件已损坏")
    required = ZIP_REQUIRED.get(suffix, "")
    if required and required not in names:
        return Verdict(False, "", "mismatch",
                       f"文件内容与扩展名不一致：{suffix} 内缺少 {required}")
    return Verdict(True, "")


def _check_text(content: bytes) -> Verdict:
    head = content[:4096]
    if b"\x00" in head:
        return Verdict(False, "", "encoding", "文本文件里出现 NUL 字节，疑似二进制文件改了扩展名")
    try:
        content.decode("utf-8-sig")
        return Verdict(True, "", charset="utf-8")
    except UnicodeDecodeError:
        pass
    # 能按 GB18030 解开说明大概率是中文旧编码——不静默转码（原件不改造，且下游按 UTF-8 读会出乱码切片）
    try:
        content.decode("gb18030")
        return Verdict(False, "", "encoding",
                       "文本编码不是 UTF-8（疑似 GB18030），请另存为 UTF-8 后再上传")
    except UnicodeDecodeError:
        return Verdict(False, "", "encoding", "文本编码无法识别（既不是 UTF-8 也不是 GB18030）")


def inspect_upload(raw_name: str, content: bytes) -> Verdict:
    """上传件五项检查。返回 `ok=True` 时调用方应使用 `verdict.name` 落盘。"""
    cleaned = _clean(raw_name)
    if not cleaned:
        # 传进来的名字只剩目录（`../`）或只有点与空格——不是「格式不支持」，是「没有文件名」
        return Verdict(False, sanitize_name(raw_name), "name", "文件名为空或清洗后为空（只剩路径/非法字符），未入库")
    name = sanitize_name(raw_name)

    size = len(content or b"")
    if size == 0:
        return Verdict(False, name, "empty", "空文件（0 字节），未入库")
    if size > MAX_BYTES:
        return Verdict(False, name, "size", f"文件 {_mb(size)} 超过 {_mb(MAX_BYTES)} 上限")

    suffix = Path(name).suffix.lower()
    kind = KIND_OF.get(suffix)
    if not kind:
        allowed = " / ".join(sorted(KIND_OF))
        return Verdict(False, name, "suffix", f"不支持的格式 {suffix or '（无扩展名）'}，允许：{allowed}")

    if kind == "pdf":
        verdict = _check_pdf(content)
    elif kind.startswith("zip-"):
        verdict = _check_zip(content, suffix)
    elif kind == "ole":
        verdict = (Verdict(True, "")
                   if content.startswith(OLE_MAGIC)
                   else Verdict(False, "", "mismatch", "文件头与扩展名不一致：.xls 应是 OLE2 复合文档"))
    else:
        verdict = _check_text(content)

    return Verdict(verdict.ok, name, verdict.code, verdict.message, verdict.charset)
