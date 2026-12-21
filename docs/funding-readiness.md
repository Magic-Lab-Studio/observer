# Funding readiness

This is a preparation checklist, not a submitted grant application or a claim of eligibility.

## Evidence gates

- [ ] Verify external adoption through consented deployment references, public dependent repositories, and independently reproducible package download statistics. Downloads are not unique users; internal installations and synthetic telemetry are not external adoption.
- [ ] Record GitHub stars, forks, contributors and release history with collection date and source; distinguish community interest from production usage.
- [ ] Confirm PyPI and npm package identifiers from release configuration before collecting statistics. Record time windows and limitations.
- [ ] Document reproducible quickstart, CI results and evaluation examples; distinguish synthetic data from production evidence.
- [ ] Confirm applicant identity, tax and banking eligibility privately. Do not commit personal financial data.
- [ ] Validate funding.json against the current official schema and confirm accepted entity, channel, plan and license fields before merging. The draft amount is not an approved request.
- [ ] Review FLOSS/fund eligibility and application availability at https://floss.fund/faq/ before submission. Do not submit until meaningful external adoption is evidenced and maintainer approval is recorded.

## Proposed work packages

Maintenance and dependency updates; reproducible regression and evaluation suites; integration documentation and interoperability; community onboarding and issue triage. Define measurable deliverables and a costed budget before approval.

## Privacy

Keep Observer local-first. Do not introduce mandatory usage telemetry for funding evidence. Obtain consent before naming external adopters.

## Audit: 2026-12-21

- Official schema: https://fundingjson.org/schema/v1.1.0.json. Manifest version corrected; automated validation still required.
- Public GitHub index (not live): 4 stars, 0 forks. These are not adoption evidence.
- Python package: magic-lab-observer; download counts not verified.
- TypeScript: README explicitly warns against installing the outdated npm 0.1.1 package; source build is the supported route. Recover publishing access or establish a reviewed migration before claiming current npm distribution.
- FLOSS/fund FAQ excludes projects with minimal usage; eligibility is not demonstrated. USD 25,000 remains a proposed inactive plan, not an approved request.

## Staged research-to-sustainability roadmap

Phase A: Alphabell (provisional). Verify active call, funder legitimacy, applicant eligibility and award terms before grant-specific engineering. Proposed research: closed-loop reliability optimization for agentic AI. Compare fixed baseline, diagnosis-only and AI-assisted correction on held-out reproducible tasks; isolate evaluation from optimization, use repeated seeded runs, report uncertainty, failures, latency and cost. Corrections are sandboxed, bounded and human-approved before deployment, with rollback. Publish code, datasets where permitted, and reproducible results including negative findings. Proposed USD 10,000 / 12 weeks, not approved or submitted.

Phase B: FLOSS/fund (reserve). Reuse research artifacts as onboarding examples, recruit voluntary external pilots, record consented adoption evidence and package metrics, resolve SDK publishing, validate funding manifest in CI, and revisit eligibility only when meaningful usage is demonstrated. Proposed USD 25,000 remains inactive. No mandatory telemetry or claims of adoption from downloads alone.

Acceptance gates: verified call; preregistered protocol; reproducible baseline; independent evaluation; reviewed safety and cost limits; public artifacts; external adoption evidence; validated manifest and applicant details. No grant submission or merge without review.
