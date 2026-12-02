"""Data contracts between slots. Every slot reads and writes these; nothing else crosses a slot boundary."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any


class Decision(str, Enum):
    APPROVED = "APPROVED"            # eligible for payment run (not paid)
    NEEDS_REVIEW = "NEEDS_REVIEW"    # human decision needed
    AWAITING_INFO = "AWAITING_INFO"  # vendor/procurement must supply evidence
    BLOCKED = "BLOCKED"              # hard control failed
    DUPLICATE = "DUPLICATE"          # confirmed duplicate
    FAILED = "PROCESSING_FAILED"     # technical failure; never defaults to approval


SEVERITY_ORDER = [Decision.FAILED, Decision.BLOCKED, Decision.DUPLICATE, Decision.AWAITING_INFO,
                  Decision.NEEDS_REVIEW, Decision.APPROVED]


@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = 1.0


@dataclass
class Page:
    number: int                 # 1-based within the file
    modality: str               # NATIVE | SCANNED
    words: list[Word] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    line_conf: list[float] = field(default_factory=list)
    hidden_text: list[str] = field(default_factory=list)  # invisible spans removed by the sentinel
    image_png: bytes | None = None


@dataclass
class Document:
    """One logical document (an invoice may span pages; a file may hold several)."""
    file_name: str
    file_sha256: str
    pages: list[Page]
    segment: str = ""           # e.g. "pages 2-3 of 3"
    flags: list[str] = field(default_factory=list)
    pdf_bytes: bytes = field(default=b"", repr=False)  # source file, for leaves that need page images

    @property
    def text(self) -> str:
        return "\n".join(f"[page {p.number}]\n" + "\n".join(p.lines) for p in self.pages)


@dataclass
class Evidence:
    value: Any
    quote: str = ""
    page: int = 0
    conf: float = 0.0           # extractor's own confidence
    calibrated: float | None = None  # set by SP4


@dataclass
class LineItem:
    description: str
    qty: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
    sku: str | None = None
    page: int = 0
    conf: float = 1.0


@dataclass
class Invoice:
    doc_type: str = "INVOICE"   # INVOICE | PROFORMA | QUOTATION | STATEMENT | CREDIT_NOTE
    fields: dict[str, Evidence] = field(default_factory=dict)
    lines: list[LineItem] = field(default_factory=list)
    tax_inclusive: bool = False
    extractor: str = ""
    warnings: list[str] = field(default_factory=list)  # extractor-level notes surfaced as WARN findings

    def v(self, name: str, default=None):
        e = self.fields.get(name)
        return default if e is None or e.value is None else e.value


# Field names used across slots
FIELDS = ["vendor_name", "vendor_tax_id", "bank_account", "bill_to", "invoice_number", "invoice_date", "due_date",
          "billing_period", "currency", "po_refs", "subtotal", "tax_amount", "tax_rate", "discount", "freight",
          "total", "previous_balance", "amount_due"]
CRITICAL = ["vendor_name", "invoice_number", "invoice_date", "total"]


@dataclass
class Finding:
    stage: str
    code: str
    status: str                 # PASS | WARN | FAIL | INFO
    outcome: Decision | None    # what this finding forces if FAIL (None = informational)
    message: str
    data: dict = field(default_factory=dict)
    route_to: str | None = None


@dataclass
class Context:
    """Everything one invoice run accumulates. The trace is the audit record."""
    doc: Document
    invoice: Invoice | None = None
    vendor: dict | None = None
    po: dict | None = None
    po_match_type: str = "NONE"         # EXPLICIT | IMPLIED | NONE
    po_candidates: list[dict] = field(default_factory=list)
    net_amount: Decimal | None = None   # tax-normalised comparable amount
    findings: list[Finding] = field(default_factory=list)
    stage_log: list[dict] = field(default_factory=list)
    decision: Decision | None = None
    route_to: str | None = None
    explanation: str = ""
    fixes: list[str] = field(default_factory=list)
    invoice_id: int | None = None

    def add(self, stage, code, status, message, outcome=None, route_to=None, **data):
        self.findings.append(Finding(stage, code, status, outcome, message, data, route_to))
