"""SP4: per-field confidence and the confidence gate.
Leaves: self (T4.2 extractor-reported), agreement (T4.5 two independent parses must agree), LLM-based (T4.1/4.3/4.4: need API).
Gates: fixed threshold, dollar-weighted (T4.8 / research B2)."""
import math
from decimal import Decimal

from .ingest import Unavailable
from .models import CRITICAL, Context, Decision

GATED = ["invoice_number", "invoice_date", "total"]


def conf_self(ctx: Context, secondary=None):
    for ev in ctx.invoice.fields.values():
        ev.calibrated = ev.conf


def conf_agreement(ctx: Context, secondary=None):
    """Two parsers (PyMuPDF words vs Docling layout, or OCR) + same extractor. Agreement is strong, free evidence."""
    if secondary is None:
        raise Unavailable("agreement needs a secondary parse")
    for k, ev in ctx.invoice.fields.items():
        other = secondary.fields.get(k)
        if other is None or other.value is None:
            ev.calibrated = round(ev.conf * 0.8, 3)
        elif str(other.value).replace(" ", "") == str(ev.value).replace(" ", ""):
            ev.calibrated = max(ev.conf, 0.97)
        else:
            ev.calibrated = 0.4
            ctx.add("confidence", "PARSER_DISAGREEMENT", "WARN", f"{k}: '{ev.value}' vs '{other.value}' from second parser.")


def conf_llm(ctx, secondary=None):
    raise Unavailable("T4.1/T4.3/T4.4 (logprobs, self-consistency, Hunter-Mapper) need an LLM API key")


CONFIDENCE = {"self": conf_self, "agreement": conf_agreement, "llm": conf_llm}


def threshold(gate: str, net: Decimal | None, base: float) -> float:
    if gate == "dollar" and net:  # more money at stake -> more certainty required
        return min(0.97, max(base, base + 0.05 * math.log10(max(float(net), 1) / 10000)))
    return base


def gate(ctx: Context, gate_name: str, base: float):
    t = threshold(gate_name, ctx.net_amount, base)
    low = [(k, ctx.invoice.fields[k]) for k in GATED if k in ctx.invoice.fields and (ctx.invoice.fields[k].calibrated or 0) < t]
    for k, ev in low:
        ctx.add("confidence", "LOW_CONFIDENCE", "FAIL", f"{k} = '{ev.value}' read with confidence {ev.calibrated:.2f} (< {t:.2f}); verify on page {ev.page}.",
                Decision.NEEDS_REVIEW, "ap_clerk", field=k)
    if not low:
        ctx.add("confidence", "CONFIDENCE_OK", "PASS", f"Critical fields at or above {t:.2f}.")
