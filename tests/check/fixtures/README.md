# Sandboxes from the usability trials

Two sandboxes that fresh coding assistants built with simulated scientists, from the starter repository alone
(2026-11-18). They are kept as they were packed, because each hit a defect of `check` that its tests now hold:

- `yeast-growth/`: recorded measurements with coded names, a listed held-out set of conditions kept in a
  private file, a custom `evaluate`, and `Budget: not sure`. Its instruction file and its example final
  submission were `check`'s own unedited drafts, so they are left out here and a run drafts them again. Its
  budget is 27, the number `broadbox.spec.not_sure_budget` gives for 106 possible requests.
- `enzyme-inhibitor/`: an invented enzyme with two variants and a `choice` among four as its primary result,
  which scores 0 or 1. Its example final submission was `check`'s own draft and is left out.

The people and data in them are invented. Tests copy a fixture before they change or check it.
