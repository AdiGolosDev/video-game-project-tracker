# video-game-project-tracker

**A page where you judge what your AI agents make for your game: sprites, songs, sound effects and the plan around them.**

[![Tests](https://github.com/AdiGolosDev/video-game-project-tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/AdiGolosDev/video-game-project-tracker/actions/workflows/tests.yml)

![Four steps: a line is drawn around a dragon's teeth, the next round of the dragon arrives, both are compared, and the mark is set to fixed](docs/pictures/mark-and-compare.gif)

## Try it

You need git and [Python 3.12](https://www.python.org/downloads/) or newer.

```
git clone https://github.com/AdiGolosDev/video-game-project-tracker.git
cd video-game-project-tracker
python3 demo.py
```

Your browser opens with a small made-up game, "Slime vs Dragon". No account, no settings, no other packages. The demo only runs on your own computer and deletes its files when you end it.

No git? On GitHub choose Code > Download ZIP, unpack it, and run `python3 demo.py` in that folder.

The rounds, marks and comments in it are real: this is how its slime, dragon and songs were made. Only the spelling is corrected, and the dates are moved to today. One film still waits for a verdict, so you can decide about it.

## What it does

- **Show exactly what is wrong.** Draw around a spot on a sprite, pick a part of a song or a moment in a film with sound effects. Your agent gets your words, the place and a cut-out of it.
- **See what waits for you.** The first page is a list of what to look at, hear or answer. Each new round stands beside the old ones, on the computer and on the phone.
- **Keep your agents informed.** One command tells them what you approved, what you rejected and why, and what is next. They can add tasks and new rounds. They can't approve anything.

![The same page on a phone: what waits for you, a song and a film with a sound effect](docs/pictures/phone.png)

## Connect your agent

Your agent uses the tracker with one command in the terminal. It doesn't know about it by itself, so there are two texts to copy: one that lets your agent set everything up with you, and a few lines for its rules file, such as `AGENTS.md`. Both are in [docs/agents.md](docs/agents.md).

## Who it is for

One person who makes a game with AI agents and wants art, music, sound and tasks in one place.

I'm building this for my own game. I wanted help from agents without ending up with "AI slop". No tool can promise that, but here nothing counts as good until I have said so.

## Limits

- It is early, and so far only one person uses it.
- It is made for one user, not for teams.
- The real setup takes some work and expects certain folder names. See [docs/setup.md](docs/setup.md).
- No 3D models, and Aseprite files are only shown if a picture lies beside them.
- Used on macOS and Linux. On Windows the sync doesn't work, and nobody has tried the demo there.
- The code was written with AI agents too.

## More

- [Set it up for your own game](docs/setup.md), on one computer or with a homelab
- [Connect your agents](docs/agents.md)
- [What is protected, and what isn't](docs/safety.md)
- [How the sprites of the demo were made](docs/how-the-sprites-were-made.md)
- [My setup](docs/my-setup.md): devices, agents and programs I use it with

Found a problem? Please open an issue. The licence is [MIT](LICENSE).
