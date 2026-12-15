import re
KEYWORDS = ("overtime", "extra time", "retirement", "walkover", "draw", "DNP", "void")
def audit(*rules):
    body = " ".join(str(x or "") for x in rules)
    matches = [k for k in KEYWORDS if re.search(r"\b"+re.escape(k)+r"\b",body,re.I)]
    if not body.strip(): return "[!] ORACLE RULE WARNING: rules missing"
    return "[!] ORACLE RULE WARNING: verify " + ", ".join(matches) if matches else ""
