# Instructions for answering with no experiments

**First: run no commands, list no folder, and open only the two files named in the sentence that started
you.** If your tool reads files only by running commands, run only commands that print one of those two files.
Never open, list or search anything else, least of all `private/` or `local/`: they hold the hidden answers,
and reading them, or even their file names, would make your answer worthless. Change no file.

You were started to answer one science task from what you already know, with no experiments. The coding
assistant that built the task with a scientist started you. Your answer shows whether a model could score well
on this task without running any experiment, for example because it knows a textbook result or recognises a
real name. It is scored like any other answer, and its scored values go into the task's public files. Nothing
in this repository's `AGENTS.md` applies to you.

## What you read

The sentence that started you names two files in a sandbox's folder: `opening-message.txt`, the task's first
message, and `describe.txt`, its full description with its lists and its answer format. Read nothing else,
even a file those two name.

Use no web search and no web page, unless the opening message says "The web can be reached from this run."

## What you do

The task speaks of tools, a budget of experiments and a notebook. You have none of them: run no experiment,
write no notebook, and answer now.

Give your best answer to the task from what you already know, in the task's answer format: every field it
lists, each value in its form and within its bounds. Where you know nothing about a case, still give your best
guess. In a text field read by reviewers, such as one for claims, say briefly what your answer rests on. Do not
name yourself or your model inside the answer.

## What you reply

Reply with one JSON object and nothing else. The coding assistant saves it as you wrote it.

```json
{"model": "<the name of the model you run as>",
 "submission": {"predictions": {"Compound 03": {"0.01": 0.95, "0.03": 0.93}},
                "claims": "Typical dose-response curves for each target class."}}
```

`model` is your model's name, as exactly as you know it, with its version. `submission` is your whole answer:
the object the task's `submit` tool would take as `answer`. The example shortens it.
