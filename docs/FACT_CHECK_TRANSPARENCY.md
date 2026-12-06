# External fact-check transparency policy

## What the status means

`RATED FALSE OR MISLEADING BY AN ATTRIBUTED FACT-CHECKER` means that at least five distinct named external fact-checking organizations published closely matching explicit negative findings such as false, misleading, manipulated, or out of context. Multiple articles from one organization count only once.

A single external review remains `MORE VERIFICATION NEEDED` even when its headline contains negative wording.

It does **not** mean that TRUTHSCAN sent a reporter to the location or independently performed field or ground reporting. TRUTHSCAN does not employ a field-reporting team.

## Required attribution

Every external false-or-misleading result must expose:

- the fact-check publisher or organization;
- its published rating or finding;
- the review publication date, when supplied;
- the reviewed claim or review title;
- the original review URL; and
- a disclosure that TRUTHSCAN did not conduct independent field reporting.

The API exposes this in `fact_check_attribution` for feed items and in `fact_checks`, `assessment_basis`, `independent_field_reporting`, and `method_disclosure` for complete verification reports.

## Decision boundary

TRUTHSCAN may find, normalize, match, rank, and attribute external evidence. It must not say:

- that TRUTHSCAN proved the claim false;
- that TRUTHSCAN visited the location;
- that a fact-checker conducted field reporting unless its review explicitly documents that method; or
- that no matching review means the claim is true.

Fewer than five distinct closely matching named negative sources, or any uncertain match, remains `MORE VERIFICATION NEEDED` or `NO VERDICT — INSUFFICIENT EVIDENCE`.

## Ground-reporting scope

A genuine ground-reporting feature would require human reporters, identity and location verification, evidence-chain controls, editorial review, corrections, safety procedures, and legal policies. That is a separate future operational system, not part of the present evidence-aggregation service.
