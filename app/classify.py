"""Keyword rules that *suggest* tags. A person confirms or removes them."""

import re

RULES: dict[str, tuple[str, ...]] = {
    "machine learning": ("machine learning", "neural", "language model", "embedding"),
    "climate": ("climate", "carbon", "emissions", "solar", "warming"),
    "health": ("health", "clinical", "sleep", "vaccine", "medical"),
    "software": ("software", "database", "compiler", "open source", "api"),
    "space": ("orbit", "telescope", "exoplanet", "spacecraft", "lunar"),
    "society": ("urban", "education", "policy", "library", "community"),
}
_PATTERNS = {
    tag: re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")s?\b", re.IGNORECASE)
    for tag, words in RULES.items()
}


def suggest_tags(text: str) -> list[str]:
    return [tag for tag, pattern in _PATTERNS.items() if pattern.search(text)]
