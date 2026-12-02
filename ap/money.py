"""Money and identifier normalisation. All money is Decimal; never float."""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
AMOUNT_RE = r"-?\(?\d{1,3}(?:[,.]\d{2,3})*(?:[.,]\d{1,2})?\)?|-?\d+(?:\.\d{1,2})?"


def q(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def parse_amount(s: str | None, locale: str = "IN") -> Decimal | None:
    """'1,00,000.00' / '100,000.00' / '1.250,50' (EU) / '(500.00)' -> Decimal. None if unparseable."""
    if s is None:
        return None
    s = s.strip().replace("Rs.", "").replace("INR", "").replace("USD", "").replace("EUR", "").replace(" ", "")
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = s.strip("()-")
    if not s:
        return None
    # decimal comma: '1.250,50' or a lone ',dd' ('49,99'); a lone ',ddd' stays a thousands separator ('1,000')
    if locale == "EU" or re.fullmatch(r"\d{1,3}(\.\d{3})+,\d{1,2}", s) or re.fullmatch(r"\d+,\d{2}", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        v = q(s)
    except InvalidOperation:
        return None
    return -v if neg else v


FOREIGN_MONTHS = {  # Dutch, German, French, Spanish month names -> English, for strptime
    **dict.fromkeys(["januari", "januar", "janvier", "enero"], "january"),
    **dict.fromkeys(["februari", "februar", "février", "fevrier", "febrero"], "february"),
    **dict.fromkeys(["maart", "märz", "marz", "mars", "marzo"], "march"), **dict.fromkeys(["avril", "abril"], "april"),
    **dict.fromkeys(["mei", "mai", "mayo"], "may"), **dict.fromkeys(["juni", "juin", "junio"], "june"),
    **dict.fromkeys(["juli", "juillet", "julio"], "july"), **dict.fromkeys(["augustus", "août", "aout", "agosto"], "august"),
    **dict.fromkeys(["septembre", "septiembre"], "september"), **dict.fromkeys(["oktober", "octobre", "octubre"], "october"),
    **dict.fromkeys(["noviembre"], "november"), **dict.fromkeys(["dezember", "décembre", "decembre", "diciembre"], "december"),
}
DATE_FORMATS_DMY = ["%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%d-%B-%Y"]
DATE_FORMATS_MDY = ["%m-%d-%Y", "%m/%d/%Y", "%Y-%m-%d", "%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%d-%B-%Y"]


def parse_date(s: str | None, locale: str = "IN") -> tuple[date | None, bool]:
    """Returns (date, ambiguous). Ambiguous = both d/m and m/d readings are valid and differ."""
    if not s:
        return None, False
    s = s.strip().rstrip(".")
    s = re.sub(r"(?<=\d)(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)", " ", s)  # OCR "21November2026" -> "21 November 2026"
    s = re.sub(r"(?<=\d)\.(?=\s*[^\W\d_])", "", s)  # German "7. Mai 2014"
    s = re.sub(r"\s+,", ",", s)  # "August 3 , 2014"
    s = re.sub(r"[^\W\d_]+", lambda m: FOREIGN_MONTHS.get(m.group(0).lower(), m.group(0)), s)
    dotted = bool(re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", s))
    if dotted:
        s = s.replace(".", "-")
    # dotted dates (27.11.2026) are day-first by convention everywhere; the US never writes dates with dots
    fmts = DATE_FORMATS_MDY if locale == "US" and not dotted else DATE_FORMATS_DMY
    for f in fmts:
        try:
            d = datetime.strptime(s, f).date()
        except ValueError:
            continue
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-]\d{4}", s)
        amb = bool(m) and int(m.group(1)) <= 12 and int(m.group(2)) <= 12 and m.group(1) != m.group(2)
        return d, amb
    return None, False


def norm_invoice_no(s: str | None) -> str | None:
    """Compact key: INV-2026-001 / INV2026001 / inv 2026 001 -> INV2026001."""
    return re.sub(r"[^A-Z0-9]", "", s.upper()) or None if s else None


def loose_invoice_no(s: str | None) -> str | None:
    """Zero-insensitive key: INV/2026/0042 and INV-2026-042 -> INV202642 (only valid when separators exist)."""
    if not s:
        return None
    return "".join(g.lstrip("0") or "0" if g.isdigit() else g for g in re.findall(r"[A-Z]+|\d+", s.upper())) or None


def norm_po(s: str | None) -> str | None:
    """PO-2026-101 / PO 2026101 / P.O.#2026-101 / 2026-101 -> 2026101. OCR O->0 inside digits."""
    if not s:
        return None
    s = s.upper()
    s = re.sub(r"^\s*P\.?\s*O\.?\s*(NO\.?|NUMBER|REF)?\s*[#:\-]?\s*", "", s)
    s = re.sub(r"(?<=\d)O|O(?=\d)", "0", s)
    return re.sub(r"[^A-Z0-9]", "", s) or None


LEGAL_SUFFIX = r"\b(private|pvt|limited|ltd|llc|inc|incorporated|corp|corporation|co|company|gmbh|plc)\b\.?"


def norm_name(s: str | None) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(LEGAL_SUFFIX, " ", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


if __name__ == "__main__":
    assert parse_amount("1,00,000.00") == Decimal("100000.00")
    assert parse_amount("1.250,50") == Decimal("1250.50")
    assert parse_amount("(500.00)") == Decimal("-500.00")
    assert parse_amount("49,99") == Decimal("49.99") and parse_amount("1,000") == Decimal("1000.00")
    assert parse_amount("43 126.25") == Decimal("43126.25")
    assert loose_invoice_no("INV/2026/0042") == loose_invoice_no("INV-2026-042") == "INV202642"
    assert norm_invoice_no("INV2026001") == norm_invoice_no("INV-2026-001") == "INV2026001"
    assert norm_po("PO-2026-101") == norm_po("P.O.# 2026-101") == norm_po("PO-2O26-101") == "2026101"
    assert norm_name("ABC Technologies Pvt. Ltd.") == norm_name("ABC Technologies") == "abc technologies"
    assert parse_date("05/06/2026") == (date(2026, 6, 5), True)
    assert parse_date("27.11.2026", "US")[0] == date(2026, 11, 27)
    assert parse_date("21November2026")[0] == date(2026, 11, 21)
    assert parse_date("7. Mai 2014")[0] == date(2014, 5, 7) and parse_date("02 Juillet 2015")[0] == date(2015, 7, 2)
    assert parse_date("18-Mar-2025")[0] == date(2025, 3, 18)
    assert parse_date("29 maart 2014")[0] == date(2014, 3, 29) and parse_date("August 3 , 2014")[0] == date(2014, 8, 3)
    print("money ok")
