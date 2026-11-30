# Reefy - Something weird swims by daily

A deep-sea ecosystem in near-darkness that lives behind your desktop. It drifts on its own, changes its water with how you are working, and gains a new species every day, invented by Claude Fable 5.2.

Built for the Claude Community hackathon — **Delight** track.

**The one-liner:** a wallpaper that is a slow world with a metabolism, not a screensaver.

---

## 1. What Fable 5.2 does here

Fable 5.2 is the ocean's naturalist. `generate_creature.py` asks the model (`claude-fable-5-2`) to invent one new species and return it as a small JSON spec: a body plan, shape parameters, two colours, a common name, an invented Latin binomial, and a one-line field note.

- The model never writes drawing code. The page only knows how to draw a spec, from six body plans: bell, comb, siphon, ray, wheel, leviathan.
- Every field of the spec is validated in plain code before it is appended to `creatures.json`. A bad spec is rejected, not drawn.
- Eight species ship built in: Moon Lantern, Veilmother, Halo Comb, Glass Rosary, Night Kite, The Patient One, Ember Choir, Thornwheel. These eight were also written by Fable 5.2 during the build session.
- One new species is added automatically each day: on the first load of the day the page asks the helper, which runs the generator. The ocean you glance at this week is not the one you had last week.
- The same script crosses two species into a hybrid (from the logbook) and writes the day's jokes and tips.

```bash
export ANTHROPIC_API_KEY=...
python3 generate_creature.py            # one new species
python3 generate_creature.py --count 3  # three
python3 generate_creature.py --drift    # today's jokes and tips
```

---

## 2. The idea

A wallpaper is not a demo. You almost never look at it directly. That fact drives the design:

| Rule | Why |
|---|---|
| **The center stays quiet** | Life lives at the edges. Low contrast, nothing fighting your icons or menu bar. |
| **Slow by an order of magnitude** | Motion is measured in minutes. Stare for 30 seconds and nothing happened. Stare for two minutes and it moved. |
| **It notices you silently** | Typing and cursor movement change the water. Felt, never displayed as a number. |
| **Rare events** | Every few hours something improbable passes through. That's the thing people screenshot. |
| **Real signals** | The light is your actual local sun position, not a fake day/night cycle. |

---

## 3. What it looks like

- **Water** drawn by a WebGL fragment shader: light rays angled from the real sun position, drifting murk, dithering so the dark gradients do not band.
- **Particles** on a 2D canvas above it, with depth of field.
- **Three parallax rock ridges** carrying glowing plants: sea pens, whips, fans, lantern pods.
- **A school of lanternfish**, jellyfish, and rare creatures drawn from the species list.
- **A bloom pass** so lights bleed into the water around them.

It is deliberately dark. Your screen never becomes a lamp.

---

## 4. How it reads your mood

There is no mood API. What a machine can see is activity, so Reefy keeps three smoothed values and lets the water drift toward them rather than snap:

| Value | Read from | What the water does |
|---|---|---|
| **Arousal** | Typing rate, cursor speed | Brighter, more cyan, faster |
| **Tension** | Cursor direction reversals, delete bursts | Turns magenta and turbulent |
| **Focus** | A sustained typing run | Turns indigo; everything drifts in one slow current and pulses in unison |
| **Idle** | No input | Dims and settles |

`helper.swift` is what makes this work while you are in other apps. It reads system-wide input **counts** only (key-press count, mouse-move count, cursor position, idle seconds) and serves them at `/state` on `127.0.0.1`. It never reads which keys were pressed. One consequence: delete bursts can only be detected when the page itself has focus.

**When you stay frustrated.** If tension stays high for about twelve seconds, a slow breathing ring fades in at the centre (four seconds in, six out) with one short tip at the top, and the turbulence eases for forty seconds. It then stays quiet for fifteen minutes. The tips are a fixed hand-written list, not generated.

---

## 5. Play, when you do look at it

- The cursor is a lamp. It lights the dust; fish scatter from it and tube worms pull in.
- Golden sparks fall. Touch one with the cursor for **+1 light**.
- Click rock to plant a new glowing plant for **3 light**. The reef persists.
- Click a creature to record it in the logbook: **+5 light** for a rare one, **+2** for the common one. Unrecorded species show as `? ? ?` until clicked.
- Click open water to drop food. The fish chase it, and fed fish sometimes release a spark.
- Click the status line at the top to open the logbook.
- **Recording is a skill.** Rare creatures bolt if the cursor rushes them. Approach slowly and click close to the centre for up to three stars; better stars pay more light, and you can re-record to improve.
- **Your work feeds the reef.** Sustained focus banks sparks while you are in other apps. Move the cursor over the wallpaper and they rain down, with a line saying what passed while you were away.
- **The reef decides who visits.** Each plant colour draws the species closest to it in colour, so what you plant changes what turns up.
- **A daily assignment**, picked in code from the date (for example "record a ray at night"), pays +8 light.
- **Hybrids.** In the logbook, pair two recorded species and Fable 5.2 writes their offspring as a new spec (5 light). This needs the helper started with `ANTHROPIC_API_KEY` set.
- **Drift notes.** Every several minutes a line fades in at the bottom left: a sea joke or a small work tip. Fable 5.2 writes a fresh set of twelve each day (the page asks the helper for it on the first load of the day; `python3 generate_creature.py --drift` does the same by hand). Each set is checked in code for length, kind and duplicates and saved to `drift.json`; a built-in list of twenty is the fallback.
- **Did you know.** About a third of the lines that fade in are real ocean facts, from a fixed hand-checked list of fifteen. These are never generated, so they stay true.
- **The fish show.** If you sit still for about 75 seconds (14 in demo mode), the school swims into a heart, a face or a spiral and a line teases you for staring.
- **A species a day.** On the first load of each day the page asks the helper for one new species from Fable 5.2 and adds it to `creatures.json`.
- **Sound** starts on your first click: chimes for sparks and records, a low tone when the leviathan passes. `?mute` turns it off.

Progress is saved in the browser's `localStorage`.

---

## 6. Install

**You need:** macOS, the Xcode command-line tools (`xcode-select --install`, for `swiftc`), Python 3 (standard library only), and an Anthropic API key if you want new species, hybrids and daily jokes. Without a key everything else still works with the eight built-in species.

```bash
git clone <this repo> reefy && cd reefy
export ANTHROPIC_API_KEY=...     # optional
./reefy.sh start
```

That builds two small binaries into `.build/`, starts the input helper on `127.0.0.1:8765`, and puts Reefy behind your desktop icons on the primary display. Nothing is installed outside the folder.

| Command | What it does |
|---|---|
| `./reefy.sh start` | Build if needed, start the helper, show the wallpaper |
| `./reefy.sh stop` | Remove the wallpaper and stop the helper |
| `./reefy.sh status` | Say what is running |
| `./reefy.sh login-on` / `login-off` | Start Reefy at login (adds or removes one LaunchAgent file) |

To start at login with new species enabled, keep `export ANTHROPIC_API_KEY=...` in `~/.zprofile`; the login agent reads it from there. Never put the key in this folder.

### Playing with it

The wallpaper sits behind your icons, so clicks go to Finder. The cursor still works as a lamp there (fish scatter, sparks get caught as you pass). To click (plant, feed, record, cross a pair), open `http://127.0.0.1:8765/` in a browser; progress is per browser.

### Quick look, nothing to install

Open `http://127.0.0.1:8765/?demo` with the helper running, or just open `index.html?demo` as a file. Demo mode shows a fake desktop and a control panel (mood presets, a time-of-day slider, summon, fish show), and compresses timings: a rare creature about once a minute instead of every few hours.

### URL parameters

| Param | Default | Meaning |
|---|---|---|
| `?demo` | off | Fake desktop, control panel, compressed timings |
| `?lat=` `?lon=` | lat 30; lon from your timezone | Location for the real sun position |
| `?density=` | `1` | Particle density multiplier |
| `?speed=` | `1` | Motion speed multiplier |
| `?port=` | `8765` | Helper port, when the page is opened as a file |

---

## 7. Privacy

- The page makes no requests except to the local helper on `127.0.0.1`.
- Once a day, and when you cross a pair, the page asks the helper to run the generator.
- The helper reads counts, not keys, and stores nothing.
- The only outside network call in the project is `generate_creature.py` calling the Anthropic API. It sends no user activity: only existing species names (so the model does not repeat one) and, for a hybrid, the two parent specs.
- Mood values live in memory. The only thing saved is game progress, in `localStorage`.

---

## 8. Known limits

- In a full-screen app the wallpaper is covered. The helper still tracks mood; you see the result when you come back.
- Clicking needs a normal browser window; the wallpaper itself is click-through.
- The wallpaper shows on the primary display only.
- Latitude is a default (30) unless you set `?lat=`.
- Performance has not been profiled.
- The helper handles one request at a time, so the water stops reacting for the few seconds a hybrid takes to generate.

---

## 9. Project layout

```
.
├── index.html             # the whole wallpaper, one file, no build step
├── helper.swift           # local input counts + static files + runs the generator, 127.0.0.1 only
├── wallpaper.swift        # shows the page behind the desktop icons
├── reefy.sh               # start / stop / status / start at login
├── generate_creature.py   # asks Fable 5.2 for species, hybrids, jokes and tips; validates everything
├── creatures.json         # species Fable has written so far
├── drift.json             # today's jokes and tips
└── index.original.html    # the first prototype, kept for comparison
```

---

## 10. Where it could go next

- **All displays**, not only the primary one.
- **A frame-rate cap** when on battery.
- **Rare-sighting notification**, opt-in.
- **Apple Watch heart-rate variability** as a real stress signal, instead of inferring from input.

---

## 11. The pitch, in one breath

> Reefy is a deep-sea ecosystem that lives behind your desktop. It drifts on your real local sun, notices your typing and your cursor without ever showing a number, and slowly changes the color and energy of the water with your mood. Every day Fable 5.2 adds a species nobody has seen. It's built to be ignored — and that's the point. You glance at it twice a day and it's a different ocean.
