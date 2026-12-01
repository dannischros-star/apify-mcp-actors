# Polymarket vs Kalshi Resolution Clause Diff & UMA Risk API (MCP Ready)

> **Strictly Read-Only English B2B Data Feed** — Designed for quantitative research teams, market makers, and cross-venue arbitrage desks. Zero order routing, zero execution logic, informational data only (not legal, financial, or wagering advice).

## Why Standard Arbitrage Scanners Fail

Naive cross-venue scanners match titles by fuzzy string similarity and flag a 6¢ spread between **Polymarket (UMA Optimistic Oracle)** and **Kalshi (CFTC-regulated DCM)** as "risk-free arbitrage." In reality, cross-venue desks lose tens of thousands of dollars on **silent resolution-clause mismatches**:

- **Oracle vs. CFTC Regime Risk**: Polymarket relies on UMA DVM token-holder dispute votes (which can freeze capital 4–6 days or settle `50/50 Unknown`); Kalshi settles strictly under CFTC exchange rules.
- **Expiration & Timezone Split**: UTC vs. US Eastern midnight cutoff mismatches or multi-day expiration gaps.
- **Resolution Source Divergence**: Media consensus ("consensus of credible reporting") vs. primary government filing (BLS preliminary print, Federal Register, SEC EDGAR, FDA BLA vs. CRL).
- **Hidden Legal Fine Print**: Involuntary bankruptcy *order-for-relief* carve-outs, SPV exclusions, judicial injunction overrides, House impeachment vs. Senate conviction, and exact `>=` vs. `>` boundary differences.
- **2026 Microstructure Reality**: Live L2 Polymarket CLOB orderbook VWAP across `$100` / `$1,000` / `$10,000` plus exact 2026 dynamic taker-fee impact (`C × feeRate × p × (1 - p)`).

## Output Schema

Each dataset item returns:
- `clauseCompatibility`: `COMPATIBLE_WITH_ORACLE_BASIS` | `CAUTION_MINOR_DIFF` | `TRAP_CLAUSE_MISMATCH`
- `umaDisputeRiskScore` (`0–100`) & `umaRiskTier` (`LOW` | `MEDIUM` | `HIGH` | `CRITICAL`)
- `clauseDiffFlags`: Structured list of every detected divergence across 8 legal/operational axes
- `headlineVsFineprintTraps`: Non-obvious triggers buried in 2,000–4,000 character rule text
- `fillableClobEdge`: Live CLOB ask depth within 2¢ + simulated VWAP slippage & taker fee across `$100` / `$1,000` / `$10,000`

## Pricing & Footprint

- Runs comfortably in **256 MB RAM** with **Limited permissions** (zero secret keys required, 100% public zero-auth Polymarket & Kalshi endpoints).
- Recommended Pay-Per-Event pricing: **`$0.015` per `clause-diff-audit`** (`$15 / 1,000` audits).
