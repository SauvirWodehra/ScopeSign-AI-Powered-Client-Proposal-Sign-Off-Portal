"""Small helpers shared across modules."""
import datetime as dt
import re
import secrets
import unicodedata

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "INR": "\u20b9",
    "CAD": "CA$", "AUD": "A$", "JPY": "\u00a5", "CHF": "CHF ", "SGD": "S$",
}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def format_money(amount: float, currency: str) -> str:
    symbol = CURRENCY_SYMBOLS.get(currency.upper())
    text = "{:,.2f}".format(float(amount))
    if symbol:
        return symbol + text
    return "{} {}".format(currency.upper(), text)


def slugify(text: str, max_len: int = 48) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    text = text[:max_len].strip("-")
    return text or "proposal"


def random_suffix(n: int = 4) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))
