# Set it up for your own game

Your agent can do this with you: [a text to copy](agents.md#quick-way). By hand, go on here.

The demo needs none of this. For your own game there are two parts:

- **The tracker,** `tracker.py`: the page, your ratings and the history of old versions.
- **The sync,** `sync.py`: it looks at your game's folder, hands new files to the tracker and moves approved art.

Both can run on one computer, or on two.

## Which way fits you?

| | One computer | A homelab, or any computer that is always on |
|---|---|---|
| Good for | Starting. No second machine | Reviewing at any time, also while your computer is off |
| You need | Python 3.12, git, ffmpeg | The same, plus a second computer with Linux, ssh and a bit of Linux knowledge |
| Steps | 6 | About 12 |
| Backups | On the same disk. Copy them somewhere else yourself | Each side keeps some: the server every night, your computer with the sync |
| Your phone | See below | Works in your home network, and outside with a private VPN |
| Tried? | These steps, from an empty folder, on a Mac | It is how [my setup](my-setup.md) runs. Nobody has followed these steps from the start yet |

Not sure? Start with one computer.

- [One computer](#one-computer)
- [A homelab](#a-homelab)

Please read [what is protected, and what isn't](safety.md), too.

## Your folders

The names of these folders are fixed for now:

| Folder in your game | What it shows |
|---|---|
| `art/draft` | New pictures. An approved one **is moved** to `art/finished-potential` by the sync |
| `art/finished-potential`, `art/finished-inuse` | Approved art, and art that the game already uses |
| `music/exports`, `music/in-game` | Songs. They are never moved |
| `music/sfx/review/NAME/` | One film per version of a sound: `A.mp4`, `B.mp4`, and `about.json` with a few words about each |

Needed are `art`, `music/exports`, `music/in-game` and `music/sfx`, even if they are empty: the sync stops if one is missing. Git doesn't keep empty folders, so after a fresh clone of your game you may have to create them again.

Rounds come from file names: `dragon_v2.png` is round 2 of `dragon_v1.png`.

## One computer

**1.** `python3 --version` has to say 3.12 or higher. Then get the code and the two settings files:

```
git clone https://github.com/AdiGolosDev/video-game-project-tracker.git ~/tracker
mkdir -p ~/.config/game-tracker
cp -n ~/tracker/settings.example.toml ~/.config/game-tracker/settings.toml
cp -n ~/tracker/sync.example.toml ~/.config/game-tracker/sync.toml
```

`cp -n` keeps a file that is there already. One setup is for one game: settings of another game have to be changed or put aside first. Two games side by side weren't tried.

**2.** In `settings.toml`, set the name of your game (`project`). Then change `hosts` and `networks`, and add `listen` and `allow_this_computer`, so that only this computer gets an answer. They have to stand above the part `[theme]`:

```
listen = "127.0.0.1"
hosts = ["127.0.0.1"]
networks = ["127.0.0.0/8"]
allow_this_computer = true
```

`allow_this_computer` is only for a computer without a public tunnel. That is a program such as ngrok or cloudflared that makes a page of yours reachable from the internet. If you never set one up, you have none.

**3.** Create the four needed folders from [above](#your-folders) if they are missing. In `sync.toml`, set `game` to your game's folder. Delete the lines `host`, `addresses`, `known_hosts`, `user` and `agent_key`. Write the full path of `tracker.py` after `tracker =`, such as `"/Users/me/tracker/tracker.py"`. On Linux add `state = "~/.local/share/game-tracker"`. If your game isn't a git repo, set `code_history = false`. If it is one, add the line `tracker-status.md` to its `.gitignore`: the sync writes that file into your game's folder.

**4.** Choose a password and start the page. Leave this window open, and open <http://127.0.0.1:8765>:

```
python3 ~/tracker/tracker.py set-password
python3 ~/tracker/tracker.py serve
```

**5.** In a second window, look at what the sync would do. This changes nothing:

```
python3 ~/tracker/sync.py --trial
```

"import ... 0 ratings" is normal: it looks for older ratings and finds none. Not in the list: with `code_history` the history of your game's git repo is copied to `~/game-tracker-data`, too.

**6.** If that is right, run it without `--trial`. Do it again whenever there are new files. On a Mac, `deploy/sync.plist` can do it every three minutes, its comment says where it goes. A file that is newer than ten seconds waits for the next run. After a restart of your computer, start the page again with `serve`.

**From your phone as well? I haven't tried that on one computer.** The page would have to listen to your home network: `listen = "0.0.0.0"`, the address of your computer in `hosts`, and your home network in `networks`. Your computer's firewall has to allow it, and the page is only there while the computer is on. `allow_this_computer` stays on, and that switches off one protection: **if a public tunnel ever runs on this computer, strangers reach your login page.** Without tunnels and router ports it stays in your home.

## A homelab

The always-on computer is called "the server" here. I use a Linux laptop for it, and a Mac for the game.

### The server

```
git clone https://github.com/AdiGolosDev/video-game-project-tracker.git ~/tracker
mkdir -p ~/.config/game-tracker
cp -n ~/tracker/settings.example.toml ~/.config/game-tracker/settings.toml
```

Open `settings.toml` and set the name of your game, the addresses you type into the browser (`hosts`) and your home network (`networks`). Then choose a password and start it:

```
python3 ~/tracker/tracker.py set-password
python3 ~/tracker/tracker.py serve
```

Open `http://YOUR-SERVER:8765` from another computer in your network. The server itself gets no answer, see [safety.md](safety.md).

To keep it running, copy the three files `deploy/tracker*` to `~/.config/systemd/user/`, then:

```
systemctl --user enable --now tracker tracker-backup.timer
loginctl enable-linger
```

`tracker-backup` copies the database every night and keeps 30 days.

### The computer with your game

It must reach the server with ssh without typing a password.

```
git clone https://github.com/AdiGolosDev/video-game-project-tracker.git ~/tracker
mkdir -p ~/.config/game-tracker
cp -n ~/tracker/sync.example.toml ~/.config/game-tracker/sync.toml
```

The comments in `sync.toml` explain every line. On Linux also set `state`, because the standard place is one of macOS: `state = "~/.local/share/game-tracker"`.

**Look before you let it do anything.** This only prints what would happen:

```
python3 ~/tracker/sync.py --trial
```

If that is right, run it without `--trial`. On a Mac, `deploy/sync.plist` starts it every three minutes. Its comment says where it goes.

## Looks

Without `[theme]` in `settings.toml` the page has plain colours. All names stand at the top of [web/style.css](../web/style.css). `name_colours` gives the name of your game several colours.

## Updates

`deploy/release.py` puts one commit on both computers at the same time, with a backup first. It is made for macOS here and systemd on the server. Otherwise: end both, `git pull`, start both. They should always run the same version.

## Tests

```
python3 -m unittest discover tests
```

They take about two minutes and need git and ffmpeg.
