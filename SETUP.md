# Setup

Do this before the event if you can, or at the start of Day 1. It installs BroadBox and the starter repository
on your laptop. If a step fails, bring your laptop to the install desk on the morning of Day 1. After setup
your coding assistant types the commands for you. The one exception is trying an agent on your sandbox,
described at the end.

## What you need

- A laptop running macOS or Linux, or Windows with WSL2 (explained in step 1).
- A coding assistant: an AI tool that writes and runs software for you. Use any one you like. BroadBox
  provides credits for Claude and Devin.
- Docker is optional, and most teams do not need it. See "Docker" below.

You do not need to install Python yourself. The installer below, `uv`, downloads its own copy of Python, so the
Python version on your laptop does not matter.

## 1. Install uv

`uv` is a small program that installs Python and BroadBox. Open a terminal (on a Mac, the Terminal app, in
Applications, then Utilities), and paste the one line for your computer.

On macOS or Linux:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, BroadBox is tested only through WSL2, which runs Linux inside Windows. Open PowerShell as
administrator (right-click it and choose "Run as administrator"), run this line, and restart the computer:

```
wsl --install
```

Then open "Ubuntu" from the Start menu, set a user name and password when asked, and paste the macOS or Linux
line above into that window. Do every later step in that window.

Close the terminal and open a new one, so that it finds `uv`.

## 2. Get this repository

```
git clone https://github.com/kev489/broadbox-starter.git
```

Then move into the folder it created, for example `cd broadbox-starter`.

On a Mac, the first use of `git` may ask to install the command line developer tools. Accept, wait for it to
finish, and run the line again.

## 3. Install BroadBox

Inside that folder, run:

```
uv sync
```

## 4. Test it

```
uv run broadbox --version
```

It should print `broadbox` followed by a version number, such as `broadbox 0.1.0`. If it does, setup
worked.

## 5. Set up your coding assistant

Install the coding assistant you chose and sign in, following its own instructions. To use BroadBox's credits
for Claude or Devin, ask the organizers. On Windows, install and run it inside the Ubuntu window, like
everything else here, so that it finds `uv` and this folder.

Devin works on its own computer in the cloud, not on your laptop. Give it this repository and your data files
there, and download the two archives from its chat when it has packed them. When you want to see an agent try
your sandbox, Devin starts a second Devin on its computer for you.

You can turn on auto-approve, so your coding assistant runs commands and edits files without asking you each
time.

## 6. Start

Open your coding assistant in this folder and give it one sentence:

```
Read AGENTS.md and help me build my sandbox.
```

From then on, the assistant asks the questions and types the commands.

## Trying an agent on your sandbox

When your sandbox passes its tests, you may want to see what an agent would do in your sandbox, so your coding
assistant starts a trial run and gives you a few lines to paste. You open a new terminal window, paste the lines
exactly as given, one at a time to start an agent program there (Claude Code, Codex CLI or OpenCode), and give
it the first message your assistant points you to. No Docker is needed. When the agent hands in its answer, your
coding assistant shows you what happened.

If an experiment in your sandbox takes longer than 30 seconds, the agent is told it is still running and gets
the report when it finishes. The lines you paste let the agent program wait up to 5 minutes for one answer, so
keep them exactly as given. If your sandbox's code needs a GPU, ask your coding assistant to start the trial on a
computer that has one.

Your coding assistant never plays the agent itself, because it has seen your hidden data. The trial agent runs
on your computer and could read your files, so a trial is your own test and never an official score. When
BroadBox runs agents itself, they will not see your files.

## Docker (optional)

Docker runs software in a sealed box on your computer. Only the full test of your sandbox needs it: the same
checks your assistant runs, repeated inside such a sealed box. BroadBox runs that full test itself on the
version you submit. You can build, test, try an agent and submit without Docker. In this version the full test
has not yet been tried on a laptop, and it can take 20 minutes or more, so `pack` runs it only when your
coding assistant asks for it with `--full`.

If you want it, install Docker Desktop from https://docs.docker.com/get-started/get-docker/ once. Nobody needs
to configure it. On a laptop that your institute manages, installing Docker may need the administrator.

## Submitting

Your coding assistant prepares two files on your computer: a public archive, and a private archive with your
hidden files. It also gives you a few lines to paste into the form, naming each archive with its fingerprint,
which shows the file arrived unchanged. Preparing the files doesn't send anything.

Submit with this form: https://docs.google.com/forms/d/11EG7PvhreI0KJtYmBo60a9e8YBN0tnorykAFQIG7Zps/viewform.
You will need:

- your team's Google Doc: a Google Doc your team makes for its notes, where we add your overnight results.
  Share it with kchafloq@broadinstitute.org and sdufays@broadinstitute.org as **editors**, so we can write in it;
- the public archive, or a link to your GitHub repository instead. If the repository is private, add kev489
  and sdufays as collaborators;
- the private archive;
- the lines your coding assistant gave you after packing, if you have them. They let us check that the files
  arrived unchanged, and a submission without them is still accepted.

Your hidden files go to BroadBox with your submission. Agents never see them, only the results of the
experiments they ask for. Each archive can be up to 10 GB. If you can't upload the private archive, put the
private folder in a private GitHub repository instead (your coding assistant can add it), or ask us at the
event. It must be a new repository created as private, not a fork of this starter: a fork of a public
repository is public.

Submit by 6 PM on Tuesday, December 1. Submit as soon as your sandbox passes its checks, then keep improving it
and submit again: each submission replaces the one before, and we run the latest one that passes.
