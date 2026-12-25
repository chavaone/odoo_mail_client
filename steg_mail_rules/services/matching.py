"""Pure, bounded condition evaluation; no regex or executable configuration."""


def matches(values, operator, expected):
    value = expected.casefold().strip()
    candidates = [str(x or "").casefold().strip() for x in values]
    if operator == "equals":
        return any(x == value for x in candidates)
    if operator == "contains":
        return any(value in x for x in candidates)
    if operator == "starts":
        return any(x.startswith(value) for x in candidates)
    if operator == "ends":
        return any(x.endswith(value) for x in candidates)
    return False


def combines(results, logic):
    if not results:
        return False
    return all(results) if logic == "all" else any(results) if logic == "any" else False


def plan_actions(rules):
    """Later matching flags win; first move is terminal for the source UID."""
    result = {"seen": None, "star": None, "move": False, "matched": [], "classifications": []}
    for rule in rules:
        result["matched"].append(rule["name"])
        local = rule.get("classification") or {}
        if local.get("add") or local.get("remove") or local.get("state") is not None or (
                "responsible" in local and local.get("responsible") is not None):
            result["classifications"].append(local)
        if rule.get("seen") is not None:
            result["seen"] = rule["seen"]
        if rule.get("star") is not None:
            result["star"] = rule["star"]
        if rule.get("move"):
            result["move"] = rule["move"]
            break
        if rule.get("stop"):
            break
    return result
