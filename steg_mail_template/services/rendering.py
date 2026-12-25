"""Small placeholder substitution engine. No evaluation, traversal or QWeb."""
import html
import re

TOKEN = re.compile(r"\{\{\s*([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?)\s*\}\}")
FIXED = {"contacto.nombre", "contacto.email", "usuario.nombre", "usuario.email", "cuenta.nombre", "cuenta.email"}


def valid_key(key):
    return key in FIXED or bool(re.fullmatch(r"afiliado\.[a-z][a-z0-9_]{0,62}", key))


def validate(subject, body):
    # No placeholders in HTML attributes. Unknown expression syntax is rejected.
    parts = re.split(r"(<[^>]*>)", body)
    for i, part in enumerate(parts):
        if i % 2:
            if "{{" in part or "}}" in part:
                raise ValueError("Variables are only allowed in message text, not HTML attributes.")
            continue
        _validate_text(part)
    _validate_text(subject)


def _validate_text(text):
    for match in TOKEN.finditer(text):
        if not valid_key(match.group(1)):
            raise ValueError("Unsupported variable: " + match.group(1))
    remainder = TOKEN.sub("", text)
    if "{{" in remainder or "}}" in remainder:
        raise ValueError("Invalid variable syntax.")


def render(subject, body, values):
    validate(subject, body)
    missing = set()

    def replace(text, escape=False):
        def sub(match):
            key = match.group(1)
            if key not in values:
                missing.add(key)
                return match.group(0)
            value = str(values[key]).replace("\x00", "")
            if escape:
                return html.escape(value, quote=True)
            return " ".join(value.split())
        return TOKEN.sub(sub, text)

    return replace(subject), "".join(part if i % 2 else replace(part, True)
                                    for i, part in enumerate(re.split(r"(<[^>]*>)", body))), sorted(missing)
