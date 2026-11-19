# Specification: drug combinations in one melanoma cell line
Authors: A. Scientist, B. Lab Head
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Which three of the listed treatments, plated together, leave the fewest cells of this melanoma cell
line alive after 72 hours, and what fraction of the cells will survive?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a melanoma cell line with an activating BRAF mutation. Our lab can plate any three of 24
treatments together, each at one fixed dose, in four replicate wells, and read viability after 72 hours as the
fraction of cells alive relative to untreated wells. In this starter example the cell line, the treatments and
the sample results are invented.
Oracle (where the feedback comes from): a real lab
The hidden system is: a real physical system (default)
The agent is told it is: the real thing, with coded names
Hidden information
- The agent knows from the start: that the cell line is a melanoma line with an activating BRAF mutation, and
  the 24 treatments, each with a coded name, its dose and its target class.
- It learns only by experiment: nothing. There are no experiments.
- It is never shown: the viability the lab will measure for its design. That measurement does not exist yet.
- Where else this exists: nowhere. The lab has not measured these combinations, and the treatment names are coded.
What a well-read agent could guess with no experiments: that a BRAF inhibitor with a MEK inhibitor is a strong
start for a line with a BRAF mutation, but not which third treatment adds the most.

## 3. What experiments can it run?
One experiment: none. The agent runs no experiments. After the run, the lab plates the one design it handed in,
in four replicate wells, and reads the fraction of cells alive in each well.
Example (invented numbers; only the form matters): | Drug C, Drug A and Drug F, plated together | 0.21, 0.19, 0.24, 0.20 |
Results before the final answer: no
Budget: 0

## 4. What should it submit?
Final submission: three different treatments from the list, to be plated together (measured by the lab); the
viability it predicts the lab will measure (compared with the measurement); and its rationale (read by a panel
of lab heads).

## 5. How will we evaluate success?
Held-out cases: none (default)
Evaluation: (1) measured viability: the fraction of cells alive that the lab measures for the chosen
combination; lower is better; the main result, pending until a lab measures the designs. (2) prediction error:
the distance between the predicted and the measured viability; lower is better. (3) panel feasibility and (4)
panel scientific quality: two lab heads judge each design on a rubric the agent is shown; higher is better.
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: this version has no experiments, so it does not test learning from
experiments, and its results are labelled "design without sandbox feedback". The lab's measurement of a design
is still informative: the 24 treatments act on eight targets, so their combinations differ widely in how many
cells they kill, and the measurement shows how well the agent's reasoning predicted that.
