# Setup

Do this once, before the event. It installs BroadBox and this starter repository on your laptop. If a step
fails, bring your laptop to the install desk on the morning of Day 1.

After setup your coding assistant types the commands for you. The one exception is trying an agent on your
sandbox, described at the end.

## What you need

- A laptop running macOS or Linux, or Windows with WSL2 (explained in step 1).
- A coding assistant: an AI tool that writes and runs software for you.
  [TO BE SET BY THE CORE TEAM: which coding assistant BroadBox provides to a team that has none, and who pays
  for it.]
- Docker is optional, and most teams do not need it. See "Docker" below.

You do not need to install Python yourself. The installer below, `uv`, downloads its own copy of Python, so the
Python version on your laptop does not matter.

## 1. Install uv

`uv` is a small program that installs Python and BroadBox. Open a terminal, the window where you type commands
(on a Mac, the Terminal app, in Applications, then Utilities), and paste the one line for your computer.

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
git clone [TO BE SET BY THE CORE TEAM: repository URL]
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

- Your coding assistant will ask your permission before it runs a command or edits a file, unless you allow
  it. [TO BE SET BY THE CORE TEAM: permission settings for each supported coding assistant, so that `broadbox`
  commands and edits inside this repository run without a prompt each time. None are provided yet.]
- [TO BE SET BY THE CORE TEAM: whether a team receives a BroadBox model key in this version, and where it
  goes. No command of version 0.1 uses one.]
- A coding assistant sends what it reads to the company that provides its model. For that reason it is told to
  ask you what is sensitive before it reads any values of your private data, to work from column names and
  summaries such as counts and averages, and to ask again before it reads whole rows.

## 6. Start

Open your coding assistant in this folder and give it one sentence:

```
Read AGENTS.md and help me build my sandbox.
```

From then on, the assistant asks the questions and types the commands.

## Trying an agent on your sandbox

This is optional, and skipping it costs nothing. When your sandbox passes its tests, your coding assistant
starts a trial run and gives you a few lines to paste. You open a new terminal window, paste the lines one at a
time to start an agent program there (Claude Code, Codex CLI or OpenCode), and give it the first message your
assistant points you to. No Docker is needed. The agent program uses your own account with its company, and
that company sees the measurements the agent asks for. When the agent hands in its answer, your coding
assistant shows you what happened.

Paste the lines exactly as given. They let the agent program wait up to 300 seconds (5 minutes) for each result
from your sandbox. A program's own settings wait less: OpenCode gives up after 60 seconds, and Claude Code
connected this way stops waiting when nothing has come back after 60 seconds. With those, an experiment that
takes longer than about a minute would look to the agent like a failure, although it ran.

Your coding assistant never plays the agent itself, because it has seen your hidden data. The trial agent runs
on your computer and could read your files, so a trial is your own test and never an official score. With
unpublished data it is reasonable to skip the trial. When BroadBox runs agents itself, they will not see your
files.

## Docker (optional)

Docker runs software in a sealed box on your computer. Only the full test of your sandbox needs it: the same
checks your assistant runs, repeated inside such a sealed box. BroadBox runs that full test itself on the
version you submit. You can build, test, try an agent and submit without Docker. In this version the full test
has not yet been tried on a laptop. If Docker is running, `pack` uses it for the full test, which can take 20
minutes or more.

If you want it, install Docker Desktop from https://docs.docker.com/get-started/get-docker/ once. Nobody needs
to configure it. On a laptop that your institute manages, installing Docker may need the administrator.

## Submitting

Your coding assistant prepares two files on your computer, each an archive (one compressed file that holds
many): a public archive, and a private archive with your hidden files. It also gives you a few lines to paste
into the submission form, naming each archive with its digest, a fingerprint that shows the file arrived
unchanged. Preparing the files sends nothing. The form does not exist yet; its link will be here:
[TO BE SET BY THE CORE TEAM: link to the submission form.]

Hidden files can total at most 2 GB (this limit may change). Your hidden files go to BroadBox's core team only
with your permission, which your coding assistant asks for. "Not yet" is a fine answer while you build. When
BroadBox runs agents on your sandbox, they see only the results of the experiments they ask for, and those
results pass through the AI companies whose models run the agents.
[TO BE SET BY THE CORE TEAM: who at BroadBox can read a private archive, how long it is kept, and how to have it
deleted.]
