"""Генерация тестовых файлов с вымышленными сторонами."""
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(path: Path, paras: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paras)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{body}</w:body></w:document>')
    return path


def rtf(path: Path, paras: list[str]) -> Path:
    body = "\\par\n".join("".join(c if ord(c) < 128 else f"\\u{ord(c)}?" for c in p) for p in paras)
    path.write_bytes(("{\\rtf1\\ansi\\ansicpg1251 " + body + "\\par}").encode("ascii"))
    return path


def contract(term: str, num="15/2025", date="«15» января 2025 г.", other="ООО «Ромашка»", extra=(), subject="ОКАЗАНИЯ УСЛУГ"):
    return [f"ДОГОВОР {subject} № {num}", f"г. Минск {date}",
            "Общество с ограниченной ответственностью «Альфа Тур», именуемое в дальнейшем Заказчик, в лице директора "
            f"Иванова И.И., действующего на основании Устава, с одной стороны, и {other}, именуемое в дальнейшем "
            "«Исполнитель», в лице директора Петрова П.П., с другой стороны, заключили настоящий договор о нижеследующем:",
            "1. ПРЕДМЕТ ДОГОВОРА", "1.1. Исполнитель оказывает услуги, а Заказчик их оплачивает.",
            "2. КОНФИДЕНЦИАЛЬНОСТЬ",
            "2.1. Обязанности Сторон не прекращаются после прекращения срока действия настоящего договора и действуют в течение 5 (пяти) лет.",
            "2.2. Доверенность выдаётся на срок до 01.02.2040.", "3. СРОК ДЕЙСТВИЯ ДОГОВОРА", term, *extra,
            "Приложение № 1 к договору", "Настоящий договор вступает в силу с 01.01.2030 и действует по 31.12.2035."]


def amendment(body, num="1", date="20.12.2025", parent="№ 15/2025 от 15.01.2025", other="ООО «Ромашка»", title="ДОПОЛНИТЕЛЬНОЕ СОГЛАШЕНИЕ"):
    return [f"{title} № {num}", f"к договору оказания услуг {parent}", f"г. Минск {date}",
            f"ООО «Альфа Тур», именуемое в дальнейшем Заказчик, с одной стороны, и {other}, именуемое в дальнейшем Исполнитель, "
            "с другой стороны, заключили настоящее соглашение о нижеследующем:"] + ([body] if isinstance(body, str) else body)
