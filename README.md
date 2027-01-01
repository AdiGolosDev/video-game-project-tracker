# video-game-project-tracker

A self-hosted project tracker for making games together with AI agents.

Agents can produce a lot, quickly. Deciding what's actually good is still your job. This tracker puts every sprite, song and sound effect in front of you to rate and comment on, and gives your agents a clear picture of what you approved, what you rejected and why. They can suggest things, but only you can approve them.

I'm building it for my own game, a typing roguelike. It's early and changes often.

## How it works

- **The server** runs `tracker.py`: the website, the ratings and the history of old versions. It needs Python 3.12 and git.
- **The computer with the game** runs `sync.py` every few minutes. It sends new files over SSH, fetches your ratings and moves approved art. It needs Python 3.12, ffmpeg and git.

You judge what your agents made, and keep your tasks and ideas next to it. Nothing you say is ever deleted, and a wrong tap can be undone right after.

Settings: [settings.example.toml](settings.example.toml) and [sync.example.toml](sync.example.toml). Start files for systemd and macOS are in `deploy/`. Choose the password with `tracker.py set-password`, and look at `sync.py --trial` before the first real sync.

## Agents

`agent.py` is the command agents use on the computer with the game (call it `tracker`). `tracker brief --role planner` prints a short text: what you said since their last session, what waits for you, and what is open. They can add tasks, propose ideas, hand things to you and say what is new in a round. They can't approve, answer or finish anything for you, because the server has no command for it.

They get an ssh key of their own that can do nothing else. Make one with `ssh-keygen -t ed25519 -N "" -f ~/.config/game-tracker/agent_key`, and add this line to `~/.ssh/authorized_keys` on the server, with the content of `agent_key.pub` at the end:

```
restrict,command="/usr/bin/python3 /home/me/tracker/tracker.py agent" ssh-ed25519 AAAA...
```

The role is only a name they type. It prevents mistakes and doesn't prove who it was.

Keep it inside your home network or a private VPN. It isn't made to be reachable from the internet.

Tests: `python3 -m unittest discover tests`

## License

[MIT](LICENSE)
