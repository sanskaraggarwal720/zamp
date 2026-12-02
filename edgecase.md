# **PS-1: Invoice Processing — Deep Edge Case Analysis**

After going through Zamp's candidate guide, I think the biggest mistake would be treating PS-1 as simply an **OCR + invoice extraction + purchase order matching problem**.

The actual challenge is building an automated **Accounts Payable (AP) decision-making system** that understands when an invoice should be approved, when it should be held, when it requires human intervention, and when approving it could cause financial loss.

On page 3, Zamp explicitly mentions several complications:

- Scanned versus machine-readable PDFs.
- Itemised versus bundled line items.
- Embedded versus separately mentioned taxes.
- Explicit versus implied purchase order references.
- Missing critical invoice information.
- Multiple invoices against a single PO.
- Amount discrepancies and tolerance thresholds.
- Approved vendor verification and duplicate detection.

They also specifically ask you to build **2–4 non-trivial edge cases** that demonstrate the flexibility of your decision-making logic.&#x20;

ASA Case Study — Candidate Guide.pdf



I would first explore the entire problem space, then select four scenarios that demonstrate different dimensions of intelligence rather than four variations of the same problem.

# **1. Identify every possible failure point**

Before identifying edge cases, we need to understand the complete operational workflow.

01

**Invoice ingestion**

Receive and identify the document

02

**Document extraction**

PDF parsing, OCR and AI-based extraction

03

**Data normalization**

Standardize dates, amounts, currencies and identifiers

04

**Invoice validation**

Check completeness and internal mathematical consistency

05

**Vendor verification**

Validate supplier against approved vendor records

06

**Duplicate detection**

Check current invoice against historical invoices

07

**PO identification**

Find the correct purchase order or candidate orders

08

**Financial reconciliation**

Compare quantities, prices, taxes and line items

09

**Historical reconciliation**

Check previous invoices and remaining PO balance

10

**Decision engine**

Approve, hold, block or request human review

11

**Audit and state update**

Record evidence, decision and committed PO balance

Every stage introduces different edge cases. Some are technical failures, some are genuine business exceptions, and some are financial risks.

The following analysis extends beyond the examples explicitly mentioned in the guide. The thresholds, statuses and business rules are proposed design choices, not Zamp's actual internal policies.

# **2. Comprehensive edge case inventory**

I will classify cases according to their business impact:

- Critical — Could cause incorrect payments, fraud or significant financial loss.
- High — Could result in an incorrect approval, rejection or operational delay.
- Medium — Primarily affects automation reliability and manual workload.

These are qualitative risk estimates, not measured statistics.

## **Category A — PDF and document ingestion**

| ID  | Edge case                                       | Expected system behaviour                                     | Impact   |
| --- | ----------------------------------------------- | ------------------------------------------------------------- | -------- |
| A1  | Completely scanned PDF                          | Switch to OCR automatically                                   | High     |
| A2  | PDF contains both scanned and digital pages     | Select extraction method per page                             | High     |
| A3  | Blurry or low-resolution scan                   | Flag unreliable fields for verification                       | High     |
| A4  | Invoice rotated by 90° or 180°                  | Correct orientation before extraction                         | Medium   |
| A5  | Password-protected PDF                          | Request an accessible copy                                    | Medium   |
| A6  | Corrupted PDF                                   | Record failure and request resubmission                       | Medium   |
| A7  | Multiple invoices inside a single PDF           | Identify document boundaries and process separately           | Critical |
| A8  | Single invoice spread across multiple pages     | Combine all relevant line items without duplication           | High     |
| A9  | Invoice contains supporting documents           | Separate invoice from delivery receipts and other attachments | High     |
| A10 | Quotation or proforma invoice submitted instead | Identify document type and prevent payment approval           | Critical |
| A11 | Vendor statement submitted as an invoice        | Route for document classification review                      | High     |
| A12 | Hidden PDF text differs from visible invoice    | Detect conflicting extraction evidence                        | Critical |

### **Interesting scenario: multiple invoices in one PDF**

Suppose a vendor emails a three-page PDF.

Page 1

INV-101

₹25,000

Invoice A

Page 2

INV-102

₹40,000

Invoice B

Page 3

INV-102

Line items

Continuation

**Invoice A**\
₹25,000

Page 1

**Invoice B**\
₹40,000

Pages 2–3

A naive extraction system might combine everything into one invoice or process page 3 twice.

Your system should recognize invoice boundaries instead of assuming that one PDF always represents one invoice.

## **Category B — Extraction and interpretation**

These are particularly important because an LLM can produce a perfectly valid JSON response containing completely incorrect information.

| ID  | Edge case                                              | Expected system behaviour                                              | Impact   |
| --- | ------------------------------------------------------ | ---------------------------------------------------------------------- | -------- |
| B1  | Invoice number missing                                 | Request missing information                                            | High     |
| B2  | Invoice date missing                                   | Hold for clarification                                                 | High     |
| B3  | Total amount missing                                   | Calculate an indicative total, but do not treat it as vendor-confirmed | High     |
| B4  | Multiple dates present                                 | Distinguish invoice, delivery, due and PO dates                        | High     |
| B5  | Multiple reference numbers                             | Distinguish invoice number, PO number and quotation number             | High     |
| B6  | OCR confuses `O` and `0`                               | Verify identifier against source and master data                       | High     |
| B7  | OCR reads ₹10,000 as ₹100,000                          | Cross-check line items and totals                                      | Critical |
| B8  | Subtotal extracted as final total                      | Validate amount semantics                                              | Critical |
| B9  | Bill-to company extracted as vendor                    | Verify seller and buyer separately                                     | High     |
| B10 | Repeated headers interpreted as line items             | Identify table structure and remove header repetition                  | High     |
| B11 | AI invents a missing invoice number                    | Require source evidence for extracted values                           | Critical |
| B12 | Handwritten corrections override printed amount        | Flag conflicting values for human review                               | Critical |
| B13 | Invoice contains multiple grand totals                 | Distinguish current invoice amount from outstanding balance            | Critical |
| B14 | Multilingual invoice                                   | Use supported extraction or route for review                           | Medium   |
| B15 | Invoice text attempts to instruct the AI to approve it | Treat document contents as untrusted data                              | Critical |

### **A particularly subtle case: outstanding balance versus invoice amount**

Suppose an invoice contains:

| Field                        | Amount  |
| ---------------------------- | ------- |
| Previous outstanding balance | ₹45,000 |
| Current invoice subtotal     | ₹20,000 |
| Current invoice tax          | ₹3,600  |
| Current invoice total        | ₹23,600 |
| Total amount due             | ₹68,600 |

An extraction model could incorrectly select ₹68,600 as the invoice amount because it is the largest, most prominent number on the document.

If the previous invoice is already recorded in the AP system, this could result in double counting or duplicate payment.

**Solution:** Extract current invoice total, previous balance, tax and total amount due as separate fields. Reconcile only the current invoice amount against the relevant PO.

## **Category C — Data normalization**

| ID  | Edge case                                        | Expected system behaviour                              | Impact   |
| --- | ------------------------------------------------ | ------------------------------------------------------ | -------- |
| C1  | `₹1,00,000` versus `100,000.00`                  | Convert to a common numeric representation             | Medium   |
| C2  | `1.250,50` versus `1,250.50`                     | Resolve locale-specific number formatting              | High     |
| C3  | `05/06/2026` has ambiguous date format           | Resolve using vendor locale or ask for clarification   | High     |
| C4  | `INV-00123` versus `INV00123`                    | Use normalized identifiers for candidate detection     | High     |
| C5  | Invoice identifiers differ only by leading zeros | Check vendor numbering conventions before merging      | High     |
| C6  | Vendor uses `Pvt Ltd` versus `Private Limited`   | Normalize aliases and verify vendor identity           | High     |
| C7  | USD invoice against INR PO                       | Apply an explicitly defined currency policy or hold    | Critical |
| C8  | PO uses boxes; invoice uses individual units     | Apply a verified unit conversion                       | High     |
| C9  | Negative amount represented using parentheses    | Interpret according to document type                   | High     |
| C10 | Floating-point precision discrepancy             | Use decimal arithmetic and currency-specific precision | Medium   |

### **Example: unit-of-measure mismatch**

| Field      | Purchase order | Invoice    |
| ---------- | -------------- | ---------- |
| Quantity   | 10 boxes       | 100 pieces |
| Unit price | ₹1,000/box     | ₹100/piece |
| Total      | ₹10,000        | ₹10,000    |

A strict numerical comparison would flag a quantity mismatch.

However, if the vendor's product master confirms that one box contains ten pieces, both records are equivalent.

This demonstrates why **semantic and contextual reconciliation** matters more than simply comparing numbers.

## **Category D — Vendor verification and fraud detection**

| ID  | Edge case                                               | Expected system behaviour                            | Impact   |
| --- | ------------------------------------------------------- | ---------------------------------------------------- | -------- |
| D1  | Vendor not present in approved vendor list              | Block automatic approval                             | Critical |
| D2  | Previously approved vendor is now inactive              | Hold according to vendor policy                      | High     |
| D3  | Two vendors have similar company names                  | Verify unique vendor ID or registration details      | Critical |
| D4  | Vendor name matches but tax identifier differs          | Flag identity inconsistency                          | Critical |
| D5  | Invoice references a PO belonging to another vendor     | Block approval                                       | Critical |
| D6  | Vendor bank account differs from approved master        | Require independent verification                     | Critical |
| D7  | Vendor requests payment to a third-party account        | Escalate to authorized reviewer                      | Critical |
| D8  | Vendor invoice sent from an unexpected email domain     | Flag for verification if email metadata is available | High     |
| D9  | Vendor has changed its legal name                       | Verify against authorized master data                | High     |
| D10 | Correct vendor but wrong purchasing legal entity        | Hold for correction                                  | High     |
| D11 | Invoice looks genuine but no authorized purchase exists | Hold or route through non-PO approval process        | Critical |

### **Important scenario: everything matches except bank details**

### **Invoice verification**

Vendor name

Matched

Invoice number

Matched

Purchase order

Matched

Invoice amount

Matched

Tax calculation

Matched

Bank account

Mismatch

Approved account

**XXXX 4821**

Invoice account

**XXXX 7392**

**Decision: Block automatic approval**

Verify changed banking instructions through an independently trusted vendor contact.

This is a strong business case because technically the invoice is almost perfect, yet it cannot be approved safely.

However, banking verification is an extension to the provided PS-1 scope, so I would treat it as an additional safeguard rather than make it the central feature.

## **Category E — Duplicate invoice detection**

This is one of the highest-value categories because invoice duplication can directly result in double payment.

| ID  | Edge case                                                   | Expected system behaviour                            | Impact   |
| --- | ----------------------------------------------------------- | ---------------------------------------------------- | -------- |
| E1  | Exact same PDF uploaded twice                               | Detect using file hash                               | Critical |
| E2  | Same invoice uploaded with a different filename             | Detect using business identifiers                    | Critical |
| E3  | Same invoice regenerated as another PDF                     | Detect despite different file hash                   | Critical |
| E4  | Same invoice scanned and uploaded again                     | Detect through extracted fields                      | Critical |
| E5  | Invoice number formatting changes                           | Flag normalized identifier match                     | Critical |
| E6  | Same invoice number but modified amount                     | Flag a potential correction or suspicious duplicate  | Critical |
| E7  | Same amount and vendor but different genuine invoices       | Avoid false duplicate rejection                      | High     |
| E8  | Two different vendors use the same invoice number           | Treat them as separate invoices                      | High     |
| E9  | Recurring monthly invoices have similar line items          | Use date, billing period and invoice identity        | High     |
| E10 | Previously rejected invoice is resubmitted after correction | Support controlled resubmission                      | High     |
| E11 | Corrected invoice replaces an approved invoice              | Require reversal or authorized adjustment            | Critical |
| E12 | Duplicate invoices arrive simultaneously                    | Use atomic duplicate checks and database constraints | Critical |
| E13 | Invoice already paid is submitted again                     | Prevent repeat approval                              | Critical |
| E14 | Invoice numbering restarts each financial year              | Apply vendor-specific identity rules                 | High     |
| E15 | Credit note resembles an existing invoice                   | Distinguish credit note from duplicate invoice       | High     |

### **Why a single duplicate detection rule will fail**

Consider an existing invoice:

| Field          | Original         |
| -------------- | ---------------- |
| Vendor         | ABC Technologies |
| Invoice number | INV-2026-001     |
| Amount         | ₹50,000          |
| Date           | 15 November 2026 |
| PO             | PO-101           |

Now consider these incoming documents:

| Incoming invoice                                            | Correct interpretation    |
| ----------------------------------------------------------- | ------------------------- |
| Same PDF                                                    | Exact duplicate           |
| `INV2026001`, same details                                  | Likely duplicate          |
| `INV-2026-001`, ₹52,000                                     | Conflicting revision      |
| Different vendor, same invoice number                       | Not necessarily duplicate |
| Same vendor and amount, new month and number                | Potentially legitimate    |
| Same vendor, new number, identical billing period and items | Suspected duplicate       |
| Same invoice previously rejected for missing information    | Controlled resubmission   |

A mature solution should distinguish between **confirmed duplicate, suspected duplicate, legitimate recurring invoice and corrected invoice**.

It should not simply return duplicate or not duplicate.

## **Category F — Purchase order identification**

This is probably the category where you have the most opportunity to demonstrate AI-based reasoning.

| ID  | Edge case                                             | Expected system behaviour                                  | Impact   |
| --- | ----------------------------------------------------- | ---------------------------------------------------------- | -------- |
| F1  | PO number completely missing                          | Retrieve plausible PO candidates                           | High     |
| F2  | PO number contains a typo                             | Find likely matches without blindly approving              | High     |
| F3  | OCR incorrectly extracts PO number                    | Validate against source evidence and PO records            | High     |
| F4  | Multiple POs have identical values                    | Use other contextual signals                               | Critical |
| F5  | Invoice explicitly references multiple POs            | Allocate line items across POs                             | High     |
| F6  | Correct PO number but incorrect vendor                | Block approval                                             | Critical |
| F7  | Correct vendor but wrong PO reference                 | Flag inconsistency instead of silently substituting        | Critical |
| F8  | PO was cancelled                                      | Block approval                                             | High     |
| F9  | PO was already fully consumed or closed               | Prevent additional allocation                              | Critical |
| F10 | PO exists but is not yet approved                     | Hold invoice                                               | High     |
| F11 | Invoice date precedes PO date                         | Apply retrospective PO policy                              | High     |
| F12 | PO has been amended                                   | Use the authorized applicable version                      | High     |
| F13 | Vendor has several open POs with overlapping products | Rank candidates using line items and supporting references | High     |
| F14 | Invoice references delivery order instead of PO       | Resolve through a trusted reference mapping                | High     |
| F15 | Legitimate expense does not require a PO              | Route through separate non-PO workflow                     | High     |
| F16 | PO spreadsheet is outdated                            | Avoid approval based on unreliable data                    | Critical |

### **Complex scenario: missing PO number with multiple possible matches**

The incoming invoice contains:

| Field            | Value                  |
| ---------------- | ---------------------- |
| Vendor           | Tech Solutions Pvt Ltd |
| Description      | Enterprise laptop      |
| Quantity         | 10                     |
| Unit price       | ₹50,000                |
| Total before tax | ₹5,00,000              |
| PO reference     | Missing                |

The procurement system contains four purchase orders.

### **Candidate PO comparison**

**PO-101**

₹5,00,000 · 10 laptops

Vendor, product, quantity and amount match

**PO-102**

₹5,00,000 · 10 monitors

Vendor and amount match; product mismatch

**PO-103**

₹5,00,000 · 10 laptops

Vendor, product, quantity and amount match

**PO-104**

₹5,00,000 · 10 laptops

Different vendor; excluded

**Decision: Human review required**

PO-101 and PO-103 are equally plausible. Additional evidence is required.

The key insight is that **finding a highly relevant PO is not necessarily the same as finding the correct PO**.

Your system should recognize ambiguity rather than force a match. The bars above illustrate matching signals, not calibrated probabilities.

Possible additional signals include delivery address, department, delivery dates, order confirmation references, SKU, project code and remaining PO capacity.

## **Category G — Line-item reconciliation**

An invoice matching the PO grand total does not necessarily mean the invoice is correct.

| ID  | Edge case                                                       | Expected system behaviour                                     | Impact   |
| --- | --------------------------------------------------------------- | ------------------------------------------------------------- | -------- |
| G1  | Total matches but product is different                          | Flag item mismatch                                            | Critical |
| G2  | Total matches but quantities differ                             | Compare line-level quantities                                 | High     |
| G3  | Total matches but unit prices differ                            | Identify offsetting discrepancies                             | Critical |
| G4  | Invoice contains additional unauthorized items                  | Flag extra line items                                         | High     |
| G5  | Invoice contains fewer items than PO                            | Assess as possible partial billing                            | High     |
| G6  | PO descriptions differ semantically from invoice descriptions   | Perform controlled semantic matching                          | High     |
| G7  | Vendor bundles multiple products into one line                  | Perform group-level reconciliation if supported by evidence   | High     |
| G8  | PO has one bundled item but invoice itemizes it                 | Aggregate authorized components                               | High     |
| G9  | Same product appears multiple times                             | Aggregate quantities carefully                                | High     |
| G10 | Product model differs slightly                                  | Validate exact SKU or authorized substitution                 | Critical |
| G11 | Unit prices include tax in one record but exclude it in another | Normalize tax basis                                           | High     |
| G12 | Quantity multiplied by unit price differs from line total       | Verify discounts and adjustments; flag unexplained difference | High     |
| G13 | Invoice includes free samples                                   | Allow zero-value items only under defined policy              | Medium   |
| G14 | Service invoice lacks measurable quantity                       | Reconcile using contract period or milestone                  | High     |
| G15 | Goods invoiced but not received                                 | Hold if receipt-based approval is required                    | Critical |

### **A very strong edge case: offsetting price discrepancies**

### **Purchase order versus invoice**

| Item      | PO amount     | Invoice       | Variance |
| --------- | ------------- | ------------- | -------- |
| Laptops   | ₹4,00,000     | ₹4,50,000     | +₹50,000 |
| Monitors  | ₹1,00,000     | ₹50,000       | −₹50,000 |
| **Total** | **₹5,00,000** | **₹5,00,000** | ₹0       |

Grand total verification

Passed

Line-item verification

Failed

**Decision: Hold for price discrepancy review**

A naive system approves the invoice because the totals are identical.

Your system detects that the individual line prices are unauthorized. This matters for cost allocation, procurement compliance, asset accounting and financial controls, even when there is no immediate net overpayment.

## **Category H — Taxes, discounts and financial arithmetic**

| ID  | Edge case                                       | Expected system behaviour                             | Impact   |
| --- | ----------------------------------------------- | ----------------------------------------------------- | -------- |
| H1  | PO amount excludes tax but invoice includes tax | Compare equivalent net or gross amounts               | High     |
| H2  | Tax is embedded in unit price                   | Separate net amount where evidence permits            | High     |
| H3  | Multiple tax rates across line items            | Reconcile taxes individually                          | High     |
| H4  | Tax amount calculated incorrectly               | Flag arithmetic discrepancy                           | High     |
| H5  | Tax charged twice                               | Detect duplicate tax inclusion                        | Critical |
| H6  | Invoice-level discount                          | Account for discount before comparing payable amounts | High     |
| H7  | Line-level discounts                            | Reconcile effective unit prices                       | High     |
| H8  | Freight or delivery charges added               | Check whether authorized by PO                        | High     |
| H9  | Additional handling or processing fees          | Flag unauthorized charges                             | High     |
| H10 | Currency rounding difference                    | Apply documented rounding policy                      | Medium   |
| H11 | Withholding or retention amount deducted        | Distinguish gross liability from net payment          | High     |
| H12 | Advance payment already made                    | Account for previous settlement where applicable      | Critical |
| H13 | Tax-exempt or zero-rated item                   | Validate using configured tax information             | High     |
| H14 | Early payment discount displayed                | Distinguish conditional discount from invoice total   | Medium   |
| H15 | Invoice total does not equal sum of components  | Prevent approval until reconciled                     | Critical |

### **Scenario: tax-inclusive invoice creates a false mismatch**

Suppose the purchase order contains:

| Field           | PO        | Invoice   |
| --------------- | --------- | --------- |
| Base amount     | ₹1,00,000 | ₹1,00,000 |
| Tax             | Excluded  | ₹18,000   |
| Displayed total | ₹1,00,000 | ₹1,18,000 |

A naive system calculates an 18% mismatch and rejects the invoice.

A better system identifies that both documents have the same net purchase value. If the tax is authorized and the arithmetic is correct, the invoice can pass reconciliation.

The 18% rate is an illustrative test configuration, not an assumption that every invoice uses this tax rate.

## **Category I — Partial invoices and cumulative PO consumption**

This is arguably the most important business-logic category in PS-1.

The problem statement explicitly mentions that a vendor may split a purchase order into multiple invoices.&#x20;

ASA Case Study — Candidate Guide.pdf



| ID  | Edge case                                                          | Expected system behaviour                             | Impact   |
| --- | ------------------------------------------------------------------ | ----------------------------------------------------- | -------- |
| I1  | First partial invoice against a PO                                 | Approve eligible portion and update committed balance | High     |
| I2  | Multiple valid invoices against one PO                             | Track cumulative consumption                          | High     |
| I3  | Current invoice is individually valid but cumulatively exceeds PO  | Block automatic approval                              | Critical |
| I4  | Multiple invoices exceed a PO line quantity but not overall amount | Enforce line-level limits                             | Critical |
| I5  | Final invoice contains a small rounding difference                 | Apply configured tolerance consistently               | High     |
| I6  | PO value increased through approved amendment                      | Update authorized capacity and retain history         | High     |
| I7  | Earlier invoice cancelled                                          | Release commitment through controlled reversal        | High     |
| I8  | Credit note issued against previous invoice                        | Adjust relevant commitment under defined policy       | High     |
| I9  | Previous approved invoice is not yet paid                          | Count its committed amount to prevent overbooking     | Critical |
| I10 | Two invoices arrive simultaneously                                 | Reserve PO capacity atomically                        | Critical |
| I11 | Invoice bills an already completed milestone                       | Detect repeated milestone billing                     | Critical |
| I12 | Partial invoices have different unit prices                        | Enforce agreed line pricing and authorized changes    | High     |
| I13 | PO is partially closed                                             | Use only remaining authorized line quantities         | High     |

### **Interactive example: cumulative overbilling**

Authorized purchase order value

# **₹1,00,000**

Previously committed invoices

**₹85,000**

Incoming invoice

**₹25,000**

Committed

Within capacity

Excess

Remaining authorized balance

**₹15,000**



Cumulative invoice amount

**₹1,10,000**



Excess amount

₹10,000

### **Block automatic approval**

The incoming invoice is individually smaller than the original PO, but exceeds its remaining balance.

You can change the values above to test different scenarios.

The crucial detail is that you should track **committed amounts**, not just amounts that have already been paid.

Otherwise, three invoices could be approved before the finance team actually processes any payments, resulting in overcommitment.

## **Category J — Tolerance-related edge cases**

An amount being different from the PO does not automatically make an invoice invalid. But tolerance rules can introduce financial loopholes if poorly designed.

| ID | Edge case                                                  | Expected system behaviour                 | Impact   |
| -- | ---------------------------------------------------------- | ----------------------------------------- | -------- |
| J1 | Difference within approved tolerance                       | Approve if other controls pass            | Medium   |
| J2 | Difference exactly at tolerance boundary                   | Apply consistent inclusive/exclusive rule | High     |
| J3 | Difference exceeds tolerance marginally                    | Route for approval                        | High     |
| J4 | Small percentage difference on a high-value PO             | Apply an absolute monetary cap            | Critical |
| J5 | Multiple small discrepancies accumulate                    | Track cumulative variance                 | Critical |
| J6 | Total within tolerance but line price exceeds tolerance    | Enforce line-level rules                  | Critical |
| J7 | Vendor repeatedly invoices slightly above contracted price | Flag recurring variance pattern           | High     |
| J8 | Quantity differs but total is within monetary tolerance    | Apply separate quantity constraints       | High     |

### **Scenario: tolerance exploitation through split invoices**

Assume the company allows a 2% price variance per invoice.

| Invoice   | Authorized portion | Invoice amount | Variance |
| --------- | ------------------ | -------------- | -------- |
| INV-01    | ₹25,000            | ₹25,500        | 2%       |
| INV-02    | ₹25,000            | ₹25,500        | 2%       |
| INV-03    | ₹25,000            | ₹25,500        | 2%       |
| INV-04    | ₹25,000            | ₹25,500        | 2%       |
| **Total** | **₹1,00,000**      | **₹1,02,000**  | **2%**   |

All four invoices individually satisfy a 2% rule, but the total exceeds the original PO by ₹2,000.

Whether this is permissible depends on the company's cumulative tolerance policy. A robust system must define that explicitly rather than assume invoice-level tolerance authorizes additional PO spending.

I would use percentage tolerance, absolute monetary tolerance, line-level tolerance and cumulative PO capacity as separate controls.

## **Category K — Invoice lifecycle and corrections**

| ID | Edge case                                                   | Expected system behaviour                                       |
| -- | ----------------------------------------------------------- | --------------------------------------------------------------- |
| K1 | Rejected invoice submitted again with corrected information | Reprocess and preserve previous version                         |
| K2 | Approved invoice modified by vendor                         | Require authorized reversal or revision                         |
| K3 | Credit note issued without original invoice reference       | Hold until linked to original transaction                       |
| K4 | Credit amount exceeds original invoice                      | Flag invalid adjustment                                         |
| K5 | Cancelled invoice remains in duplicate history              | Preserve history but distinguish active and cancelled liability |
| K6 | Debit note increases previous invoice amount                | Validate additional authorization                               |
| K7 | Vendor sends replacement invoice with new identifier        | Link replacement to original invoice                            |
| K8 | Human reviewer corrects an extracted field                  | Store original value, correction and reviewer identity          |
| K9 | Vendor withdraws invoice after approval                     | Prevent further processing and initiate controlled reversal     |

This category is often missed because many invoice automation systems treat invoices as independent documents.

In reality, an invoice can go through several versions and states before settlement.

## **Category L — System, concurrency and operational failures**

| ID  | Edge case                                            | Expected system behaviour                          |
| --- | ---------------------------------------------------- | -------------------------------------------------- |
| L1  | LLM or OCR service unavailable                       | Retry safely; never default to approval            |
| L2  | AI returns malformed JSON                            | Validate schema and retry extraction               |
| L3  | AI produces conflicting outputs on retries           | Escalate unresolved critical fields                |
| L4  | Procurement spreadsheet unavailable                  | Hold with dependency error                         |
| L5  | Spreadsheet contains missing or duplicate PO records | Flag procurement data inconsistency                |
| L6  | User clicks process twice                            | Use idempotent processing                          |
| L7  | Two workers approve the same invoice                 | Enforce transactional uniqueness                   |
| L8  | Two invoices consume the same remaining PO balance   | Use atomic check-and-reserve                       |
| L9  | System crashes after updating PO balance             | Recover using transaction state                    |
| L10 | Notification fails after approval                    | Retry notification without repeating approval      |
| L11 | PO changes during invoice processing                 | Revalidate version before committing               |
| L12 | Human review overwrites a newer decision             | Prevent stale updates                              |
| L13 | Invoice contains malicious instructions              | Isolate document content from system instructions  |
| L14 | Unauthorized user modifies tolerance rules           | Restrict policy changes and audit them             |
| L15 | Dashboard says approved but database write failed    | Display approval only after successful persistence |
| L16 | Sensitive vendor data appears in logs                | Mask sensitive information and restrict access     |

### **A particularly impressive backend edge case: concurrent invoices**

Available PO balance

# **₹40,000**

**Invoice A**\
₹30,000

Reads balance: ₹40,000

Validation passed

**Invoice B**\
₹30,000

Reads balance: ₹40,000

Validation passed

Combined commitment without transaction protection

# **₹60,000**

₹20,000 overcommitment

**Correct solution: atomic check-and-reserve**

Invoice A

Approved · ₹30,000 reserved

Invoice B

Held · Only ₹10,000 remains

Even if the OCR, LLM and financial calculations are all perfect, the system can still make an incorrect decision because of concurrency.

For a software-based solution, handling this correctly demonstrates real engineering depth.

# **3. Prioritization based on business impact**

We have identified a broad range of possible exceptions. But implementing all of them within one week would be a poor strategic decision.

Zamp's guidance on page 6 emphasizes that handling a few scenarios reliably is better than partially handling many.&#x20;

ASA Case Study — Candidate Guide.pdf



I would prioritize the following based on financial risk, business relevance, technical depth and demo value.

| Edge case                               | Business impact | Technical depth | Demo value | Priority |
| --------------------------------------- | --------------- | --------------- | ---------- | -------- |
| Cumulative PO overbilling               | Very high       | High            | Very high  | P0       |
| Near-duplicate and revised invoices     | Very high       | High            | Very high  | P0       |
| Ambiguous PO matching                   | High            | Very high       | Very high  | P0       |
| Matching total but incorrect line items | High            | High            | Very high  | P0       |
| Bundled versus itemized products        | High            | Very high       | Very high  | P0       |
| Vendor banking mismatch                 | Very high       | Medium          | High       | P1       |
| Concurrent invoice processing           | Very high       | High            | High       | P1       |
| Tax-inclusive versus exclusive amounts  | High            | Medium          | High       | P1       |
| OCR ambiguity in critical fields        | High            | Medium          | High       | P1       |
| Multiple invoices in one PDF            | High            | High            | High       | P1       |
| Multiple POs in one invoice             | High            | High            | High       | P1       |
| Credit notes and revisions              | High            | High            | High       | P1       |
| Currency conversion                     | High            | Medium          | Medium     | P2       |
| Missing invoice number                  | Medium          | Low             | Low        | P2       |
| Corrupted PDF                           | Medium          | Low             | Low        | P2       |
| Unsupported file formats                | Low             | Low             | Low        | P2       |

P0 indicates strongest candidates for your core implementation. P1 indicates useful extensions. P2 indicates baseline validation or future scope.

These priorities are my assessment, not Zamp's official scoring criteria.

# **4. The four edge cases I would actually choose**

Instead of demonstrating four rejection scenarios, I would deliberately choose cases where the system produces different outcomes.

## **Edge case 1 — Missing PO reference with ambiguous semantic matching**

Human review

Demonstrates AI-based reasoning

**Situation:** An invoice has no PO number. Several open purchase orders from the same vendor have similar amounts and descriptions.

**Process:**

1. Identify and verify vendor.
2. Retrieve relevant open POs.
3. Compare product descriptions, SKU, quantity, amount, dates and supporting references.
4. Rank candidates based on matching evidence.
5. Evaluate whether the best candidate is uniquely supported.
6. Escalate if there is unresolved ambiguity.

The system should support both a successful implicit match when trusted evidence is sufficiently strong and an ambiguous match requiring human input.

**Why choose this:** It demonstrates retrieval, semantic matching, uncertainty handling and explainability. It gives AI a meaningful purpose beyond PDF extraction.

## **Edge case 2 — Partial invoices causing cumulative overbilling**

Block approval

Demonstrates stateful financial reasoning

**Situation:** A ₹1,00,000 PO is billed in three installments.

### **PO-2026-101**

Invoice processing history

**INV-001**

₹60,000 remaining

**₹40,000**

Approved

**INV-002**

₹15,000 remaining

**₹45,000**

Approved

**INV-003**

₹10,000 above PO capacity

**₹25,000**

Blocked

Total committed amount

**₹85,000**

85% PO utilization after blocking the third invoice.

**Why choose this:** It shows that your application maintains historical state and understands procurement commitments instead of processing every invoice independently.

You can make this even stronger by demonstrating quantity-level consumption and simultaneous invoice submissions.

## **Edge case 3 — Near-duplicate invoice versus legitimate correction**

Duplicate or revision review

Demonstrates historical intelligence

**Situation:** An already approved invoice is resubmitted with a different filename, slightly modified invoice number formatting and a different amount.

| Field          | Historical invoice   | Incoming invoice         |
| -------------- | -------------------- | ------------------------ |
| Filename       | invoice_original.pdf | revised_invoice.pdf      |
| Vendor         | ABC Technologies     | ABC Technologies Pvt Ltd |
| Invoice number | INV-2026-001         | INV2026001               |
| Amount         | ₹50,000              | ₹52,000                  |
| PO number      | PO-101               | PO-101                   |
| File hash      | Different            | Different                |

A basic hash-based duplicate detector fails. An exact identifier comparison may also fail.

Your system should:

1. Normalize vendor identity and invoice number for candidate detection.
2. Search historical invoices.
3. Compare business fields.
4. Detect that the amount has changed.
5. Determine that this could be a revised invoice rather than an exact duplicate.
6. Hold the new document until its relationship to the original is verified.

**Why choose this:** It demonstrates that you understand both duplicate-payment prevention and the risk of incorrectly rejecting legitimate vendor corrections.

## **Edge case 4 — Bundled line items and tax-inclusive pricing**

Conditional approval

Demonstrates flexible financial reconciliation

**Situation:** A vendor provides an invoice containing a bundled product description and a tax-inclusive price, while the PO contains individual line items.

### **Purchase order**

| Product       | Amount      |
| ------------- | ----------- |
| Laptop        | ₹45,000     |
| Monitor       | ₹12,000     |
| Keyboard      | ₹2,000      |
| Mouse         | ₹1,000      |
| **Net total** | **₹60,000** |

### **Vendor invoice**

**Complete workstation package**

1 bundle · Tax inclusive

**₹70,800**

### **Reconciliation**

Extracted net amount

₹60,000



Illustrative 18% tax

₹10,800



Gross invoice amount

₹70,800



Net financial discrepancy

₹0

Approve if bundle contents are independently verified.

If no supporting evidence confirms the bundle composition, route for review instead.

This scenario demonstrates something the previous cases do not: your system can successfully process an unconventional invoice rather than treating every deviation from the happy path as an error.

You could introduce a negative variant where the workstation package excludes the monitor but still has the same total amount.

That would demonstrate why semantic similarity and matching totals alone are insufficient for approval.

# **5. Compound edge cases — where most systems actually fail**

So far, we have considered individual exceptions. In real operational environments, multiple exceptions may occur simultaneously.

These would make excellent additional test cases and interview follow-up scenarios.

| Compound scenario                                          | Hidden problem                        | Expected decision               |
| ---------------------------------------------------------- | ------------------------------------- | ------------------------------- |
| Scanned PDF + altered invoice number formatting            | Duplicate detection bypass            | Duplicate review                |
| Missing PO + multiple matching POs + identical amounts     | Incorrect PO allocation               | Human review                    |
| Partial invoice + tax-inclusive amount                     | Incorrect PO utilization calculation  | Normalize before reconciliation |
| Partial invoice + simultaneous submission                  | Race condition                        | Atomic reservation              |
| Correct grand total + incorrect line items                 | Offsetting discrepancies              | Hold                            |
| Valid invoice + changed bank account                       | Potential payment redirection         | Block                           |
| Corrected invoice + previously approved original           | Double liability                      | Revision review                 |
| Missing total + AI-generated calculated total              | Inferred amount mistaken for evidence | Request verification            |
| Multiple POs + one cancelled PO                            | Unauthorized partial allocation       | Hold                            |
| Exact matching PO + unapproved vendor                      | Unauthorized supplier                 | Block                           |
| Within tolerance + cumulative overbilling                  | Repeated variance accumulation        | Block or authorized exception   |
| High OCR uncertainty + perfectly matching extracted amount | False confidence from database match  | Human verification              |

**A sophisticated system should evaluate all applicable controls**, rather than stop checking as soon as it finds the first positive match. It can stop an unsafe operation while still reporting other discovered discrepancies to help the reviewer resolve them.

# **6. Design the decision engine properly**

I would not give the LLM direct authority to approve invoices.

Instead, divide the responsibilities between AI and deterministic business logic.

**AI-based layer**

Document understanding

Structured field extraction

Semantic line-item matching

PO candidate ranking

Explanation generation

Ambiguity identification

**Deterministic layer**

Vendor authorization

Financial calculations

Tolerance enforcement

Duplicate controls

PO balance management

Final policy decision

This hybrid design gives you a strong justification during the interview:

AI handles unstructured information and ambiguity, while deterministic logic handles financial authorization.

## **Decision statuses**

I would define more than just approved and rejected.

| Status               | Meaning                                                                 |
| -------------------- | ----------------------------------------------------------------------- |
| Approved             | All mandatory checks passed; eligible for downstream payment processing |
| Needs review         | Ambiguity or policy exception requires a human decision                 |
| Awaiting information | Vendor or procurement team must provide missing evidence                |
| Blocked              | Hard financial or authorization constraint failed                       |
| Duplicate            | Confirmed duplicate invoice                                             |
| Processing failed    | Technical dependency prevented a reliable decision                      |

Approval here means eligibility for the next AP stage, not automatic transfer of money. Actual payment execution is outside the proposed scope.

# **7. Define configurable business assumptions**

The candidate guide deliberately leaves business rules open and asks candidates to document their assumptions.&#x20;

ASA Case Study — Candidate Guide.pdf



For the initial implementation, I would use these example policies:

### **Example amount tolerance simulator**

Comparable PO amount (₹)

Comparable invoice amount (₹)

Percentage tolerance

**2%**

Absolute tolerance cap

**₹1,000**

Actual discrepancy

# **₹1,500**

Maximum allowed discrepancy

# **₹1,000**

Amount check failed — review required

Both percentage and absolute limits must be satisfied. PO capacity, line-level limits and other checks still apply.

| Policy                    | Proposed rule                                                     |
| ------------------------- | ----------------------------------------------------------------- |
| Amount tolerance          | 2% with ₹1,000 absolute cap                                       |
| Cumulative PO overbilling | Not permitted without authorized amendment                        |
| Vendor approval           | Mandatory                                                         |
| Duplicate detection       | Document hash plus business identity and historical comparison    |
| Implicit PO match         | Only approve if uniquely supported by sufficient trusted evidence |
| Ambiguous PO match        | Mandatory human review                                            |
| Critical missing fields   | Never fabricate                                                   |
| Tax handling              | Compare equivalent financial bases                                |
| PO consumption            | Track amount and line-level quantity                              |
| Bank account modification | Never update master data automatically                            |
| Human overrides           | Authorized reviewer, reason and audit trail required              |
| Technical failure         | Never default to approval                                         |

These values are illustrative. Zamp has not specified the actual tolerance levels.

For the MVP, I would also assume one purchasing legal entity, one currency, an approved vendor master, and a two-way match between the PO and invoice. A three-way match involving goods receipt records would be a useful extension, but the required receipt dataset is not mentioned in PS-1.

# **8. What the final output should look like**

Instead of displaying only the final decision, show the reason, financial exposure, evidence and recommended next action.

Invoice processing result

# **INV-2026-003**

ABC Technologies · PO-101

Blocked

Invoice amount

# **₹25,000**

Potential overcommitment prevented

# **₹10,000**

**Validation results**

Document extraction

Passed

Mandatory fields

Passed

Vendor verification

Passed

Duplicate detection

Passed

PO identification

Passed

Line-item verification

Passed

Cumulative PO capacity

Failed

**Reason for decision**

The purchase order authorizes ₹1,00,000. Previous approved invoices have committed ₹85,000. The incoming invoice would cause the cumulative commitment to exceed the authorized amount by ₹10,000.

**Recommended action**

Request a corrected invoice or obtain an authorized PO amendment before approval.

Reason code: PO_CUMULATIVE_LIMIT_EXCEEDEDState update: No additional PO balance committed

This type of output is understandable to both the technical interviewer and a non-technical finance manager.

# **9. Final implementation checklist**

The following is the scope I would target within the one-week deadline.

### **Development scope**

0 of 23 completed

Baseline functionality

Machine-readable PDF extraction

Scanned PDF extraction fallback

Structured invoice schema

Vendor master verification

Mandatory field validation

Basic PO matching

Mathematical validation

Core edge cases

Missing PO and ambiguous candidate matching

Partial invoices and cumulative overbilling

Near-duplicate and corrected invoice detection

Bundled line items and tax normalization

Engineering reliability

Decimal-based financial arithmetic

Persistent invoice and PO history

Idempotent invoice processing

Atomic PO balance reservation

Safe failure and retry handling

Source evidence for critical fields

User experience

Invoice upload interface

Live pipeline execution view

Invoice and PO comparison

Explainable decisions and reason codes

Historical runs dashboard

Human review queue

# **10. What will differentiate your submission?**

I would focus on demonstrating four distinct forms of intelligence.

| Selected edge case     | Capability demonstrated              |
| ---------------------- | ------------------------------------ |
| Ambiguous PO matching  | Contextual and semantic intelligence |
| Cumulative overbilling | Historical and stateful intelligence |
| Near-duplicate invoice | Identity and anomaly detection       |
| Bundled items and tax  | Flexible financial reasoning         |

Many basic implementations will follow this architecture:

**PDF → LLM → JSON → PO comparison → Decision**

Your solution should instead follow:

**PDF → Evidence-backed extraction → Normalization → Vendor verification → Historical checks → Intelligent PO retrieval → Financial reconciliation → Policy engine → Explainable decision → Transactional state update**

That is the difference between a document processing tool and an operational automation system.

Most importantly, don't measure success only by how many invoices the system automatically approves. Also measure incorrect approvals prevented, valid invoices incorrectly held, duplicate detection accuracy, PO matching accuracy and manual intervention rate.

The objective is not maximum automation at any cost. It is **maximum reliable automation without compromising financial controls.**