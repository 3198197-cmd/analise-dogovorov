"""Анализ договоров: извлечение сроков действия и реестр."""
from pathlib import Path

APP_NAME = "Реестр договоров"

try:  # номер сборки записывает GitHub Actions
    BUILD = (Path(__file__).parent / "BUILD").read_text(encoding="utf-8").strip()
except OSError:
    BUILD = "dev"
