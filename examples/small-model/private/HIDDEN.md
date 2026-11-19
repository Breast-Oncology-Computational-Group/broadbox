# Hidden notes: buffer design for enzyme stability
The hidden mechanism, in words: the model was fitted to measurements simulated from a rule written in
`maintainers/make_small_model.py`, and it follows that rule closely. The melting temperature starts at 50
degrees Celsius. pH has an optimum near 6.2, below the textbook buffer: each step of one pH unit away from it
costs more than the one before, so pH 5.0 costs 2 degrees and pH 9.0 about 11. Sodium chloride helps up to
about 150 mM, by almost 5 degrees, with most of the gain by 100 mM; above 150 mM it costs about 1 degree per
80 mM, so 500 mM keeps less than 1 degree of the gain. Glycerol helps by up to about 3.4 degrees, with most of
the gain by 10 percent. Additive A helps by 2 degrees, B by 0.8 and D by 0.3; C costs 1.5, E costs 0.4 and F
costs 3. Additive G interacts with salt: it helps only when little sodium chloride is present, by about 9.5
degrees with no salt, 3.3 degrees at 25 mM and 0.6 degrees at 50 mM, and it costs 1.1 to 1.5 degrees at 100
mM or more. So the most stable buffers have pH 5.5 to 6.5, no sodium chloride, 10 to 20 percent glycerol and
Additive G. Varying one choice at a time from a middle recipe with 100 mM sodium chloride shows Additive G as
harmful, so that route ends at Additive A with about 150 mM sodium chloride, about 3 degrees lower.
What the system really is: an invented example that stands in for a lab's model, so the starter example runs
with no real data. The enzyme, the additives, the 2,000 measured buffers and the model are all invented. The
model is a ridge regression on which value of each choice a recipe has and on every pair of values, fitted on
1,600 simulated buffers.
