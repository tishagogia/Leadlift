# Lead scoring rubric v1 (published)

Leadlift's first scorer is a points table anyone can check. The source of truth is `src/leadlift/intel/rubric.yaml`; this page is regenerated from it.
Score = sum of the points below, clipped to 0..100. Every score comes with its reasons, for example `+30 source is demo_request`.

## Where the lead came from

| Value | Points |
|---|---|
| demo_request | +30 |
| pricing_page | +25 |
| referral | +20 |
| webinar | +10 |
| content_download | +5 |
| paid_social | +5 |

## Seniority (from the enriched job title)

| Value | Points |
|---|---|
| c_level | +20 |
| vp | +18 |
| director | +15 |
| manager | +8 |
| individual | +3 |
| student | -30 |

## Company size (employees, lower bound of band)

| Value | Points |
|---|---|
| 1+ | +0 |
| 10+ | +5 |
| 50+ | +10 |
| 200+ | +15 |
| 1000+ | +20 |

## Industry fit (others: 0)

| Value | Points |
|---|---|
| software | +10 |
| fintech | +10 |
| healthcare | +5 |
| logistics | +5 |

## Phrases in the lead's notes

| Value | Points |
|---|---|
| pricing | +10 |
| demo next week | +15 |
| just researching | -5 |
| another vendor | +5 |
| integration | +5 |
| university | -20 |

## Routing (`src/leadlift/intel/routing.yaml`, first match wins)

| Rule | Route | First contact within |
|---|---|---|
| students go to nurture | nurture | 168 h |
| hot and big -> account executive | ae | 4 h |
| hot -> SDR fast | sdr | 4 h |
| warm -> SDR | sdr | 24 h |
| everyone else -> nurture | nurture | 72 h |

## v2 and how they compare
v2 is a logistic regression trained on simulated history (ADR 0005). Each v2 reason is that factor's exact contribution, e.g. `seniority=vp: raises the odds x1.6`.
Held-out comparison (`python scripts/train_scoring.py`, 2,000 simulated leads, 2026-12-19): rubric v1 AUC 0.725, v2 AUC 0.731, ceiling (true hidden model) 0.737.
Routing uses v1 because a salesperson can check it by hand. v2 is the challenger.
