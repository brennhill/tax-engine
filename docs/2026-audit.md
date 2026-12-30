# 2026 Germany and US tax engine audit

## Follow-up after implementation

The findings below describe the original revision. The [current workflow](2026.md) adds single, joint and separate assessments and a [new regression suite](../tests/y2026/test_household.py). Use the updated fixture when running the historical probes. Old input documents must explicitly confirm the new facts.

| Original finding | Current behavior |
| --- | --- |
| Duplicate payment | Rejects the same payment with a new ID. Workspace checks also match renamed attachments by content. Distinct documents still need human reconciliation. |
| Missing treaty detail | Requires item totals equal to US-source investment income. The covered interest example gives a USD 39.94 refund. |
| FX mismatch | Rejects inconsistent gross pairs beyond a cent under the supported single rate. Payments using different conversion dates need separate review. |
| KAP allowance | Rejects a claim above the owner's domestic bank total or the assessment ceiling. |
| Federal deductions | Applies status and age/blind increments, eligible non-itemizer cash gifts and related domestic-loss allocation. Prior domestic loss recapture remains outside scope. |
| German expenses and investments | Applies §35a caps, assessed §23 losses and ordinary post-2017 fund sales with gross advance adjustments. Requires confirmation that detailed investment lots are outside German withholding. |

The [signed checks](../law/year_2026/review.py) reconcile selected statutory examples and return identities. The [standards gate](engineering-standards.md) checks code structure, naming, placement and direct side effects in the law layer. Passing these checks does not establish legal completeness. Unsupported cases and external filing steps remain listed in the [filing guide](2026.md#review-and-file).

### Verification after the fixes

- Full discovery ran 1,440 tests with seven skips and no failures, including 30 focused 2026 tests. The overlapping structural suite ran 78 tests with two skips.
- The law registry verified 137 files with zero drift and zero unsigned files.
- Fresh synthetic CLI workspaces passed validation, generation and filing replay for single, separate in both countries with two US filers, joint in both with a first-year nonresident election, German separate with US joint, and German joint with one US filer. The two-filer separate run generated four entry sheets.
- The tests exercise selected scenarios. No actual taxpayer data was used and no return was filed.

## Historical audit

Reviewed 30 December 2026 at `938d4df9f22a573f75f2eca743afa537fdaa4e11`.

**Decision — Withhold filing sign-off.** Three input checks can materially change the tax even when validation and replay succeed. Some common tax situations also have no input or exclusion check. The engine is useful for preparing workpapers under the [documented assumptions](2026.md).

The review covers full-year German residents electing joint assessment, one US citizen filing a separate federal return, and a nonresident alien spouse with no US filing obligation or resident election. Other filing statuses, state taxes and actual taxpayer records were outside this review. The examples below are synthetic. Each difference measures sensitivity to the inputs, not an estimate of anyone's liability.

## Reproduced findings

Start each case from [the example](../tests/y2026/couple-2026.json) with its sample attachment. Use the [demo workflow](2026.md#run-the-synthetic-example) in a fresh temporary workspace and apply each change before validation. All cases below returned ready, generated the schedules and passed byte-for-byte verification. [Verification](../tax_pipeline/y2026/workpaper.py) recalculates from the same inputs, so it reproduces their errors.

### 1. High — A repeated payment doubles eligible US credit inputs

Copy the ordinary row in `foreign_tax_events` and change only its ID to `second`. Both entries claim EUR 22,500 on 1 December at 1.2 USD/EUR against the same attachment. The citizen's general creditable tax rises from USD 18,000 to USD 36,000. The allowed total credit rises from USD 18,611.85 to USD 19,454. The refund rises from **USD 43.85 to USD 886.00**.

[Row validation](../tax_pipeline/y2026/inputs.py) and [tax_events](../law/usa/year_2026/foreign_tax_credit.py) distinguish user-supplied IDs alone for duplicate detection. Require evidence identifying distinct transactions when payment details coincide. Test both a renamed duplicate and two independently substantiated equal payments. Reconcile paid and accrued amounts separately, allowing documented timing differences. See [Form 1116, Part II](https://www.irs.gov/pub/irs-pdf/f1116.pdf) and [IRS Publication 514](https://www.irs.gov/publications/p514).

### 2. High — US income can bypass the treaty worksheet

Set `us_source_investment_usd` to "4000" for the example's ordinary interest. Leave treaty items empty. The US result is **USD 568 due**. For the same eligible US bank interest, set `treaty_eligible` true and add the following item.

```json
{"id":"I","payer":"US bank","kind":"ordinary_interest","gross_usd":"4000",
 "gross_eur":"4000","nonrefundable_us_tax_eur":"0","german_precredit_usd":"750",
 "usd_per_eur":"1"}
```

The additional credit is USD 607.94 and the result becomes **USD 39.94 refunded**. [foreign_bases](../law/usa/year_2026/foreign_tax_credit.py) permits an unexplained difference between US income and item totals. [residence](../law/treaty/couple_2026.py) checks eligibility only for populated lists. Require a reconciliation by class, with an explicit reason for any excluded amount. Stop for unsupported treaty classes. Test both empty and partially populated lists.

Authorities include the [US–Germany Convention](https://www.irs.gov/pub/irs-trty/germany.pdf), [2006 protocol](https://www.irs.gov/pub/irs-trty/germanprot06.pdf), articles 11 and 23(5), and the [Publication 514 additional credit worksheet](https://www.irs.gov/publications/p514). Confirm the applicable edition before filing.

### 3. High — Inconsistent treaty amounts change German tax

Use the dividend in [test_treaty_order](../tests/y2026/test_couple.py). Keep USD 1,000 gross, USD 1.11111111 per EUR, EUR 180 reported US tax and USD 250 German pre-credit tax fixed. Vary only the gross EUR value.

| Gross EUR | German credit EUR | German refund EUR |
| ---: | ---: | ---: |
| 900 | 135.00 | 621.43 |
| 1 | 0.15 | 479.16 |
| 1,500 | 180.00 | 668.90 |

[residence](../law/treaty/couple_2026.py) computes the article 10 cap in EUR and the US floor in USD independently. Even tax exceeding the gross EUR payment passes. Reconcile both gross amounts at the applicable rate within documented rounding. If different conversion dates or methods apply, capture them separately. Reject impossible tax amounts before calculating the [§32d(5) credit](https://www.gesetze-im-internet.de/estg/__32d.html) on Anlage KAP line 43. Test all three values.

### 4. Medium — Unsubstantiated German saver allowance reaches KAP

Set `spouse_bank_eur` to "0", `spouse_abroad_eur` to "2000" and `citizen_saver_used_eur` to "2000". Both domestic bank totals are now zero. The citizen's KAP line 13 still shows EUR 2,000 used. German tax remains EUR 29,521. This is a reporting inconsistency.

[capital](../law/germany/year_2026/capital.py) checks the joint ceiling only. Reconcile certificate figures with reported domestic income and account for any omitted certificates and joint orders separately. Distinguish lines 13 and 14 under the [2026 ELSTER instructions](https://www.elster.de/eportal/helpGlobal?themaGlobal=help_est_ufa_10_2026) and [§20(9)](https://www.gesetze-im-internet.de/estg/__20.html).

## Missing coverage within the filing posture

| Area | Gap and acceptance case |
| --- | --- |
| US standard deduction | [income](../law/usa/year_2026/income.py) always uses USD 16,100. One qualifying age or blindness increment for the married filer brings that to USD 17,750 under [Rev. Proc. 2025-32](https://www.irs.gov/pub/irs-drop/rp-25-32.pdf). Capture eligibility or block affected cases. |
| US giving | [Form 1040 line 12f](https://www.irs.gov/pub/irs-pdf/f1040.pdf) is absent from [the mapping](../law/filing_2026.py). With USD 1,000 of [eligible cash contributions](https://www.irs.gov/taxtopics/tc506) and otherwise unchanged example facts, taxable income should be USD 110,900 and regular tax USD 19,214 before credits. Revisit AMT and credit allocations separately. |
| German private sales | [disposals](../law/year_2026/portfolio.py) reports current crypto losses but has no opening §23 loss input. Test a EUR 3,000 eligible gain with EUR 1,200 of available assessed loss, leaving EUR 1,800. Review carryback and ownership under [§23(3)](https://www.gesetze-im-internet.de/estg/__23.html). |
| German household services | [ordinary](../law/germany/year_2026/income.py) only offers deductions from income. EUR 1,000 of fully eligible, documented household services under [§35a(2),(5)](https://www.gesetze-im-internet.de/estg/__35a.html) can reduce sufficient tax by EUR 200. This needs a separate tax reduction or an explicit exclusion. |
| German investments | [funds and disposals](../law/year_2026/portfolio.py) support distributions, advances, private stocks and spot crypto. Fund sales have no transaction type for [KAP-INV lines 14–28 and 46–56](https://www.elster.de/eportal/helpGlobal?themaGlobal=help_est_ufa_10_2026). Stock sales always feed foreign KAP line 16. Require confirmation of custody and withholding before using that route. |

The [documented exclusions](2026.md#review-and-file) also include children, church tax, progression, the German lower-rate election, PFICs, mixed-source sales, US itemization and FEIE. The general scope checkbox cannot identify omitted facts. Add explicit applicability questions for unsupported cases and return an error or `not_applicable` until modeled.

## Checks and limits

- `make check` exited 0. Structural checks ran 74 tests with two skips. Full discovery ran 1,428 tests with seven skips. The focused 2026 suite ran 22 tests with no skips. Counts overlap.
- The example reproduced EUR 29,521 German tax and USD 956.15 US tax. At EUR 120,000 joint taxable income, [§32a](https://www.gesetze-im-internet.de/estg/__32a.html) gives twice EUR 14,233. Adding EUR 1,000 capital tax and EUR 55 [solidarity surcharge](https://www.gesetze-im-internet.de/solzg_1995/__4.html) matches the German total. The [2026 ELSTER instructions](https://www.elster.de/eportal/helpGlobal?themaGlobal=help_est_ufa_10_2026) confirm the 2025 fund advance received in 2026 uses 2.53% times 70%.
- The [US MFS rates](https://www.irs.gov/pub/irs-drop/rp-25-32.pdf) give USD 17,966 plus 24% of USD 6,200, or USD 19,454. Subtracting the engine's credit and adding USD 114 [NIIT](https://www.irs.gov/pub/irs-pdf/f8960.pdf) reproduces the US total. This checks arithmetic conditional on the supplied credit inputs.
- This was a targeted source and scenario audit. It did not independently verify every worksheet, every form field, the creditability of any real payment or parity with official filing software. Recheck final 2026 [Form 1116](https://www.irs.gov/instructions/i1116) and [Form 6251](https://www.irs.gov/instructions/i6251) instructions before sign-off. Draft instructions appeared in the source review.
