"""
currency.py
Static FX rates (Jan 2025 approximations) for Latin American currencies → USD.
In production these would be fetched from an FX API (e.g., Open Exchange Rates).
"""

FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "MXN": 1 / 17.50,
    "BRL": 1 / 5.05,
    "COP": 1 / 4050.0,
    "ARS": 1 / 1000.0,
    "CLP": 1 / 905.0,
    "PEN": 1 / 3.82,
    "UYU": 1 / 40.5,
}

SUPPORTED_CURRENCIES = set(FX_TO_USD.keys())


def to_usd(amount: float, currency: str) -> float:
    """Convert *amount* in *currency* to USD. Raises ValueError for unknown currencies."""
    currency = currency.upper().strip()
    if currency not in FX_TO_USD:
        raise ValueError(f"Unsupported currency: {currency}")
    return round(amount * FX_TO_USD[currency], 6)


def format_usd(amount: float) -> str:
    return f"${amount:,.2f}"
