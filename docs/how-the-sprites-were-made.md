# How the sprites of the demo were made

The slime and the dragon were made by an AI agent, and a person judged them. You can see every round in the demo. Two rounds failed, and they are still in there.

| Round | What happened |
|---|---|
| 1 | Quick first versions, put together from simple shapes. "Too cute and childish", said the verdict on the dragon |
| 2 | Bigger and with more detail, and still wrong. The slime looked worried |
| 3 | Drawn again in three steps |

## What went wrong in round 2

The dragon of round 2 was not drawn. The agent had written a Python script that calculated its forms, light and scales, and only put the result into Aseprite. It had been asked to draw with Aseprite, and it didn't say so before. That came out when the person asked. The text of that round in the demo says so now.

It looked detailed, but the wing couldn't have carried anything, and the teeth hung on the lip like stickers.

## Round 3: one thing at a time

From then on: no script for forms, light or texture. The agent set every point itself with Aseprite's drawing tools, looked at the result after every change, and showed each step before the next one.

**Step 1: only the outline.** Three ideas each, in one flat colour. If the outline doesn't say "dragon", no detail will save it. A was chosen for the dragon, B for the slime.

![Three outlines of a dragon: prowling, on guard, about to strike](pictures/dragon-step-1.png)

<img src="pictures/slime-step-1.png" width="480" alt="Three outlines of a slime: a low dome, a soft block, a leaning shape">

**Step 2: big parts and light.** Still no teeth and no scales. The wings became the front legs, so they carry the weight.

![The dragon with body, wing and light, without details](pictures/dragon-step-2.png)

<img src="pictures/slime-step-2.png" width="480" alt="The slime with a dark edge and light inside">

**Step 3: details.** A small eye under a heavy brow, five teeth, a few scales. On the right is round 2, for comparison.

![The finished dragon beside the one of round 2](pictures/dragon-step-3.png)

<img src="pictures/slime-step-3.png" width="480" alt="The finished slime beside the one of round 2">

## The sounds

The songs are played by [demo_game/songs.py](../demo_game/songs.py), the sound of the landing slime by [demo_game/film.py](../demo_game/film.py). The agent can't hear them. It can only measure them, so the person's ears decided.
