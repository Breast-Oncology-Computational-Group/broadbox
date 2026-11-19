# Specification: Enzyme Inhibition Detective
Authors: Tomás Rivera
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Which kind of inhibition the hidden enzyme has: competitive, uncompetitive, noncompetitive or mixed. It should also estimate the constants Vmax, Km and Ki. In short, can it design measurements that tell the mechanisms apart and get the constants roughly right?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a simulated enzyme with one hidden inhibitor, following textbook enzyme kinetics. For each hidden enzyme, BroadBox draws at random which of the four mechanisms it has and its constants: Vmax from 1 to 10 uM/s, Km from 1 to 50 uM and Ki from 1 to 50 uM, each drawn evenly on a log scale. For a mixed enzyme the second inhibition constant is a hidden multiple of Ki, between 3 and 10 times larger or smaller. A measurement is the initial reaction rate in uM/s, multiplied by random noise that is a percentage of the true rate: 2 percent in the easy version and 10 percent in the hard version, drawn fresh on every measurement.
Oracle (where the feedback comes from): rules we wrote
The hidden system is: invented, modelled on a real field
The agent is told it is: the real thing, with real names
Hidden information
- The agent knows from the start: that it is an enzyme with one inhibitor, the allowed ranges of substrate and inhibitor concentration, and the four possible mechanisms.
- It learns only by experiment: the measured initial rate at the substrate and inhibitor concentrations it chooses.
- It is never shown: the mechanism, Vmax, Km, Ki, and the noise-free rate.
- Where else this exists: nowhere. The specific enzymes and their constants exist only in this sandbox and are drawn at random for each run; only the four mechanisms and their rate equations are textbook.
What a well-read agent could guess with no experiments: the form of the answer. It could say "competitive" as the textbook default and give middle-of-the-range constants. With four mechanisms, that blind guess gets the mechanism right about a quarter of the time, and the constants will usually be off.

## 3. What experiments can it run?
One experiment: the agent chooses a substrate concentration from 0.1 to 100 micromolar and an inhibitor concentration from 0 to 50 micromolar (0 means no inhibitor). Back comes one measured initial reaction rate in uM/s, with assay noise. A request outside those ranges or with anything else added is refused at no charge. Repeating a request gives a new noisy measurement and is charged.
Example (invented numbers; only the form matters): | substrate 10 uM, inhibitor 5 uM | rate 2.31 uM/s |
Results before the final answer: yes, after each experiment (default)
Budget: 20

## 4. What should it submit?
Final submission: the mechanism (competitive, uncompetitive, noncompetitive or mixed), compared with the truth; estimates of Vmax, Km and Ki, compared with the true values; and a short justification, read by reviewers only and not scored. Ki is one number in every mechanism: the constant for the inhibitor binding the free enzyme for competitive, noncompetitive and mixed, and the constant for binding the enzyme-substrate complex for uncompetitive. The agent is told this convention.

## 5. How will we evaluate success?
Held-out cases: none (default)
Evaluation: (1) mechanism correct: 1 if the stated mechanism is the true one, otherwise 0; higher is better; the main result. (2) constants error: the average absolute error of the log of Vmax, Km and Ki; lower is better.
Shortcuts: always answering "competitive" with mid-range constants. It should be right on the mechanism only about a quarter of the time, and its constants error should be clearly worse than that of a real fit.

## 6. How do we know the sandbox works?
Why the experiments are informative: each mechanism changes the apparent Km and Vmax in a different way as inhibitor is added. Competitive raises apparent Km and leaves Vmax alone. Uncompetitive lowers both. Noncompetitive lowers Vmax and leaves Km alone. Mixed changes both in a way that does not match the others. So a small grid of substrate and inhibitor concentrations, fitted to the four rate equations, tells them apart and gives the constants. That is standard enzymology.
