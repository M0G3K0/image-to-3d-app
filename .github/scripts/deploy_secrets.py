"""Normalize authentication secrets without exposing their values."""


def normalize_secret(name, value):
    normalized = value.strip()
    if not normalized:
        raise ValueError(f'{name} is empty after trimming whitespace')
    if any(ord(char) < 33 or ord(char) > 126 for char in normalized):
        raise ValueError(f'{name} contains characters that cannot be used in an authentication header')
    return normalized
