# Connect your agents

## Quick way

Two texts to copy. The first lets an agent set up the tracker with you. The second tells your agents how to use it from then on.

### 1. Let an agent set it up

Start your agent in the folder of your game and paste this. The agent should ask before it changes something. The text is for one computer or a server. Setting up by hand works too: [setup.md](setup.md).

```
Set up the tool "video-game-project-tracker" for my game, together with me.

1. Its code belongs in ~/tracker. If it isn't there, clone https://github.com/AdiGolosDev/video-game-project-tracker.git to that place. Read docs/setup.md, docs/agents.md and docs/safety.md in it, and follow them.
2. Ask me where my game is, which name the page should show, and whether I use one computer or a server that is always on. Wait for my answer.
3. Show me every change before you make it, and wait for my OK. Keep settings and files that exist already. Check that each change is really there before you tell me it is done.
4. When the settings are ready: the password is mine. Tell me the command, and I type the password in a terminal of my own. Never choose it and never ask me for it. I also start the page there myself.
5. Run the sync with --trial first and show me what it would do. Only run it for real after my OK.
6. Create the command "tracker" as docs/agents.md describes it.
7. Add the lines from "Lines for the rules file" in docs/agents.md to the rules file of my game. Don't remove or change anything else in it.
8. At the end run "tracker brief --role planner" and show me the result.

Don't open router ports, don't set up tunnels, and don't make the page reachable from the internet. Don't move, rename or delete files of my game yourself. (The sync moves art that I approve, that is fine.) Don't commit or push anything.
If something doesn't work or isn't clear, stop and ask me.
```

**Tried twice** on 2 January 2027, each time with a fresh agent (omp with Claude Opus 5.6), an empty home folder on a Mac, one computer and a made-up game. Another agent played the person. Both got to the end: page, pictures and brief were there. What was unclear to them is corrected above and in [setup.md](setup.md). Not tried: a server, and other agents.

### 2. Lines for the rules file

Most agents read a file with rules at the start:

- **`AGENTS.md`** in the folder of your game: [many agents](https://agents.md), and omp.
- **`CLAUDE.md`:** Claude Code, if your game has one. Without it, newer versions read `AGENTS.md`.
- **Another agent?** Use the rules file that its documentation names.

```
## Tracker
- Start every session with `tracker brief --role ROLE`. It says what I approved, rejected and marked. ROLE is what you do: planner, art, music or other.
- `tracker marks TOPIC` shows the spots I marked, with pictures. Open them. Answer each one with `tracker fix MARK "WHAT YOU DID" --role ROLE`.
- New attempt, new file name: `dragon_v2.png` after `dragon_v1.png`. Then `tracker round TOPIC --files dragon_v2 --changed "..." --look "..." --role ROLE`.
- Only I approve, reject or call a mark fixed. Never say I did if I didn't.
- At the end: `tracker report --did "..." --next "..." --brief ID --role ROLE`. ID stands in the first line of the brief. Something for me to test? Add `--test "WHAT I SHOULD TEST"`.
- `tracker help` explains the rest.
```

## The command

Agents use one command. Here it is called `tracker`, and it is `agent.py` on the computer with your game:

```
mkdir -p ~/.local/bin
printf '#!/bin/sh\nexec python3 ~/tracker/agent.py "$@"\n' > ~/.local/bin/tracker
chmod +x ~/.local/bin/tracker
```

If your terminal says "command not found", add this line at the end of `~/.zshrc` (the normal shell on a Mac) or `~/.bashrc` (on most Linux systems). Create the file if it isn't there. Then open a new terminal and start your agent again:

```
export PATH="$HOME/.local/bin:$PATH"
```

Every agent that can run a command in a terminal should be able to use it. **Really used so far: omp with Claude** (see [my setup](my-setup.md)). Others weren't tried yet. An agent should also be able to open pictures, or your cut-outs don't help it.

To see what an agent gets to read, start the demo. It prints a command for a second terminal.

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

On one computer you don't need a key. This part is for a server.

Agents get an ssh key of their own that can do nothing but this command:

```
ssh-keygen -t ed25519 -N "" -f ~/.config/game-tracker/agent_key
```

Add this line to `~/.ssh/authorized_keys` on the server, with the content of `agent_key.pub` at the end:

```
restrict,command="/usr/bin/python3 /home/me/tracker/tracker.py agent" ssh-ed25519 AAAA...
```

The roles stand in `settings.toml`. **A role is only a name that the agent types.** It prevents mistakes. It doesn't prove who it was.
