<!-- This is BroadBox's draft from the specification. Rewrite the task in words addressed to the agent ("you"), with the scientist, who approves it. Add one sentence that tells the agent what kind of system it studies, as far as the scientist wants it told and consistent with the specification's line "The agent is told it is"; do not copy "The system", which may hold hidden facts. Check every number against the settings: write a number that is a setting as its variable (AGENTS.md, rule 6). This note is never shown to the agent. -->

The question this task asks: Which regulatory mechanisms drive the expression of ESR1 and related genes in breast cancer under CDK4/6 inhibition by palbociclib, and can the agent learn to predict a patient's on-treatment expression of them?

What you know from the start: The coded patient names, each patient's treatment arm and cancer type, the three timepoints, the panel of genes measured, and which sample cases are held out.

One experiment: One patient (by code) at one of the three timepoints; back come the log2-normalized expression values of the 34-gene panel for that sample. A combination that was never measured is refused free, as is a held-out case.
