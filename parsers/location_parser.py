import re
from typing import Optional

from utils.logger import get_logger

logger = get_logger(__name__)

# Separadores comunes en el texto de la card de FB Marketplace
# Ejemplos reales:
#   "Lanús · hace 2 horas"
#   "hace 3 días · Quilmes"
#   "Lomas de Zamora, Buenos Aires"
SEPARATORS = ["·", "•", "|"]

TIME_KEYWORDS = [
    "hace", "ayer", "hoy", "recién", "recien", "minuto", "hora", "día",
    "dia", "semana", "mes", "año", "ano",
]


class LocationParser:
    """
    Extrae ciudad y texto de tiempo desde el texto de ubicación raw de una card de FB.

    El formato varía entre:
    - "Ciudad · hace N tiempo"
    - "hace N tiempo · Ciudad"
    - "Ciudad, Provincia"
    - "Ciudad"
    """

    @classmethod
    def split_location_and_time(cls, raw_text: str) -> tuple[str | None, str | None]:
        """
        Divide el texto de la card en componente de ciudad y componente de tiempo.

        Returns:
            (ciudad_text, time_text) — cualquiera puede ser None.
        """
        if not raw_text:
            return None, None

        text = raw_text.strip()

        # Intentar splitear por separadores
        for sep in SEPARATORS:
            if sep in text:
                parts = [p.strip() for p in text.split(sep)]
                city_part = None
                time_part = None

                for part in parts:
                    if cls._is_time_text(part):
                        time_part = part
                    else:
                        city_part = part

                return city_part, time_part

        # Sin separador: verificar si todo el texto es tiempo o ciudad
        if cls._is_time_text(text):
            return None, text

        return text, None

    @staticmethod
    def _is_time_text(text: str) -> bool:
        """Determina si un fragmento de texto representa tiempo (no ciudad)."""
        lower = text.lower()
        return any(kw in lower for kw in TIME_KEYWORDS)

    @classmethod
    def extract_city(cls, raw_location_text: str) -> Optional[str]:
        """Extrae solo el componente de ciudad del texto de ubicación."""
        city, _ = cls.split_location_and_time(raw_location_text)
        return city

    @classmethod
    def extract_time(cls, raw_location_text: str) -> Optional[str]:
        """Extrae solo el componente de tiempo del texto de ubicación."""
        _, time_text = cls.split_location_and_time(raw_location_text)
        return time_text
