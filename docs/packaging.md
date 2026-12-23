# Packaging

The app ships as a PyInstaller folder inside an Inno Setup installer. The Path of Building engine is
not in it: the player downloads it in the app.

## Build

```
packaging\build.ps1                                                  # folder + checks + installer
packaging\build.ps1 -Engine "$env:LOCALAPPDATA\poe-coach\engine"     # also checks an item on PoB
```

- Output goes to `%TEMP%\poe-coach-build` (`-Out` changes it): `dist\poe-coach` and `installer\`.
- The installer needs [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 or later. Without it only the folder is made.
- The version comes from `poecoach.__version__`.
- `packaging\smoke.py` does the checks. It runs the build as a made-up player in a temp folder, so your own data is
  not touched, and closes the app the way Setup does. A window opens for a few seconds. The folder's name has a space and
  letters that aren't English, as a Windows user name can. It needs the internet: the app fetches the price lists.
- GitHub: `.github/workflows/release.yml` runs by hand or on a `v*` tag. It uploads the installer, a zip of the
  folder and `SHA256SUMS.txt` to the workflow run. It does not publish a release.
- `packaging\check_installer.ps1` runs there too: it installs, uses, updates and removes the app on GitHub's PC. It stops on
  a PC that has poe-coach.

## In the folder

| Path | What |
|---|---|
| `poe-coach.exe` | The app. `--tray` starts it hidden in the tray. |
| `poecoach.exe` | The command line, including `poecoach mcp`. The app also runs it, hidden, as the PoB worker. |
| `_internal\` | Python, Qt and the app's data files |
| `LICENSE.txt`, `NOTICE.txt`, `licences\` | Our licence and those of everything in the build |

Qt and PySide6 are LGPL: they stay separate, unmodified DLLs, so keep the one-folder build.

## Installer

- Installs for the current user in `%LOCALAPPDATA%\Programs\poe-coach`; no admin rights.
- Desktop icon and "Start with Windows" are both unticked. The second writes the same registry value as the app's own setting.
- Asks to close a running copy before an update (up to 30 seconds if an AI app has `poecoach mcp` open). Uninstalling
  ends it without asking.
- Uninstalling keeps `%LOCALAPPDATA%\poe-coach` (characters, settings, engine) and says so.

## Not signed

Nothing is code signed. A downloaded installer will most likely show SmartScreen's "Windows protected your PC", where the
player has to click **More info**, then **Run anyway**. Antivirus may also flag it: PyInstaller programs get false alarms.
Signing is the fix. Until then, publish the SHA-256 sums next to the download.

## Clean PC checklist

`check_installer.ps1` covers most of it on every release build. By hand: SmartScreen and Defender, the wizard's pages, the
engine's download, sign out and in, and an item copied in the game.

A new Windows has few root certificates and fetches the others when Windows itself checks one. So the app lets Windows check
them (`truststore`, in `ui/app.py`); Python's own check would fail there.

On a Windows 10 or 11 PC or VM without Python, Path of Building or an older poe-coach:

- [ ] Download the installer in a browser. Note what SmartScreen and Defender say.
- [ ] Install without admin rights. The licence page shows, and both boxes are unticked.
- [ ] The app starts from the Start menu, with the star icon in the title bar, taskbar and tray.
- [ ] Settings, Engine: download the engine (5 MiB). It ends as ready, and no file is quarantined.
- [ ] Add a character and a PoB code, copy an item in the game: the card shows PoB numbers, and no console window flashes.
- [ ] Tick "Start with Windows", sign out and in: only the tray icon appears. Turn it off in Task Manager and check again.
- [ ] Run the installer again while the app is open: it offers to close it, and characters and settings are still there.
- [ ] Uninstall while the app is open: the program folder, shortcuts and startup entry are gone, `%LOCALAPPDATA%\poe-coach` is not.
- [x] A Windows user name with a space and non-English letters: the packaged app and the engine work there (2026-12-23).
