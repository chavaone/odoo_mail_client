"""Conservative address matching; never treat an email header as proof of identity."""
import re
from email.utils import getaddresses

MAX_ADDRESSES = 200
_DOMAIN_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def normalize_address(addr):
    if not isinstance(addr, str):
        return ""
    addr = addr.strip()
    if len(addr) > 320 or addr.count("@") != 1 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in addr):
        return ""
    local, domain = addr.rsplit("@", 1)
    if not local or len(local) > 64 or any(c in local for c in '<>(),;:"[]\\'):
        return ""
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return ""
    try:
        domain = domain.rstrip(".").encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError):
        return ""
    if not domain or len(domain) > 253 or not all(_DOMAIN_LABEL.fullmatch(label) for label in domain.split(".")):
        return ""
    # Standard address comparison used by common mail providers. Do NOT remove
    # plus addressing or dots: those may identify distinct addresses.
    return local.lower() + "@" + domain


def extract_addresses(value):
    if not isinstance(value, str) or not value:
        return []
    # Header values have already been capped in the IMAP index. Bound the work.
    try:
        parsed = getaddresses([value[:16000]])
    except (ValueError, TypeError, IndexError):
        return []
    result = []
    for _name, address in parsed[:MAX_ADDRESSES]:
        normalized = normalize_address(address)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def partner_key(value):
    addresses = extract_addresses(value)
    return addresses[0] if len(addresses) == 1 else ""
