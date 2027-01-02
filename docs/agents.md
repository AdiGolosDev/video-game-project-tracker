# Connect your agents

Agents use one command. Here it is called `tracker`, and it is `agent.py` on the computer with your game:

```
printf '#!/bin/sh\nexec python3 ~/tracker/agent.py "$@"\n' > ~/.local/bin/tracker
chmod +x ~/.local/bin/tracker
```

Every agent that can run a command in a terminal should be able to use it. **Really used so far: omp with Claude** (see [my setup](my-setup.md)). Others weren't tried yet. An agent should also be able to open pictures, or your cut-outs don't help it.

To see what an agent gets to read, start the demo. It prints a command for a second terminal.

## Lines for your AGENTS.md

Agents don't know about the tracker by themselves. Put this into the file with the rules of your game, and change the role:

```
## Tracker
- Start every session with `tracker brief --role art`. It says what I approved, rejected and marked.
- `tracker marks TOPIC` shows the spots I marked, with pictures. Open them. Answer each one with `tracker fix`.
- New attempt, new file name: `dragon_v2.png` after `dragon_v1.png`. Then `tracker round TOPIC --files dragon_v2 --changed "..." --look "..." --role art`.
- Only I approve, reject or call a mark fixed. Never say I did if I didn't.
- At the end: `tracker report --did "..." --next "..." --role art`.
- `tracker help` explains the rest.
```

## What they can do

- **Read:** `brief`, `news`, `show` and `marks`.
- **Write:** add tasks, phases of a milestone, questions and ideas. Say what is new in a round. Hand something to you to look at. Report at the end.
- **Close a task,** but only with your words: `tracker done 12 --ok "yes, that can go in"`. You see who closed it and what it claims you wrote, and one tap opens it again.
- **Not approve, not answer for you, not sign off.** These commands don't exist on the server, so there is nothing an agent could call.

For a moment in a film, `tracker marks` brings the exact picture, the sound around it, and where the nearest sound starts, in milliseconds. If that can't be measured for sure, it says so.

Without a connection an agent reads the last copy. What it writes is kept and sent later.

## Tasks tidy up after themselves

A task knows the rounds and marks that were made for it. When it is done, its rounds that still wait are put aside and its open marks are closed. Nothing is deleted and no file moves. If you haven't judged something yet, you are asked first.

## The key

Agents get an ssh key of their own that can do nothing but this command:

```
ssh-keygen -t ed25519 -N "" -f ~/.config/game-tracker/agent_key
```

Add this line to `~/.ssh/authorized_keys` on the server, with the content of `agent_key.pub` at the end:

```
restrict,command="/usr/bin/python3 /home/me/tracker/tracker.py agent" ssh-ed25519 AAAA...
```

The roles stand in `settings.toml`. **A role is only a name that the agent types.** It prevents mistakes. It doesn't prove who it was.
