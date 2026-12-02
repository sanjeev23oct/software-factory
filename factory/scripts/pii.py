"""Personal data, infrastructure data and secrets that should not reach a model or land in code.

    from pii import redact, find
    text, counts = redact(text)        # "[EMAIL-1]", "[IP-2]", "[SECRET-1]" ... in place of the values
    find(text)                         # [(kind, value)] for checking a change
    data_rows(text)                    # how many lines look like pasted table or SQL data
    scan_file(path)                    # {kind: count} in a file, before anything reads it

Structured values only: emails, phone numbers, IP and MAC addresses, Aadhaar and PAN numbers,
card numbers, and secrets in known formats (keys, tokens, passwords in connection strings and
assignments). Checksums (Verhoeff for Aadhaar, Luhn for cards) keep ordinary numbers from
matching. Names and free-text details cannot be recognised this way.
"""

import ipaddress
import re

# Values that are safe by definition: documentation and test ranges, placeholders.
SAFE_EMAIL_DOMAINS = re.compile(r"@(?:[\w-]+\.)*(?:example\.(?:com|org|net)|test|invalid|localhost|example)$", re.I)
SAFE_IPS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "0.0.0.0/32", "255.255.255.255/32", "192.0.2.0/24",
                                               "198.51.100.0/24", "203.0.113.0/24", "::1/128", "::/128", "2001:db8::/32")]

# Secrets, first: a token's characters must not be claimed as a phone number or card. Each value is the
# secret alone (group "v" where there is context), so a redacted message keeps its meaning: "Password=[SECRET-1]".
SECRETS = [
    ("SECRET", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("SECRET", re.compile(r"\b(?:glpat|gldt|glrt|glptt|glcbt)-[\w-]{20,}")),                    # GitLab
    ("SECRET", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,})")),             # GitHub
    ("SECRET", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),                                    # AWS access key
    ("SECRET", re.compile(r"\bsk-(?:ant-|proj-)?[\w-]{32,}")),                                    # Anthropic, OpenAI
    ("SECRET", re.compile(r"\bAIza[\w-]{35}\b")),                                                # Google
    ("SECRET", re.compile(r"\bxox[abprs]-[\w-]{10,}")),                                           # Slack
    ("SECRET", re.compile(r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}")),                      # a signed JWT
    # user:password@ in a URL: postgres://app:S3cret@db:5432
    ("SECRET", re.compile(r"\b[a-z][\w+.-]*://[^\s:/@]+:(?P<v>[^\s@/]{3,})@")),
    # Password=...; in a connection string
    ("SECRET", re.compile(r"(?i)(?:^|[;\s\"'])(?:password|pwd)\s*=\s*(?P<v>[^;'\"\s]{3,})")),
    # password: "...", api_key = '...', "clientSecret": "..." (a quoted value)
    ("SECRET", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|"
                          r"auth[_-]?token|access[_-]?token|token)[\"']?\s*[:=]\s*(?P<q>[\"'])(?P<v>[^\"'\s]{6,})(?P=q)")),
    # "my password is Xyz123", "password: Xyz123" in a message
    ("SECRET", re.compile(r"(?i)\bpassw(?:or)?d\s*(?:is|:|=)\s*(?P<v>[^\s\"']{6,})")),
]

PATTERNS = SECRETS + [
    ("EMAIL", re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w-])")),
    ("CARD", re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")),
    ("AADHAAR", re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")),
    ("PHONE", re.compile(r"(?<![\w+])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")),
    ("PAN", re.compile(r"(?<![A-Z0-9])[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z](?![A-Z0-9])")),
    ("MAC", re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")),
    # Cisco's format, as switches print it: 3c52.821a.2b3c
    ("MAC", re.compile(r"(?<![0-9A-Fa-f.])[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}(?![0-9A-Fa-f.])")),
    # Twelve bare hex digits look like hashes and ids too, so only right after the word MAC.
    ("MAC", re.compile(r"(?i)\bmac(?:\s*(?:address|addr|id))?\s*[:=-]?\s*(?P<v>[0-9a-f]{12})(?![0-9a-f])")),
    # IPv4, also with a port (10.1.2.3:5432); a full stop that ends the sentence is not part of it.
    ("IP", re.compile(r"(?<![\w.:])(?:\d{1,3}\.){3}\d{1,3}(?!\w)(?!\.\w)(?!:[^\d])")),
    # IPv6, compressed forms too (fe80::1); the address check below decides what is one.
    ("IP", re.compile(r"(?<![\w:.])(?=[0-9A-Fa-f:]*\d)(?=[0-9A-Fa-f]*:[0-9A-Fa-f]*:)[0-9A-Fa-f:]{3,39}(?![\w:])(?!\.\w)")),
]

_VERHOEFF_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
               [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
               [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
               [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VERHOEFF_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
               [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
               [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _verhoeff(digits):
    c = 0
    for i, d in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(d)]]
    return c == 0


def _luhn(digits):
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


# Values in examples and templates that only look like secrets.
PLACEHOLDER = re.compile(r"^(?:[$%<{\[]|\*+$|x+$)|example|placeholder|changeme|change_me|your[_-]|redacted|dummy|"
                         r"^(?:password|secret|token|none|null|true|false|string|undefined)$", re.I)


def _real(kind, value):
    """False for matches that are not what they look like: versions, test values, bad checksums."""
    digits = re.sub(r"\D", "", value)
    if kind == "SECRET":
        if value.startswith("-----BEGIN"):
            return True
        code = re.search(r"[(\[]", value) or re.match(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$", value)   # request.Password
        if PLACEHOLDER.search(value) or code:
            return False
        # A long value from a token format, or a short one with a digit or symbol, as real passwords have.
        return len(value) >= 20 or bool(re.search(r"\d|[^\w.]", value))
    if kind == "EMAIL":
        return not SAFE_EMAIL_DOMAINS.search(value)
    if kind == "CARD":
        return 13 <= len(digits) <= 19 and _luhn(digits) and len(set(digits)) > 2
    if kind == "AADHAAR":
        return len(digits) == 12 and _verhoeff(digits)
    if kind == "IP":
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return False
        return not any(address in net for net in SAFE_IPS if net.version == address.version)
    if kind == "MAC":
        return value.lower() not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff")
    return True


def find(text, allow=(), secrets=True):
    """[(kind, value)] in the order they appear, skipping values matching any `allow` pattern. `secrets=False`
    leaves secrets to a dedicated scanner (the security gate's gitleaks)."""
    found, taken = [], []
    for kind, pattern in (PATTERNS if secrets else PATTERNS[len(SECRETS):]):
        for m in pattern.finditer(text):
            # A pattern may match context (the word "MAC") as well; group "v" is then the value itself.
            group = "v" if "v" in pattern.groupindex else 0
            start, end = m.start(group), m.end(group)
            if any(start < e and s < end for s, e in taken):
                continue   # already claimed by a more specific kind
            value = m.group(group).strip()
            if not _real(kind, value):
                continue
            # An allowed value still claims its text, so a smaller pattern can't match inside it (an allowed card
            # number must not come back as an Aadhaar number, nor an allowed password as part of an email).
            taken.append((start, end))
            if not any(re.search(a, value) for a in allow):
                found.append((start, kind, value))
    return [(kind, value) for _, kind, value in sorted(found)]


def redact(text, allow=()):
    """(text with each value replaced by a numbered placeholder, {kind: count})."""
    names, counts = {}, {}
    for kind, value in find(text, allow):
        if value not in names:
            counts[kind] = counts.get(kind, 0) + 1
            names[value] = "[{}-{}]".format(kind, counts[kind])
    for value in sorted(names, key=len, reverse=True):
        text = text.replace(value, names[value])
    return text, counts


def describe(counts):
    labels = {"SECRET": "secret (password, key or token)", "EMAIL": "email", "PHONE": "phone number", "IP": "IP address", "MAC": "MAC address",
              "AADHAAR": "Aadhaar number", "PAN": "PAN", "CARD": "card number"}
    plural = lambda word: ("secrets (passwords, keys or tokens)" if word.startswith("secret ") else
                           word + ("es" if word.endswith("s") else "s"))
    return ", ".join("{} {}".format(n, labels.get(k, k.lower()) if n == 1 else plural(labels.get(k, k.lower())))
                     for k, n in sorted(counts.items()))


ROW_DELIMITERS = ("\t", "|", ",", ";")
SQL_ROW = re.compile(r"^\s*(?:insert\s+into\b.*\bvalues\b|\(\s*(?:\d+|'[^']*'|null)\s*,.*\)\s*[,;]?\s*$)", re.I)


def data_rows(text):
    """How many lines of `text` look like pasted records: SQL INSERT rows, or the longest run of lines that share
    a delimiter (tab, |, comma, semicolon) used the same number of times, at least twice, as query results and
    spreadsheets come out. Code rarely does that for many lines in a row."""
    lines = [line for line in text.splitlines() if line.strip()]
    best = sum(1 for line in lines if SQL_ROW.match(line))
    for delimiter in ROW_DELIMITERS:
        run, width = 0, None
        for line in lines:
            if set(line.strip()) <= set("-+=|: "):
                continue   # a table's rule line, "----+----"
            count = line.count(delimiter)
            if count >= 2 and count == width:
                run += 1
            else:
                run, width = (1, count) if count >= 2 else (0, None)
            best = max(best, run)
    return best


def scan_file(path, allow=(), limit=2_000_000):
    """{kind: count} of what `find` sees in a text file; {} for a binary, missing or very large file."""
    try:
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError:
        return {}
    if len(data) > limit or b"\0" in data[:8192]:
        return {}
    counts = {}
    for kind, _ in find(data.decode("utf-8", "replace"), allow):
        counts[kind] = counts.get(kind, 0) + 1
    return counts
