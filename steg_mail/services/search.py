"""Whitelist search operators; ordinary text keeps its original phrase semantics."""
import shlex
import re
from datetime import date

_OPERATORS = {"from": "from", "to": "to", "subject": "subject", "body": "body", "filename": "filename",
              "after": "date_from", "before": "date_to"}
_FLAGS = {"has:attachment": ("attachment", "yes"), "is:unread": ("read", "no"),
          "is:read": ("read", "yes"), "is:starred": ("star", "yes")}


def quick_search(query):
    if not isinstance(query, str) or len(query) > 200:
        raise ValueError("Invalid search text.")
    if not re.search(r'(?:^|\s)(?:from|to|subject|body|filename|after|before|has|is):', query, re.I):
        return query, {}
    words, filters = [], {}
    for word in shlex.split(query):
        key, sep, value = word.partition(":")
        k = key.lower()
        if word.lower() in _FLAGS:
            name, value = _FLAGS[word.lower()]
        elif sep and k in _OPERATORS:
            if not value:
                raise ValueError("Search operator requires a value.")
            name = _OPERATORS[k]
            if name in ("date_from", "date_to"):
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                    raise ValueError("Use YYYY-MM-DD dates.")
                date.fromisoformat(value)
        else:
            words.append(word)
            continue
        if name in filters:
            raise ValueError("Duplicate or conflicting search operator.")
        filters[name] = value
    return " ".join(words), filters
