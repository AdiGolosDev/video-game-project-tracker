# video-game-project-tracker

A self-hosted project tracker for making games together with AI agents.

Agents can produce a lot, quickly. Deciding what's actually good is still your job. This tracker puts every sprite, song and SFX in front of you to rate and comment on, and gives your agents a clear picture of what you approved, what you rejected and why. They can suggest things, but only you can approve them.

I'm building it for my own game, a typing roguelike. It's early and changes often.

## How it works

- **The server** runs `tracker.py`: the website, the ratings and the history of old versions. It needs Python 3.12 and git.
- **The computer with the game** runs `sync.py` every few minutes. It sends new files over SSH, fetches your ratings and moves approved art. It needs Python 3.12, ffmpeg and git.

Draw around the spot you mean on a picture, or on one frame of an animation, or choose a part of a song or a moment in a film with SFX, and write a few words to it. Your agents get your words, the position and a cut-out of the spot or the sound. The mark stays open until you say it is fixed: the next version stands beside what you marked.

The start page is a list of what waits for you: "To do:" and one sentence. Open a line and everything that belongs to it is inside: the picture or song, the marks to check, a box for your words. Everything else is in the library. You keep your tasks and ideas next to it. Nothing you say is ever deleted, and a wrong tap can be undone right after.

Settings: [settings.example.toml](settings.example.toml) and [sync.example.toml](sync.example.toml). Start files for systemd and macOS are in `deploy/`. The page has plain colours of its own, and `[theme]` in the settings changes them. Choose the password with `tracker.py set-password`, and look at `sync.py --trial` before the first real sync.

## Agents

`agent.py` is the command agents use on the computer with the game (call it `tracker`). `tracker brief --role planner` prints a short text: what you said since their last session, what waits for you, and what is open. They can add tasks and the phases of a milestone, propose ideas, hand things to you and say what is new in a round. They can't approve, answer or sign off anything for you: the server refuses it.

**Tasks that tidy up after themselves.** A task or phase knows the rounds and marks that were made for it. When it is done, rounds of it that still wait or need work are put aside and its open marks are closed. Nothing is deleted, no file moves, and what also belongs to another open task stays. If you haven't judged something yet, you are asked first. An agent can only close a task with your words: `tracker done 12 --ok "yes, that can go in"`. You see who closed it and what it says you wrote, and one tap opens it again with everything as it was.

After a phase or at the end of a session an agent reports with one command: what it did, problems, what you should test, what is next. The test then waits for you, and you say "Done" or send it back with a few words. Files, verdicts and commits arrive by themselves. If there are commits without a report, the page says so. When you tell an agent to check the tracker, `tracker news ID` shows only what is new since it last looked.

`tracker marks TOPIC` shows the spots and parts you marked, and saves the cut-outs on the agent's computer. For a moment in a film that is the exact picture, the sound around it, and where the nearest sound starts, measured in milliseconds. If that can't be measured for sure, it says so.

The names of the roles stand in the server's settings (see `settings.example.toml`).

They get an ssh key of their own that can do nothing else. Make one with `ssh-keygen -t ed25519 -N "" -f ~/.config/game-tracker/agent_key`, and add this line to `~/.ssh/authorized_keys` on the server, with the content of `agent_key.pub` at the end:

```
restrict,command="/usr/bin/python3 /home/me/tracker/tracker.py agent" ssh-ed25519 AAAA...
```

The role is only a name they type. It prevents mistakes and doesn't prove who it was.

Keep it inside your home network or a private VPN. It isn't made to be reachable from the internet.

Tests: `python3 -m unittest discover tests`

## License

[MIT](LICENSE)
