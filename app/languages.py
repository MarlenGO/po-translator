"""Список языков перевода и их правила множественного числа (Plural-Forms)."""
from __future__ import annotations

# код → (название в интерфейсе, Plural-Forms)
LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("English", "nplurals=2; plural=(n != 1);"),
    "kk": ("Қазақша", "nplurals=2; plural=(n != 1);"),
    "ru": ("Русский", "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && "
                      "n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"),
    "uz": ("O‘zbekcha", "nplurals=2; plural=(n != 1);"),
    "ky": ("Кыргызча", "nplurals=1; plural=0;"),
    "tr": ("Türkçe", "nplurals=2; plural=(n > 1);"),
    "de": ("Deutsch", "nplurals=2; plural=(n != 1);"),
    "fr": ("Français", "nplurals=2; plural=(n > 1);"),
    "es": ("Español", "nplurals=2; plural=(n != 1);"),
    "zh": ("中文", "nplurals=1; plural=0;"),
}

DEFAULT_TARGETS = ["en", "kk"]


def language_name(code: str) -> str:
    return LANGUAGES.get(code, (code, ""))[0]


def plural_forms_for(code: str) -> str:
    return LANGUAGES.get(code, ("", "nplurals=2; plural=(n != 1);"))[1]


def normalize_lang(code: str) -> str:
    """Код языка: только латиница, цифры, «_» и «-» (например en, kk, pt_BR)."""
    code = (code or "").strip()
    cleaned = "".join(ch for ch in code if ch.isascii() and (ch.isalnum() or ch in "_-"))
    if not cleaned or cleaned != code or len(cleaned) > 15:
        raise ValueError(f"Некорректный код языка: «{code}». Пример: en, kk, pt_BR.")
    return cleaned
