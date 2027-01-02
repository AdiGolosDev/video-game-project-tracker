# My setup

This is how I use and build the tracker. It is an example, not a requirement.

## The devices

- **A MacBook.** The game is here, the AI agents work here, and so do Aseprite and Reaper.
- **An old laptop with Linux,** always on. It runs the tracker and keeps the history and the backups.
- **An Android phone.** For reviewing: look, listen, mark, approve.

At home everything talks over the home network. When I'm out, the phone and the MacBook reach the laptop through a private VPN (Tailscale). Nothing is open to the internet.

## The agents

- **Model:** Claude Opus 5.6 with medium thinking, in [omp](https://github.com/can1357/oh-my-pi).
- **Two sessions:** one works on the game and plans, one builds this tracker. Each has its own rules file.
- **For art:** an [MCP server for Aseprite](https://github.com/with-pebbly/aseprite-ai-artist), so that the agent can use Aseprite's drawing tools.
- **For music:** an [MCP server for Reaper](https://pypi.org/project/twelvetake-reaper-mcp/), so that the agent can work in a Reaper project.

An MCP server is a small program that gives an agent the tools of another program.

## What was made how

| | Made with |
|---|---|
| Slime, rounds 1 to 3, and dragon, rounds 1 and 3 | The Aseprite MCP server |
| Dragon, round 2 | A Python script, only imported into Aseprite. [Why that went wrong](how-the-sprites-were-made.md) |
| Songs and the landing sound of the demo | Python code in this repo, not Reaper |
| Music of my own game | Reaper. It isn't part of this repo |

The demo was made with the same model and setting.

## What this means for you

**The results depend heavily on how you make your art and music, and on the model.** With other programs, another model or your own drawings, your rounds will look different.

The tracker doesn't make anything better by itself. It only shows you what to send back, and tells your agent exactly why.
