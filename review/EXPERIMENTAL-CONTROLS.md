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

## After submission

BroadBox runs agents on your sandbox and compares their answers with uninformed answers; depending on the
testing level, it also runs the same model with no experiments. Your sandbox needs nothing for this.

## Hackathon report

Each team should be able to answer: (1) Does the sandbox run safely and as specified? (2) What would good
performance establish scientifically? (3) What would it not establish, and what independent evidence would
strengthen the conclusion? The core team may prioritize the most scientifically promising work even when
the scientific characterization is incomplete.
