# Changelog

## 0.2.1

- Eyelashes and hair are cut out by their alpha again: the hair material lacked two bits of `gDynamicFlags`
  that the game's Cutout materials have, so the game drew the eyelashes as black patches over the eyes and the
  hair cards as solid strips. Rebuild with `mod` and `install`; only the hair material changes. Seen in the game
  with one look.
- A `config.toml` that is not valid TOML (usually a Windows path with single backslashes) stops with a short
  message instead of a traceback.
- README: the set-up commands for the Windows command prompt with backslashes, and which Python the later
  commands mean.

## 0.2.0

- New setting `[tune] jets = [side, back, height]`: where the jetpack flames start, for a look whose backpack has
  its nozzles elsewhere than the game's backpacks. See `config.example.toml` and "Jetpack flames" in
  `docs/how-it-works.md`. Seen in the game with one look.
- An 8192 px texture whose largest level lies in a `.uptnl` the mod does not ship is read from its next level
  (it was unreadable, and the make-up bake stopped with a traceback on such a skin).

## 0.1.0

First public version.

- `jodinms.py` with the steps `nms`, `look`, `fit`, `mod`, `preview`, `install`, `uninstall`, `status`, `doctor`.
- The bundled reader library `tkaread` reads the look from your installation of The Killing Antidote.
- Played with one look on the No Man's Sky builds `6AECADFD-0781A000` and `6B06F3B5-0781F000` (Steam, Linux
  through Proton). Not yet run on Windows itself; see "Status" in `README.md`.
