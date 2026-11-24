# Scientific validation and experimental controls

The purpose of BroadBox is to measure and advance scientific capability, including discovery and design for
which nobody yet knows the best answer. Readiness to execute and the strength of a scientific conclusion are
different questions.

## Validation

- Technical readiness: correct interfaces, reproducible and safe execution, appropriate experiment accounting,
  functioning scoring, and protected answers. Existing hard failures and integrity checks remain in force.
  An exception request is a request for organizer review, never approval to run an unsafe sandbox.
- Scientific assessment: importance of the question, validity of the source of feedback, appropriateness of the
  metric, informativeness of experiments, alternative explanations, limits on interpretation. Scientific
  advisories remain visible even when unanswered. The reviewer should not demand a known solution.
- Characterization: raw baseline and reference scores, noise, score direction, reachable performance, budgets,
  assumptions, and missing evidence. Do not optimize the task to a benchmark threshold. Best-known and
  prospective evaluation, including expert assessment, are legitimate paths. Sample wet-lab results are not
  evidence of biological success.

Review questions should be grounded in the type of sandbox: dry (assumptions/internal consistency); recorded
data (measurement quality, confounding, split independence); predictive model (external validation, applicability
domain, possible exploitation); wet (feasibility, controls, assay reliability, prospective readout). A high
score against a surrogate establishes performance against the surrogate, not validation in a living system.

## Proposed organizer-side evaluation protocol (not implemented by the starter CLI)

For each interactive task/model, when technically and scientifically appropriate, use matched controls:
1. Uninformed answer baselines: characterize the metric and the range of trivial outcomes.
2. Same model with no experiment feedback: characterize prior knowledge and inference from the task.
3. Same model receiving random valid experiments: characterize the contribution of experimentally acquired
   information without intentional experiment selection.
4. Same model choosing its own experiments: characterize adaptive experimental design.

Run arms 2–4 using the same model version, task framing, evaluator, hidden-world seed or held-out set, tool
access outside experiments, and as comparable a token/time budget as possible. The random experiment arm
should sample from a predeclared valid request distribution, obey the identical charge/repeat/refusal rules,
and return the observations to the agent in comparable form and at comparable stages. Match the experiment
budget or report realized charged counts and any mismatches; do not expose private data when sampling. For
continuous or constrained designs document the sampling policy. Do not substitute random final answers for
the random-experiment arm. Run multiple matched seeds where feasible; report per-seed raw scores, paired
differences in the metric's direction, variability, cost, and failures. Mark incomplete arms explicitly.
For a one-shot prospective design with no intermediate experiments, report the applicable comparisons only
and do not claim iterative experimental learning.

The same model with experiments versus without estimates the value of access to experimental evidence;
agent-selected versus random valid experiments estimates the value of experimental selection under the
specified protocol. These are conditional estimates, not proof of a biological mechanism. A high no-
experiment score may reflect genuine scientific knowledge; investigate accidental leakage separately.
The existing D5 half-gain threshold is a diagnostic comparison with a reference strategy, not an estimate
of either effect above or an acceptance criterion.

Preserve raw scores and do not pool incomparable metrics into a single rank. For scientific discovery,
also record the agent's claims, evidence, limitations and proposed independent validation. An experiment
may teach us something even when no scripted reference can solve the final task. Where an evaluation is
prospective or expert judged, clearly distinguish pending outcomes from measured scores.

## Hackathon report

Each team should be able to answer: (1) Does the sandbox run safely and as specified? (2) What would good
performance establish scientifically? (3) What would it not establish, and what independent evidence would
strengthen the conclusion? The core team may prioritize the most scientifically promising work even when
the scientific characterization is incomplete.
