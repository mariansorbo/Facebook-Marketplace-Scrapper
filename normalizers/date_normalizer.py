import re
from datetime import datetime, timedelta
from typing import Optional

from utils.logger import get_logger

logger = get_logger(__name__)


# Patrones de texto de antigüedad en español (como los muestra FB Argentina)
DATE_PATTERNS: list[tuple[str, str]] = [
    (r"hace\s+(\d+)\s+segundo[s]?", "seconds"),
    (r"hace\s+(\d+)\s+minuto[s]?", "minutes"),
    (r"hace\s+(\d+)\s+hora[s]?", "hours"),
    (r"hace\s+(\d+)\s+d[ií]a[s]?", "days"),
    (r"hace\s+(\d+)\s+semana[s]?", "weeks"),
    (r"hace\s+(\d+)\s+mes(es)?", "months"),
    (r"hace\s+(\d+)\s+a[ñn]o[s]?", "years"),
    # Formas cortas
    (r"(\d+)\s*s\b", "seconds"),
    (r"(\d+)\s*m\b", "minutes"),
    (r"(\d+)\s*h\b", "hours"),
    (r"(\d+)\s*d\b", "days"),
]

SPECIAL_CASES: dict[str, timedelta] = {
    "ayer": timedelta(days=1),
    "hoy": timedelta(seconds=0),
    "recien": timedelta(minutes=1),
    "hace un momento": timedelta(minutes=5),
    "hace un rato": timedelta(minutes=30),
    "hace un dia": timedelta(days=1),
    "hace una hora": timedelta(hours=1),
    "hace una semana": timedelta(weeks=1),
}


class DateNormalizer:
    """
    Convierte textos de antigüedad de FB Marketplace a datetimes estimados.

    Ejemplos de input:
    - "hace 2 horas" → now - 2h
    - "hace 3 días" → now - 3d
    - "ayer" → now - 1d
    - "hace 1 semana" → now - 7d
    """

    @classmethod
    def parse(cls, listed_text: str, reference_time: datetime | None = None) -> Optional[datetime]:
        """
        Parsea el texto de antigüedad y devuelve un datetime estimado.

        Args:
            listed_text: Texto raw como "hace 2 horas" o "hace 3 días".
            reference_time: Tiempo de referencia (default: utcnow).

        Returns:
            datetime estimado de publicación, o None si no se pudo parsear.
        """
        if not listed_text:
            return None

        now = reference_time or datetime.utcnow()
        text = listed_text.lower().strip()

        # Verificar casos especiales primero
        for keyword, delta in SPECIAL_CASES.items():
            if keyword in text:
                return now - delta

        # Patrones regex
        for pattern, unit in DATE_PATTERNS:
            match = re.search(pattern, text)
            if match:
                n = int(match.group(1))
                try:
                    delta = cls._build_timedelta(n, unit)
                    return now - delta
                except (ValueError, OverflowError) as e:
                    logger.debug(f"Error calculando timedelta ({n} {unit}): {e}")
                    return None

        logger.debug(f"No se pudo parsear fecha desde texto: '{listed_text}'")
        return None

    @staticmethod
    def _build_timedelta(n: int, unit: str) -> timedelta:
        unit_map = {
            "seconds": timedelta(seconds=n),
            "minutes": timedelta(minutes=n),
            "hours": timedelta(hours=n),
            "days": timedelta(days=n),
            "weeks": timedelta(weeks=n),
            "months": timedelta(days=n * 30),  # Aproximación
            "years": timedelta(days=n * 365),  # Aproximación
        }
        return unit_map[unit]

    @classmethod
    def extract_listed_text(cls, raw_card_text: str) -> Optional[str]:
        """
        Extrae la parte de antigüedad de un texto raw de card.
        Ejemplo: "Lanús · hace 2 horas" → "hace 2 horas"
        """
        if not raw_card_text:
            return None

        # Buscar directamente un patrón de tiempo en el texto
        patterns = [r"hace\s+\d+\s+\w+", r"ayer", r"hoy", r"\d+\s*h\b", r"\d+\s*d\b"]
        for pattern in patterns:
            match = re.search(pattern, raw_card_text.lower())
            if match:
                return match.group(0)

        return None
