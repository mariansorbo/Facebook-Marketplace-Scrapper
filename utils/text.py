import re
from unidecode import unidecode


class TextUtils:
    """Helpers de limpieza y normalización de strings."""

    @staticmethod
    def clean(text: str) -> str:
        """Elimina espacios extra horizontales pero PRESERVA saltos de línea."""
        # Limpiar cada línea por separado, preservar estructura de líneas
        lines = text.split("\n")
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in lines]
        return "\n".join(lines).strip()

    @staticmethod
    def clean_inline(text: str) -> str:
        """Versión que colapsa todo a una sola línea (para campos individuales)."""
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def normalize(text: str) -> str:
        """Convierte a lowercase sin tildes ni caracteres especiales."""
        return unidecode(text).lower().strip()

    @staticmethod
    def extract_price_numeric(price_text: str) -> float | None:
        """
        Extrae SOLO el primer valor numérico de un texto de precio.

        Maneja formatos argentinos:
          '$45.000'        → 45000.0
          '$45.000,50'     → 45000.5
          '$ 1.234.567'    → 1234567.0
          '$38.000 $40.000 texto...' → 38000.0  (solo el primero)

        El bug previo extraía TODOS los dígitos del string completo,
        incluyendo título y ubicación → resultados absurdos.
        """
        if not price_text:
            return None

        # Buscar SOLO el primer bloque de precio: símbolo + dígitos con separadores
        # Ejemplo: "$59.900" o "$ 1.234.567" o "$45.000,50"
        match = re.search(
            r'[\$\€\£]\s*([\d]{1,3}(?:[.,\s]\d{3})*(?:[.,]\d{1,2})?)',
            price_text,
        )
        if not match:
            # Fallback: primer número desnudo al inicio del string
            match = re.match(r'(\d[\d.,]*)', price_text.strip())
            if not match:
                return None

        num_str = match.group(1).replace(" ", "")

        # Determinar formato: ¿el último separador es decimal o miles?
        # Argentina usa punto como separador de miles y coma como decimal
        # Ej: "1.234.567" → miles  |  "1.234,56" → miles+decimal
        if re.search(r',\d{1,2}$', num_str):
            # Tiene coma decimal al final: "45.000,50" → 45000.50
            num_str = num_str.replace(".", "").replace(",", ".")
        else:
            # Solo separadores de miles (puntos y comas): quitar todo
            num_str = num_str.replace(".", "").replace(",", "")

        try:
            value = float(num_str)
            # Sanity check: precios mayores a 100 millones son casi siempre error
            if value > 100_000_000:
                return None
            return value
        except ValueError:
            return None

    @staticmethod
    def extract_post_id_from_url(url: str) -> str | None:
        """
        Extrae el ID del posteo desde la URL de Facebook Marketplace.
        Ejemplo: /marketplace/item/123456789/ → "123456789"
        """
        match = re.search(r"/marketplace/item/(\d+)", url)
        return match.group(1) if match else None

    @staticmethod
    def build_absolute_url(href: str, base: str = "https://www.facebook.com") -> str:
        """Convierte href relativo a URL absoluta."""
        if href.startswith("http"):
            return href
        return base.rstrip("/") + "/" + href.lstrip("/")
