"""Вымышленные договор и доп. соглашение для проверки сборки в CI."""
import sys
from pathlib import Path

from helpers import amendment, contract, docx

out = Path(sys.argv[1])
docx(out / "Договор.docx", contract("3.1. Договор действует до 31.12.2026."))
docx(out / "ДС 1.docx", amendment("1. Продлить срок действия договора до 31.12.2027."))
