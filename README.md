# QBitsMicro

<p align="center">
  <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/docs/banner.png" alt="QBitsMicro" width="640">
</p>

ManyQt ports of the 34 [React Bits](https://www.reactbits.dev/c/micro/) **"Micro"** components - small, animated, interactive UI pieces - as custom-painted Qt widgets with the same options, defaults, timings and behaviour as the originals.

> **License notice.** The original components are by David Haz / React Bits and licensed under the **MIT + Commons Clause** license, which forbids redistributing them "as a ported version" without permission. This project is such a port: **get written permission from the React Bits author before publishing it** (GitHub / PyPI). Using it inside your own application is allowed. See [LICENSE.md](LICENSE.md).

![All 34 components](https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/docs/gallery.png)

## Features:

- **A logo per widget**: every package ships a `logo.png` (used as the window icon of its demo and in the gallery), and `QBitsMicro/logo.png` is the project logo.
- **34 widgets**, one self-contained package each - copy a single folder into another project if you like; shared helpers are duplicated on purpose so packages never import each other.
- **Pure PyQt/PySide** + the standard library (QtSvg for the bundled icons; QtMultimedia is optional, for VoicePill's microphone mode). No numpy, no web engine.
- Motion-style **springs** (duration / bounce solved like Motion's `findSpring`, or stiffness / damping / mass), cubic-bezier tweens and keyframes, driven by one parented 16 ms `QTimer` per widget that stops when idle.
- Every component has a **runnable demo** with a live control panel for every option, and a **gallery** shows them all.
- `PREFER_REDUCED_MOTION=1` in the environment plays the reduced-motion variants.

## Installation:

From PyPI:

```bash
pip install qbitsmicro
```

From a clone of the repository:

```bash
git clone https://github.com/Usama01TN/qbitsmicro.git
cd qbitsmicro
pip install .            # or: pip install -e ".[test]" for development
```

Requirements: Python and ManyQt + PyQt/PySide (installed automatically).

## Quick start:

```python
from ManyQt.QtWidgets import QApplication, QWidget, QVBoxLayout
from QBitsMicro import BellToggleWidget, CometDialWidget, warmTooltip

app = QApplication([])
window = QWidget()
layout = QVBoxLayout(window)

bell = BellToggleWidget(offLabel=u'Notify me', onLabel=u"You'll be notified", onChange=print)
dial = CometDialWidget(defaultValue=40, unit=u'%')
dial.valueChanged.connect(lambda v: print(u'dial', v))
warmTooltip(bell, u'Get an alert when it ships', shortcut=u'N')

layout.addWidget(bell)
layout.addWidget(dial)
window.show()
app.exec_()
```

Every option is also live: `dial.setSweep(300)`, `bell.setPillSize("lg")`, `dial.getValue()` ...

### Run the demos:

```bash
qbitsmicro                       # the gallery (installed command)
python -m QBitsMicro             # same
python -m QBitsMicro.shredder.main   # one demo with its control panel
```

## Components:

### Buttons & toggles:

| Logo                                                                 | Widget                | Package                    | What it does                                                                                      |
|----------------------------------------------------------------------|-----------------------|----------------------------|---------------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/belltoggle/logo.png" width="40" alt=""> | `BellToggleWidget`    | `QBitsMicro.belltoggle`    | Notification pill: the bell rings, the label crossfades and the pill grows to fit it.             |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/fusebutton/logo.png" width="40" alt=""> | `FuseButtonWidget`    | `QBitsMicro.fusebutton`    | Destructive action with an undo window drawn as a burning fuse around the button.                 |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/holdbutton/logo.png" width="40" alt=""> | `HoldButtonWidget`    | `QBitsMicro.holdbutton`    | Press-and-hold confirm button: a wavy liquid fill rises while you hold.                           |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/jellyradio/logo.png" width="40" alt=""> | `JellyRadioWidget`    | `QBitsMicro.jellyradio`    | Radio chips: the picked chip swells and shoves its neighbours aside with jelly springs.           |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/pulseheart/logo.png" width="40" alt=""> | `PulseHeartWidget`    | `QBitsMicro.pulseheart`    | Like button: the heart shrinks to a dot, swaps color and springs back; the count rolls.           |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/rubbersegment/logo.png" width="40" alt=""> | `RubberSegmentWidget` | `QBitsMicro.rubbersegment` | Segmented control whose thumb stretches like rubber between options; drag and flick it.           |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/slidecommit/logo.png" width="40" alt=""> | `SlideCommitWidget`   | `QBitsMicro.slidecommit`   | Slide-to-confirm: the grip stretches into a pill, spins while pending, settles on done or shakes. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/slingbutton/logo.png" width="40" alt=""> | `SlingButtonWidget`   | `QBitsMicro.slingbutton`   | Send button you pull back like a slingshot; release past the arm distance to fire a dot burst.    |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/springcheck/logo.png" width="40" alt=""> | `SpringCheckWidget`   | `QBitsMicro.springcheck`   | To-do checkbox: the box fills on a spring, the tick draws itself and the label is struck through. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/squishswitch/logo.png" width="40" alt=""> | `SquishSwitchWidget`  | `QBitsMicro.squishswitch`  | A switch whose thumb stretches with its speed, like a drop of jelly; drag or click it.            |

### Inputs & sliders:

| Logo                                                                 | Widget              | Package                  | What it does                                                                                 |
|----------------------------------------------------------------------|---------------------|--------------------------|----------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/codeslots/logo.png" width="40" alt=""> | `CodeSlotsWidget`   | `QBitsMicro.codeslots`   | One-time-code input: springy digit slots, gliding caret, success wash and error drain.       |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/cometdial/logo.png" width="40" alt=""> | `CometDialWidget`   | `QBitsMicro.cometdial`   | Circular dial: drag or flick the ring, a velocity comet trails the head, springs settle it.  |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/glideselect/logo.png" width="40" alt=""> | `GlideSelectWidget` | `QBitsMicro.glideselect` | Compact select whose highlight pill glides between options; press-and-scrub to pick.         |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/peekrating/logo.png" width="40" alt=""> | `PeekRatingWidget`  | `QBitsMicro.peekrating`  | Star rating whose glyphs rise to preview, with a label tip that glides above.                |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/promptbar/logo.png" width="40" alt=""> | `PromptBarWidget`   | `QBitsMicro.promptbar`   | AI chat composer: @ sources, / commands, model and effort pickers, morphing send button.     |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/scrubfield/logo.png" width="40" alt=""> | `ScrubFieldWidget`  | `QBitsMicro.scrubfield`  | Numeric field you scrub by dragging its label, with rubber-banded limits and a delta ghost.  |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/sloshgauge/logo.png" width="40" alt=""> | `SloshGaugeWidget`  | `QBitsMicro.sloshgauge`  | A vertical level gauge whose liquid sloshes, tilts and splashes off the walls as it moves.   |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/voicepill/logo.png" width="40" alt=""> | `VoicePillWidget`   | `QBitsMicro.voicepill`   | Dictation mic button that opens into a pill with a live waveform, timer and slide-to-cancel. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/wakeslider/logo.png" width="40" alt=""> | `WakeSliderWidget`  | `QBitsMicro.wakeslider`  | Bar-graph slider: moving it raises a travelling wave of bars, like the wake of a boat.       |

### Navigation & menus:

| Logo                                                                 | Widget                                | Package                   | What it does                                                                               |
|----------------------------------------------------------------------|---------------------------------------|---------------------------|--------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/branchedmenu/logo.png" width="40" alt=""> | `BranchedMenuWidget`                  | `QBitsMicro.branchedmenu` | Collapsible docs sidebar whose tree branches draw a line to the active item.               |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/folderfloat/logo.png" width="40" alt=""> | `FolderFloatWidget`                   | `QBitsMicro.folderfloat`  | A folder that opens on hover and floats its notes out as draggable, physics-driven pills.  |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/warmtooltip/logo.png" width="40" alt=""> | `WarmTooltipWidget` (+ `warmTooltip`) | `QBitsMicro.warmtooltip`  | Tooltip group: after the first delay, moving to another trigger glides one tooltip across. |

### Status & feedback:

| Logo                                                                 | Widget                | Package                    | What it does                                                                                    |
|----------------------------------------------------------------------|-----------------------|----------------------------|-------------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/callchip/logo.png" width="40" alt=""> | `CallChipWidget`      | `QBitsMicro.callchip`      | Agent tool-call chip: progress fill, live timer, rolling status glyph, error shake + retry.     |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/latticeloader/logo.png" width="40" alt=""> | `LatticeLoaderWidget` | `QBitsMicro.latticeloader` | Tiny dot-matrix "thinking" loader with ten patterns, a timer and done / error marks.            |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/refineframe/logo.png" width="40" alt=""> | `RefineFrameWidget`   | `QBitsMicro.refineframe`   | Image-generation frame: the picture sharpens from coarse mosaic to full detail, stage by stage. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/statusmark/logo.png" width="40" alt=""> | `StatusMarkWidget`    | `QBitsMicro.statusmark`    | Task status glyph: a dashed ring morphs into a spinner, a progress arc, a tick or a cross.      |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/thoughtline/logo.png" width="40" alt=""> | `ThoughtLineWidget`   | `QBitsMicro.thoughtline`   | AI "Thinking..." line with a breathing glyph, shimmering label, timer and a foldable trace.     |

### Lists & notifications:

| Logo                                                                 | Widget             | Package                 | What it does                                                                                     |
|----------------------------------------------------------------------|--------------------|-------------------------|--------------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/swiperow/logo.png" width="40" alt=""> | `SwipeRowWidget`   | `QBitsMicro.swiperow`   | iOS-style swipe-to-reveal list row; a full swipe stretches the primary action and folds the row. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/swipetoast/logo.png" width="40" alt=""> | `SwipeToastWidget` | `QBitsMicro.swipetoast` | Toast that rises in, burns a fuse while it waits, and can be swiped down to dismiss.             |

### Cards & surfaces:

| Logo                                                                 | Widget             | Package                 | What it does                                                                              |
|----------------------------------------------------------------------|--------------------|-------------------------|-------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/flipcard/logo.png" width="40" alt=""> | `FlipCardWidget`   | `QBitsMicro.flipcard`   | 3D card that flips on click or drag-flick, with pointer tilt, glare and a contact shadow. |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/tearticket/logo.png" width="40" alt=""> | `TearTicketWidget` | `QBitsMicro.tearticket` | Perforated ticket: tear the stub off along the holes, paper fibres stretch and snap.      |

### Playful:

| Logo                                                                 | Widget               | Package                   | What it does                                                                                        |
|----------------------------------------------------------------------|----------------------|---------------------------|-----------------------------------------------------------------------------------------------------|
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/dodgefield/logo.png" width="40" alt=""> | `DodgeFieldWidget`   | `QBitsMicro.dodgefield`   | A button that flees the cursor, taunts you, and gives up after a few dodges.                        |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/papercrumple/logo.png" width="40" alt=""> | `PaperCrumpleWidget` | `QBitsMicro.papercrumple` | Hold an image to crumple it into a paper ball, drag it around, release to smooth it out.            |
| <img src="https://raw.githubusercontent.com/Usama01TN/qbitsmicro/main/QBitsMicro/shredder/logo.png" width="40" alt=""> | `ShredderWidget`     | `QBitsMicro.shredder`     | A sortable list with a paper shredder: drag a row into the slit and it falls out as curling strips. |

## Notes on the translation:

- **PaperCrumple** (three.js in the original): the original crumple simulation runs in Python in a background thread (about 5 s at the default detail, cached per configuration; the flat picture shows meanwhile) and the mesh is drawn by a small software renderer.
- **FolderFloat** (matter.js): a small built-in solver handles the zero-gravity pills.
- **FlipCard, TearTicket, FolderFloat**: CSS 3D perspective is reproduced by projecting the corners and mapping a rendered image with `QTransform.quadToQuad`.
- **GlideSelect, PromptBar, WarmTooltip**: popups are frameless, non-activating top-level windows, so they can overflow their parent (like React portals) without stealing keyboard focus.
- Async callbacks become signal + slot pairs, e.g. SlideCommit `confirmRequested` -> `resolveCommit()` / `rejectCommit()`, PromptBar `attachRequested` -> `addAttachment()`.
- React children / render props become callables such as `renderItem(painter, rect, item, index)`, or `QImage` / `QPixmap` / `QWidget` options.
- CSS `blur()` is approximated by rescaling; touch-only gestures are supported where Qt delivers touch-synthesised mouse events (WarmTooltip long-press).

## Development:

```bash
pip install -e ".[test]"
QT_QPA_PLATFORM=offscreen pytest
```

The tests open every demo headless, animate, resize and close it, and fail on any Python exception raised inside Qt callbacks.

## Support:

If QBitsMicro is useful to you, feel free to support its development:

<p>
  <a href="https://ba9chich.com/fr/IninouUsama"><img src="https://img.shields.io/badge/ba9chich-Support%20me-E4002B?style=for-the-badge" alt="Support me on ba9chich"></a>
  <a href="https://ko-fi.com/usamatn"><img src="https://img.shields.io/badge/Ko--fi-Buy%20me%20a%20coffee-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Buy me a coffee on Ko-fi"></a>
</p>

- **ba9chich:** https://ba9chich.com/fr/IninouUsama
- **Ko-fi:** https://ko-fi.com/usamatn
  Thank you :)

## License:

See [LICENSE.md](LICENSE.md) (React Bits, MIT + Commons Clause) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) (Hugeicons, Motion).
