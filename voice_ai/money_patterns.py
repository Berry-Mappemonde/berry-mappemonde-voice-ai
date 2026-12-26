"""French donation patterns shared by the refusal and anti-fraud gates."""

# Both gates fold accents, case and apostrophes before matching. Keep currency
# symbols outside word boundaries so both "20 €" and "20€" match.
_MONEY = r"(?:\b(?:argent|euros?|dollars?|rib|numero de compte|compte bancaire)\b|[€$£])"

FRENCH_DONATION_PATTERNS = (
    r"\bdons?\b(?!'t\b)",  # English "don't" is not a donation.
    r"(?<!\bme )(?<!\bnous )\bdonner\b",
    # "Me/nous donner" needs nearby financial context in either direction.
    # A bare "compte" before the verb can mean "I count on you".
    rf"\bdonner\b.{{0,60}}(?:{_MONEY}|\bcomptes?\b)",
    rf"{_MONEY}.{{0,60}}\bdonner\b",
)
