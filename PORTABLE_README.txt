TONE MUTANT — WINDOWS X64 PORTABLE

Extract the entire ZIP into a writable folder and open ToneMutant.exe.
Keep the _internal folder next to the executable. Python is not required to run it.

The interface defaults to English. Choose English, Español or فارسی in Settings;
restart the application to apply the saved setting.

FIRST USE
1. Connect and turn on the keyboard over USB MIDI.
2. Open Settings from the toolbar, File menu or with Ctrl+, and choose the synthesizer model and MIDI ports.
3. Confirm and press F5 to synchronize. Settings are saved in config.cfg.
4. Use Ctrl+S and Ctrl+O to save and open JSON tone files.

KEYBOARD ACCESS
Tab / Shift+Tab: move between controls. Arrow keys: change values or selections.
Enter: confirm a number or open the selected row in CT-X Studio tables.
F6 / Shift+F6: move between major areas (including inside CT-X Studio).
F8: focus the latest status message. Escape returns to the previous control.
Alt: access menus. Ctrl+R: open CT-X Studio.
See fuentes/ACCESSIBILITY.md for the full shortcut list.

CT-X STUDIO (MUSICDAT, AC7, STY, RBK & USB LIVE)
Open from the CT-X Studio menu or press Ctrl+R. Includes 5 tabs:
- MUSICDAT Library (Ctrl+R): read-only folder scan, warnings, and batch conversion.
- AC7 Editor & Converter (Ctrl+Shift+A): inspect/edit parts, cross-model tone remapping,
  unlock fixed tracks, and 4->2 variation adaptation/splitting.
- Yamaha STY to AC7 (Ctrl+Shift+Y): convert single Yamaha styles (.sty/.prs/.bcs/.pcs),
  entire folders in batch mode (with duplicate skipping, smart 8-character Casio names,
  Intro B/Ending B promotion, CASM ch 1-8 recovery and root normalization, report JSON/TXT,
  and cancellation), ac7maker JSON projects, or MIDI files into validated .AC7 rhythms.
- RBK Registration Mixer (Ctrl+Shift+B): edit Upper 1, Upper 2, and Lower tones/levels
  with CRC-32 recalculation.
- CT-X800 USB Live (Ctrl+Shift+U): background (non-blocking) USB-MIDI HBR reads,
  full 10-slot backup with SHA-256 manifest, verified HBS upload (with automatic
  timestamped backup in your writable user app-data folder), cancellation, and
  live 16-part mixer snapshots showing raw pan bytes (p236/p237).

EXPERIMENTAL FEATURES
Enable Expert Mode in Settings and restart to show the Experimental tab, which contains
readings, snapshots, and controls under investigation.
The read-only JSON inspection tab also requires Expert Mode; JSON file open and save do not.
Initial readings are historical captures, not necessarily the current instrument state.
Experimental editing is disabled until explicitly enabled; unidentified addresses are read-only.
CT-X800 TON export remains experimental.

INCLUDED FILES
config.cfg: local model and MIDI port settings.
fuentes: source code, tests, and documentation.
licencias and LICENSE.md: component licenses and notices.

Automated checks and the packaged startup self-test use simulated MIDI devices. They do
not validate physical MIDI communication or screen-reader use. See fuentes/README.md
for current build instructions and fuentes/ACCESSIBILITY.md for verification limits.
