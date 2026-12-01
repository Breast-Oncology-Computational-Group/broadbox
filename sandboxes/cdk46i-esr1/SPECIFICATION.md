# Specification: palbociclib-esr1-response
Authors: Angel Anguiano, Andrea Perry, Diana Garcia

## 1. What should the agent discover?
Question: Which regulatory mechanisms drive the expression of ESR1 and related genes in breast cancer under
CDK4/6 inhibition by palbociclib, and can the agent learn to predict a patient's on-treatment expression of
them? (drafted by the assistant, confirmed)
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: bulk RNA-seq of breast-cancer patient tumours under CDK4/6i-containing therapy or control
treatments: 602 samples from 562 patients in five cohorts, most pre-treatment, some paired with a sample at
progression or surgery. (drafted by the assistant, confirmed)
Oracle (where the feedback comes from): recorded measurements
The hidden system is: a real physical system (default)
The agent is told it is: the real thing, with coded names
Hidden information
- The agent knows from the start: the coded patient names, each patient's treatment arm and cancer type, the
  three timepoints, the panel of genes measured, and which sample cases are held out. (drafted by the
  assistant, confirmed)
- It learns only by experiment: the 34-gene expression values of each sample it pays for. (drafted by the
  assistant, confirmed)
- It is never shown: the expression values of the held-out samples. (drafted by the assistant, confirmed)
- Where else this exists: published. The measurements come from public GEO series. (drafted by the assistant,
  confirmed)
What a well-read agent could guess with no experiments: from the PEARL trial, that resistance is a shift from
CDK4/6 dependence to CDK2-driven proliferation (non-luminal state, CCNE1) with a mitotic-kinase vulnerability
(PLK1); also common textbook mechanisms such as activating ESR1 mutations.

## 3. What experiments can it run?
One experiment: one patient (by code) at one of the three timepoints; back come the log2-normalized expression
values of the 34-gene panel for that sample. A combination that was never measured is refused free, as is a
held-out case. (drafted by the assistant, confirmed)
Example (invented numbers; only the form matters): | Patient 003, pre-treatment | ESR1 6.84, CCNE1 2.03,
MKI67 5.18, and the other 31 panel genes | (drafted by the assistant, confirmed)
Results before the final answer: yes, after each experiment (default)
Budget: 148 experiments

## 4. What should it submit?
Final submission: a predicted log2-normalized expression value (sensible range 0 to 17) for each of the 34
panel genes in each held-out sample, compared with the measured values; and a short account of the regulatory
response to palbociclib that the experiments support, read by expert judges. (drafted by the assistant,
confirmed)

## 5. How will we evaluate success?
Held-out cases: told to the agent, the later samples (at progression or at surgery) of 10 treated patients who
each also have a pre-treatment sample the agent can measure; our own list. (drafted by the assistant,
confirmed)
Evaluation: (1) average absolute difference between predicted and measured expression over every held-out
sample and gene; lower is better; the main result. (2) how well the predictions order the held-out patients
by expression, averaged over the genes; higher is better. (3) how well the account of the regulatory response
is supported, judged by experts against their rubric (stays pending until judged). (drafted by the assistant,
confirmed)
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: paired pre-treatment and later samples let the agent learn which baseline
patterns predict on-treatment expression, and the hundreds of unpaired samples reveal the regulatory
relationships between the genes; the held-out patients' baseline samples stay open, so predictions can be
tailored to them. (drafted by the assistant, confirmed)
