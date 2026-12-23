"""Извлечение текста из .docx / .doc / .rtf / .pdf в список абзацев."""
from __future__ import annotations

import io
import re
import struct
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SUPPORTED = {".docx", ".docm", ".doc", ".rtf", ".pdf"}

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


class ExtractError(Exception):
    """Файл не удалось прочитать; текст ошибки показывается пользователю."""


def read_paragraphs(path: Path) -> list[str]:
    data = Path(path).read_bytes()
    if not data:
        raise ExtractError("Файл пустой")
    # Расширение часто не совпадает с содержимым (RTF или DOCX под именем .doc),
    # поэтому формат определяется по сигнатуре.
    if data[:4] == b"PK\x03\x04":
        paras = _docx(data)
    elif data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        paras = _doc(data)
    elif data[:5] == b"{\\rtf":
        paras = _rtf(data)
    elif b"%PDF-" in data[:1024]:
        paras = _pdf(data)
    else:
        raise ExtractError("Неизвестный формат файла")
    paras = [p for p in (normalize(p) for p in paras) if p]
    if sum(len(p) for p in paras) < 40:
        raise ExtractError("В файле нет текста — вероятно, это скан. Укажите срок вручную")
    return paras


def normalize(s: str) -> str:
    s = re.sub(r"[\u00ad\u200b-\u200d\u2060\ufeff]", "", s)
    s = re.sub(r"[\x00-\x1f\u00a0\u2000-\u200a\u202f]", " ", s)
    return re.sub(r" {2,}", " ", s).strip()


# --------------------------------------------------------------- DOCX

def _docx(data: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = ET.fromstring(z.read("word/document.xml"))
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as e:
        raise ExtractError("Файл DOCX повреждён или это не документ Word") from e
    out: list[str] = []

    def walk(el, buf):
        for ch in el:
            tag = ch.tag
            if tag == W + "p":
                inner: list[str] = []
                # Место в списке резервируется до обхода: текст надписи
                # внутри абзаца не должен оказаться раньше самого абзаца.
                idx = len(out)
                out.append("")
                walk(ch, inner)
                out[idx] = "".join(inner)
            elif tag == W + "t":
                buf.append(ch.text or "")
            elif tag in (W + "tab", W + "br", W + "cr"):
                buf.append(" ")
            elif tag == W + "noBreakHyphen":
                buf.append("-")
            elif tag in (W + "moveFrom", W + "del", W + "pPr", W + "rPr", MC_FALLBACK):
                continue  # удалённый правкой текст и дубли надписей
            else:
                walk(ch, buf)

    walk(root, [])
    return out


# --------------------------------------------------------------- DOC (Word 97-2003)

def _doc(data: bytes) -> list[str]:
    import olefile

    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception as e:
        raise ExtractError("Файл DOC повреждён") from e
    with ole:
        if ole.exists("EncryptedPackage"):
            raise ExtractError("Файл защищён паролем")
        if not ole.exists("WordDocument"):
            raise ExtractError("Это не документ Word")
        w = ole.openstream("WordDocument").read()
        try:
            magic, nfib = struct.unpack_from("<HH", w, 0)
            flags = struct.unpack_from("<H", w, 10)[0]
            if flags & 0x100:
                raise ExtractError("Файл защищён паролем")
            if magic != 0xA5EC or nfib < 0xC1:
                raise ExtractError("Слишком старый формат Word. Пересохраните файл в DOCX")
            table = ole.openstream("1Table" if flags & 0x200 else "0Table").read()
            return _doc_text(w, table)
        except (struct.error, IndexError, OSError) as e:
            raise ExtractError("Не удалось разобрать DOC. Пересохраните файл в DOCX") from e


def _doc_text(w: bytes, table: bytes) -> list[str]:
    ccp_text = struct.unpack_from("<i", w, 0x4C)[0]
    fc, lcb = struct.unpack_from("<II", w, 0x1A2)
    clx = table[fc:fc + lcb]
    i = 0
    while clx[i] == 1:  # пропуск Prc
        i += 3 + struct.unpack_from("<H", clx, i + 1)[0]
    size = struct.unpack_from("<I", clx, i + 1)[0]
    plc = clx[i + 5:i + 5 + size]
    n = (size - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
    parts = []
    for k in range(n):
        raw = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * k + 2)[0]
        length = cps[k + 1] - cps[k]
        if raw & 0x40000000:
            start = (raw & 0x3FFFFFFF) // 2
            parts.append(w[start:start + length].decode("cp1252", "replace"))
        else:
            parts.append(w[raw:raw + 2 * length].decode("utf-16-le", "replace"))
    text = "".join(parts)[:ccp_text]
    # Поля Word: \x13 код \x14 результат \x15 — оставляем только результат.
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"\x13[^\x13\x14\x15]*(?:\x14([^\x13\x15]*))?\x15", r"\1", text)
    text = text.replace("\x1e", "-").replace("\x1f", "")
    return re.split(r"[\r\x07\x0c]", text)


# --------------------------------------------------------------- RTF / PDF

def _rtf(data: bytes) -> list[str]:
    from striprtf.striprtf import rtf_to_text

    try:
        return rtf_to_text(data.decode("latin-1"), errors="ignore").splitlines()
    except Exception as e:
        raise ExtractError("Файл RTF повреждён") from e


def _pdf(data: bytes) -> list[str]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractError("PDF защищён паролем")
        lines = [ln for page in reader.pages for ln in (page.extract_text() or "").splitlines()]
    except ExtractError:
        raise
    except Exception as e:
        raise ExtractError("PDF повреждён или защищён") from e
    # В PDF нет абзацев: склеиваем строки до следующего пункта или заголовка.
    starts = re.compile(r"^\s*(?:\d{1,2}(?:\.\d{1,2})*\.?\s|[А-ЯЁ\s]{6,}$|приложение\s*№|"
                        r"дополнительное соглашение|договор\s|г\.\s*[А-ЯЁ])", re.I)
    out: list[str] = []
    prev_blank = True
    for ln in lines:
        if not ln.strip():
            prev_blank = True
            continue
        heading = ln.strip().isupper()
        if prev_blank or heading or starts.match(ln) or not out:
            out.append(ln)
        else:
            out[-1] += " " + ln
        prev_blank = heading
    return out
