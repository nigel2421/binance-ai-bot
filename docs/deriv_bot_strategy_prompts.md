# Deriv Bot: Strategy Creation System. Coding-Agent Prompts

Paste **Shared Context** first, then one prompt at a time, in the build order at the bottom. Review each plan before letting the agent write code.

---

## Shared Context (paste at the start of every session)

```text
You are working on the deriv-ai-bot repo (Python, async, PostgreSQL trade_memory, Redis event bus, BaseAgent interface in src/agents/base_agent.py, Portfolio Manager guardrails in src/agents/portfolio_manager_agent.py).

HARD RULES FOR ALL WORK
- Default MODE=demo. Never change defaults to real.
- Do not weaken, bypass or reorder Portfolio Manager guardrails (1% risk, max 3 concurrent trades, 3% daily loss halt, flat stakes, no martingale). New components may only reduce risk, never raise it.
- No arbitrary code execution from LLM output. LLMs may only emit data that validates against a strict schema.
- Everything stochastic takes a seed and is reproducible.
- All new tables go in database/init.sql plus a migration file. Add indexes for the common queries.
- Tests must not call the network. Mock the Deriv API and LLM client.
- Every decision (promote, demote, veto, retire) is logged with the numbers that caused it.
- Before writing code, show a short plan listing files to create/change and wait for my OK.

CORE PRINCIPLE
No strategy gets real weight because it looks smart or got lucky. Weight is earned through out-of-sample evidence, net of costs, against a random baseline.
```

---

## Prompt 1: Strategy Researcher Agent

```text
TASK: Build the Strategy Researcher, which proposes new trading strategies as structured, executable hypotheses.

1. STRATEGY SPEC (src/strategies/spec.py)
Define a Pydantic model StrategySpec:
- id, name, created_at, parent_ids (for lineage), status
- thesis: one or two sentences on WHY this edge should exist (e.g. "forex pairs trend during London/NY overlap due to institutional flow"). Required, min length enforced.
- markets: list of symbols or market families
- regime_filter: allowed regimes from the existing Market Regime Agent
- session_filter: optional UTC hour ranges
- timeframe: tick/candle size
- entry_rules: list of conditions built ONLY from a whitelist of indicators (EMA, SMA, RSI, MACD, ATR, ADX, Bollinger, Donchian, candle body/wick ratios, tick velocity) with comparison operators and numeric params
- exit_rules: stop_loss, take_profit, time_stop (all required for non-binary contract types)
- contract_type: rise_fall | multiplier | accumulator (only types supported by trade_executor)
- direction logic: long, short, or both
- params with allowed ranges (used later for tuning)
- expected_holding_period and expected_trades_per_day
Reject specs with unknown indicators, missing thesis, missing stop/exit logic, or params outside sane bounds.

2. RULE ENGINE (src/strategies/engine.py)
A deterministic interpreter that takes a StrategySpec plus candle/tick data and returns signals (CALL/PUT/NONE with entry, stop, target). This is the ONLY way specs become behavior. No eval/exec.

3. RESEARCHER AGENT (src/agents/strategy_researcher_agent.py)
- Runs on a schedule (default every 6 hours, configurable) and on demand.
- Builds a context packet: current regime stats per market family, which existing strategies are alive/retired and why, recent post-mortem summaries (if present), and the whitelist of indicators/contract types.
- Calls the LLM client (wrap in src/llm/client.py with a mock for tests) asking for N new StrategySpec proposals as JSON matching the schema. Instruct it to: prefer ideas with an economic rationale, favor non-fixed-payout contracts on real markets, include a short "why it might fail" field, and avoid near-duplicates of existing strategies.
- Validate each proposal against the schema. Invalid proposals are logged and dropped, never repaired silently.
- Dedupe: reject proposals whose rule fingerprint (normalized rules) matches or is within a small distance of an existing strategy.
- Also supports mutation proposals: take a surviving strategy and propose variations with a stated hypothesis for each change (not random noise). Keep lineage via parent_ids.
- Cap proposals per cycle (default 5) and total active candidates (default 30).
- Store accepted specs in a new `strategies` table with status='proposed'.

4. LIFECYCLE STATES
proposed -> backtesting -> walkforward -> paper -> micro_live -> live -> retired. Add a state machine (src/strategies/lifecycle.py) that only allows legal transitions and records who/what/why for each.

5. TESTS
Schema rejection cases, rule engine on fixture data, dedupe, state machine, and a mocked LLM returning both valid and invalid JSON.

DELIVERABLES: files above, DB migration, docs/STRATEGY_RESEARCHER.md.
```

---

## Prompt 2: Validation Gauntlet

```text
TASK: Build the Gauntlet, the pipeline every strategy must survive before it gets real weight.

1. BACKTEST ENGINE (src/strategies/backtest.py)
- Replays historical ticks/candles through the rule engine.
- Models REAL costs: spread, payout ratio for rise/fall (break-even win rate = 1 / (1 + payout_ratio)), multiplier fees, commission and slippage assumptions (configurable per market family, pessimistic by default).
- Outputs per-trade results, EV per trade, win rate, profit factor, max drawdown, average win/loss, trade count, and per-trade R-multiples.
- Include a data loader that pulls history from Deriv and caches it; tests use fixtures.

2. WALK-FORWARD VALIDATION (src/strategies/walkforward.py)
- Rolling train/test windows. Tuning (if any) happens only on train windows; reported performance comes ONLY from the test windows stitched together.
- Require positive EV in at least X% of test windows (default 60%), not just in aggregate.
- Sensitivity check: perturb each param +/-10-20% and require performance not to collapse (reject knife-edge strategies).

3. BASELINE AND SIGNIFICANCE (src/strategies/significance.py)
- Compare against the random baseline agent (same markets, same contract type, same costs) using many seeded random runs; the strategy must beat the baseline's 95th percentile.
- One-sided binomial/t-test of EV vs zero net of costs.
- MULTIPLE-TESTING CORRECTION: because we test many strategies, apply Benjamini-Hochberg (or deflated-Sharpe style) correction across the batch. Report both raw and adjusted p-values.
- Minimum trade counts: backtest >= 300 trades, test windows combined >= 200.

4. STAGE GATES (src/strategies/gauntlet.py)
- backtesting -> walkforward: passes cost-adjusted EV > 0 and min trades.
- walkforward -> paper: passes walk-forward consistency, baseline beat, corrected p-value < 0.1.
- paper -> micro_live: after >= MIN_PAPER_TRADES (default 100) live-proposal trades with no execution, EV within the backtest's expected range (use a confidence band, not a point estimate).
- micro_live -> live: after >= MIN_MICRO_TRADES (default 150) at the minimum stake, EV still positive and within band, drawdown within limit.
- Each gate writes a report row (metrics, thresholds, pass/fail, reasons). Failing strategies go to retired with the reason.
- Micro-live stake is capped at the global MIN_STAKE regardless of Portfolio Manager sizing.

5. DASHBOARD
Add a "Strategy Pipeline" panel showing counts per stage, each strategy's current stage, key stats, and the last gate report.

6. TESTS
Known-random data must NOT pass the gauntlet (run many seeds and assert the false-pass rate is low). A synthetic series with a planted edge SHOULD pass. Test the cost model and break-even maths.

DELIVERABLES: code, migration, tests, docs/GAUNTLET.md explaining every threshold and where to tune it.
```

---

## Prompt 3: Evidence-Based Strategy Weighting

```text
TASK: Replace raw win-rate weighting with Bayesian, shrinkage-based weighting for strategies (and agents).

1. ESTIMATOR (src/agents/weighting.py)
- For binary-outcome contracts: Beta posterior on win probability with a prior centered on the break-even win rate (weakly informative), updated from net trades. Derive posterior distribution of EV per trade using the actual payout ratio.
- For stop/target contracts: posterior on mean R-multiple (t-distribution or bootstrap) with shrinkage toward 0.
- Use time-decayed counts (configurable half-life, default ~200 trades) so old results fade.

2. WEIGHT RULE
- raw_weight = max(0, lower credible bound (e.g. 20th percentile) of EV per trade). Strategies with unproven edge get 0 real weight, but may still be shadowed.
- Allocation: Thompson sampling across eligible strategies to decide how much trading opportunity each gets, so promising new ones still get explored while proven ones dominate.
- Normalize weights, cap any single strategy at MAX_STRATEGY_WEIGHT (default 25%), floor exploration weight for shadow/micro strategies tiny and fixed.
- Scale all weights down when the portfolio is in drawdown (reuse Portfolio Manager state, read-only).

3. INTEGRATION
- Update src/agents/reputation.py and consensus_agent.py to consume these weights. Vote multipliers above 1.0 only for strategies whose lower credible bound of EV is > 0.
- Consensus must be able to output NO_TRADE when the weighted evidence is weak. Make NO_TRADE the default and require an explicit margin to act.

4. OBSERVABILITY
- Persist weight snapshots per strategy per day. Dashboard shows weight, credible interval, trade count, and "why this weight".

5. TESTS
Lucky 100-trade streaks must not produce high weights. Strategies with sustained edge must converge upward. Check the cap, the drawdown scaling, and the decay half-life.

DELIVERABLES: code, tests, docs/WEIGHTING.md.
```

---

## Prompt 4: Diversity and Correlation Control

```text
TASK: Make sure the portfolio of strategies is genuinely diversified, so five copies of the same idea don't count as five opinions.

1. SIMILARITY METRICS (src/strategies/diversity.py)
- Rule similarity: compare normalized rule fingerprints (shared indicators, thresholds, timeframe).
- Behavioral similarity: correlation of signal time series and of per-trade returns on a common timeline (use backtest or shadow data), plus overlap in entry timestamps.
- Combine into a pairwise similarity matrix, cached and refreshed daily.

2. CLUSTERING AND EFFECTIVE COUNT
- Cluster strategies (hierarchical clustering with a similarity threshold).
- Compute the effective number of independent strategies (e.g. inverse participation ratio of the correlation matrix).

3. USAGE
- Weighting: apply a correlation penalty so total weight in one cluster is capped (default 40%). Within a cluster, only the best performers keep full weight.
- Researcher: feed the cluster map to the Strategy Researcher so it proposes strategies in under-represented areas (different markets, regimes, timeframes, contract types).
- Exposure: expose to the Critic agent the net exposure by currency/asset when several strategies fire at once (e.g. three strategies all long USD).

4. DASHBOARD
Heatmap or table of clusters, effective strategy count, and the biggest concentration risks.

5. TESTS
Identical strategies cluster together; independent synthetic strategies do not; cap enforcement; exposure netting.

DELIVERABLES: code, tests, docs/DIVERSITY.md.
```

---

## Prompt 5: Veteran Critic Agent (veto-only)

```text
TASK: Build the Critic, an agent that behaves like a 20-year trader reviewing a trade before it goes out. It can ONLY veto or downsize. It can never initiate or enlarge a trade.

1. CHECKLIST (src/agents/critic_agent.py), deterministic rules first
Each check returns pass / warn / veto with a reason and numbers:
- Regime fit: does the current regime match the strategy's declared regime_filter?
- Session and timing: avoid illiquid hours, rollover, first minutes after session opens, and a configurable window around scheduled high-impact news (load from a simple local calendar file; do not hit the network in tests).
- Cost check: current spread/payout vs the cost assumptions the strategy was validated under. Veto if costs are materially worse.
- Data health: stale ticks, gaps, or feed lag.
- Exposure: net exposure by currency/asset across open trades; veto if it breaches the limit; reuse the diversity module.
- Recent behavior: strategy currently in a flagged decay state (from the decay detector) -> downsize or veto.
- Trade quality: for stop/target contracts require reward:risk >= configurable minimum (default 1.5) after costs.
- Streak awareness: after N consecutive losses overall, require a higher confidence margin (no stake increase ever).
- "Is this the same trade again?" Block duplicate entries on the same market within a cooldown.

2. OUTPUT
Decision = APPROVE | DOWNSIZE(factor <= 1.0) | VETO, plus a structured reason list. Written to trade_memory (new columns or related table) so post-mortems can use it.

3. OPTIONAL LLM EXPLANATION
A separate function may ask the LLM to turn the structured reasons into a short plain-English note for the dashboard. It must not influence the decision.

4. INTEGRATION
Insert in the pipeline after consensus and regime gating, before the Portfolio Manager. The Portfolio Manager still has the final say.

5. TESTS
Each check has pass/veto fixtures. Verify the Critic can never raise a stake. Verify that vetoed trades are logged and counted so we can later measure "did vetoes save money?" (track hypothetical outcomes of vetoed trades in shadow).

DELIVERABLES: code, tests, config options, docs/CRITIC.md.
```

---

## Prompt 6: Post-Mortem Agent

```text
TASK: Build a Post-Mortem agent that classifies why trades lost, so the system learns from the right losses and ignores normal variance.

1. TRIGGERS (src/agents/postmortem_agent.py)
Run after every closed losing trade (lightweight) and after a losing streak or daily loss threshold (deeper review).

2. DETERMINISTIC CLASSIFICATION FIRST
For each loss, assign exactly one primary tag with evidence:
- NORMAL_VARIANCE: signal valid, costs as expected, loss within the strategy's expected loss distribution. Compute how probable the current streak is under the strategy's measured win rate (binomial). Streaks that are plausible by chance get this tag.
- EXECUTION_ISSUE: slippage, delayed fill, wrong contract parameters, spread wider than assumed.
- REGIME_MISMATCH: regime at entry differed from the strategy's declared regime or changed within the holding period.
- DATA_OR_INFRA: feed gaps, reconnects, stale ticks (check infrastructure agent logs).
- BAD_IDEA: evidence that the strategy's edge is gone or never existed (links to the decay detector's statistics).
- RISK_BREACH: stake or exposure outside rules.

3. LLM SUMMARY (optional, secondary)
The LLM may write a short narrative from the structured evidence for the dashboard and for the Strategy Researcher's context. It cannot change the tag.

4. FEEDBACK RULES (important)
- Only BAD_IDEA losses may reduce a strategy's weight or trigger retirement.
- EXECUTION_ISSUE / DATA_OR_INFRA create tickets (log + alert) for fixing the code or setup, not strategy changes.
- REGIME_MISMATCH feeds the regime filter tuning proposals for the Researcher.
- NORMAL_VARIANCE changes nothing.

5. REPORTS
Daily and weekly summaries: P&L split by tag (how much did we lose to variance vs bugs vs bad ideas?), top recurring causes, and recommended actions. Send via Telegram if configured.

6. TESTS
Fixture trades for each tag; verify NORMAL_VARIANCE does not alter weights; verify BAD_IDEA does.

DELIVERABLES: code, tables/migration, tests, docs/POSTMORTEM.md.
```

---

## Prompt 7: Strategy Decay Detection

```text
TASK: Detect when a live strategy's edge has faded, and react automatically.

1. DETECTORS (src/strategies/decay.py)
For each live and micro_live strategy, compare live per-trade results with the validated (out-of-sample) distribution:
- CUSUM or Page-Hinkley on per-trade EV / R-multiple, tuned to the strategy's validated mean and variance.
- Sequential probability ratio test: H0 = "performance matches validation", H1 = "edge is gone (EV <= 0)".
- Rolling EV and drawdown vs the backtest's expected ranges (use bootstrapped confidence bands).
- Trade frequency drift (a sudden change in how often it fires often signals a regime or data change).

2. STATES AND ACTIONS
- HEALTHY: no action.
- WATCH: mild deviation. Alert, and reduce weight by a configurable factor.
- DEGRADED: strong evidence. Move to shadow (paper) mode, stop real trades, notify.
- RETIRED: shadow results confirm the edge is gone after N trades, or the strategy fails re-validation. Move to retired with a reason.
- Recovery: a degraded strategy can return to micro_live only by passing the Gauntlet again on fresh data.

3. SAFEGUARDS AGAINST FALSE ALARMS
- Require a minimum number of live trades before judging (default 50).
- Use the multiple-testing-aware thresholds to avoid retiring every strategy at the first rough patch.
- Cooldown between state changes.

4. INTEGRATION
- Publish state changes on the Redis bus. The Critic, weighting module and dashboard consume them.
- Store state history and the statistic values that triggered each change.
- Feed retirements and reasons into the Strategy Researcher's context.

5. TESTS
Simulate a strategy whose edge disappears halfway: detector should flag within a reasonable number of trades. Simulate a strategy with unchanged edge: false alarm rate should stay low across many seeds.

DELIVERABLES: code, migration, tests, docs/DECAY.md.
```

---

## Recommended Build Order

1. **Random baseline agent + edge stats** (the earlier prompt). Everything else depends on this.
2. **Prompt 2: Gauntlet** (backtest, walk-forward, significance). This is the filter.
3. **Prompt 1: Strategy Researcher**. It feeds the Gauntlet with candidates.
4. **Prompt 3: Weighting**.
5. **Prompt 7: Decay detection**.
6. **Prompt 5: Critic**.
7. **Prompt 4: Diversity**.
8. **Prompt 6: Post-mortem**.

## Rules of Thumb While Running It

- Keep new strategies on paper until they clear the Gauntlet. A strategy that never passes is working as intended.
- Expect most proposals to die. Surviving a few out of many is a normal result.
- If nothing survives on the real markets, the answer is to rethink the ideas or accept there's no edge at your costs, not to loosen the thresholds.
- Never run real money you can't afford to lose. This isn't financial advice.
