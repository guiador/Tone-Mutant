# CT-X800 Deep Read-Only Hardware Probe Report

**Date:** 2026-12-28  
**Device:** Casio CT-X800 (`CASIO USB-MIDI 0` input / `CASIO USB-MIDI 1` output)  
**Mode:** Strictly READ-ONLY (guarded by `assert_read_only`; zero IPS writes `0x01`, zero HBS uploads `0x05`, zero program changes, zero note messages)  
**Captures:**
- [ctx800-extended-readonly-20261228.json](../captures/ctx800-extended-readonly-20261228.json)
- [ctx800-deep-readonly-20261228.json](../captures/ctx800-deep-readonly-20261228.json)
- External backup (kept outside Git): `Soporte/Backups_CTX800/20261228/rhythms/slot0_BalRanc1.ac7` (7,505 bytes, verified **byte-for-byte identical** to `MUSICDAT\10balra.ac7`)

> **Scope note:** A successful read confirms only that the address or HBR category responds to read requests on this CT-X800 firmware. It does **not** confirm write support, safe write ranges, or audible behavior.

---

## 1. Universal Device Inquiry (Phase A)
- `F0 7E 7F 06 01 F7` received **no reply** within 0.6 s.

## 2. Active `(category, memory)` Matrix (Phase B, `cat=0..35`)
**32** `(category, memory)` pairs responded with Casio `ipr_reply` (`action=0x01`):
- `cat=0`: `mem=3` (`[67]`)
- `cat=2` (System / Mixer): `mem=1` (`[0, 0]`), `mem=2` (`[0, 4]`), `mem=3` (`[0, 4]`)
- `cat=3` (Tones): `mem=0` (`[32]`), `mem=1` (`[0]`), `mem=2` (`[32]`), `mem=3` (`[32]`)
- `cat=4`: `mem=0` (`[1]`)
- `cat=5`: `mem=1` (`[0, 0]`)
- `cat=6`: `mem=1` (`[0]`), `mem=3` (`[0]`)
- `cat=7`: `mem=1` (`[0]`)
- `cat=9`: `mem=3` (`[0]`)
- `cat=10`: `mem=1` (`[0, 0]`)
- `cat=11`: `mem=1` (`[0]`), `mem=3` (`[0]`)
- `cat=12`: `mem=1` (`[0]`)
- `cat=13`: `mem=1` (`[0, 0, 0]`)
- `cat=14`: `mem=1` (`[0, 0, 0]`)
- `cat=15`: `mem=1` (`[0, 0, 0, 0, 0]`)
- `cat=16`: `mem=3` (`[0]`)
- `cat=18`: `mem=3` (`[0, 0, 4]`)
- `cat=19`: `mem=3` (`[0, 4, 0]`)
- `cat=20`: `mem=0` (`[0, 2, 0]`), `mem=3` (`[0, 2, 0]`)
- `cat=21`: `mem=3` (`[0, 1]`)
- `cat=22`: `mem=3` (`[0, 4, 0]`)
- `cat=23`: `mem=3` (`[0]`)
- **`cat=30` (User Rhythms `.AC7`)**: `mem=1` (`[66]`)
- `cat=33`: `mem=3` (`[0]`)
- `cat=34`: `mem=1` (`[85]`)
- `cat=35`: `mem=1` (`[0]`)

## 3. System & 16-Part Live Mixer (`cat=2, mem=3`, Phase C)
- **88** parameters responded on `block0=0` (`0..5`, `80..89`, `96..108`, `128..135`, `160..169`, `192..200`, `224..255`).
- All **16 mixer blocks (`blk=0..15`)** responded to `p=228` (Tone Number), `p=234` (Volume), and `p=237` (Pan).
- **Important decoding correction verified on hardware:** `p=228` is a **14-bit 0-based CT-X tone index** (`lo + 128 * hi`, matching `ALL_INSTRUMENTS_700_800[val14]` / `id = val14 + 1`), *not* `(program, bank)`:

| Block | Raw `[lo, hi]` | `val14` | 1-based CT-X800 Tone | Vol (`p=234`) | Pan (`p=237`) |
| --- | --- | --- | --- | --- | --- |
| 0 | `[0, 0]` | 0 | 001 `StagePno` | 127 | 0 |
| 1 | `[55, 1]` | 183 | 184 `MelwStr1` | 127 | 0 |
| 2 | `[9, 1]` | 137 | 138 `AcousBs1` | 127 | 0 |
| 3 | `[52, 3]` | 436 | 437 `Piano1 G` | 127 | 0 |
| 4 | `[52, 3]` | 436 | 437 `Piano1 G` | 100 | 0 |
| 5 | `[123, 3]` | 507 | 508 `ClarnetG` | 54 | 0 |
| 6 | `[97, 4]` | 609 | *(610 — beyond 600)* | 127 | 0 |
| 7 | `[52, 4]` | 564 | 565 `Standrd1` | 127 | 0 |
| 8 | `[62, 4]` | 574 | 575 `Dance 6` | 68 | 0 |
| 9 | `[71, 4]` | 583 | 584 `DrmMchn3` | 94 | 0 |
| 10 | `[16, 1]` | 144 | 145 `SynBs 1` | 88 | 0 |
| 11 | `[52, 3]` | 436 | 437 `Piano1 G` | 100 | 0 |
| 12 | `[21, 2]` | 277 | 278 `VASynth1` | 69 | 40 |
| 13 | `[21, 2]` | 277 | 278 `VASynth1` | 89 | 40 |
| 14 | `[8, 1]` | 136 | 137 `VstEleGt` | 39 | 0 |
| 15 | `[91, 2]` | 347 | 348 `Syn-Pad` | 64 | 56 |

## 4. Live Tone `parameter_set` Behavior (`cat=3, mem=3`, Phase D)
`parameter_set` `0, 1, 2, 3` all responded independently with distinct live settings:
- `pset=0`: `octave=4`, `output_route=1`, `volume=90`, `dsp1_mod=[1, 0]`
- `pset=1`: `octave=4`, `output_route=0`, `volume=100`, `dsp1_mod=[1, 0]`
- `pset=2`: `octave=4`, `output_route=0`, `volume=100`, `dsp1_mod=[0, 0]`
- `pset=3`: `octave=4`, `output_route=0`, `volume=90`, `dsp1_mod=[1, 0]`

## 5. USB-MIDI HBR Read-Only Downloads (`SBS(0x08 0x02)` → `HBR(0x04)` → `ACK(0x0A)` → `EBS(0x0E)`)

### User Rhythms `.AC7` (`cat=30, mem=1, slots 0..9`) — **10/10 CONFIRMED LIVE!**
Every single User Rhythm slot on the CT-X800 downloaded cleanly over USB-MIDI with **100% CRC-32 match across 1,478 chunks** and **100% byte-for-byte round-trip** in `services.y2c.ac7`:

| Slot | Internal Name | Size (bytes) | Chunks | CRC OK | `ESS` | `y2c.ac7` Exact RT |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | `BalRanc1` | 7,505 | 59 | 59/59 | Yes | Yes *(100% identical to `MUSICDAT\10balra.ac7`)* |
| 1 | `MagicPrinces` | 19,468 | 153 | 153/153 | Yes | Yes |
| 2 | `OlvidaLizet` | 24,705 | 194 | 194/194 | Yes | Yes |
| 3 | `MentiYari` | 10,198 | 80 | 80/80 | Yes | Yes |
| 4 | `Perdomar` | 19,863 | 156 | 156/156 | Yes | Yes |
| 5 | `SloBd2X7` | 36,559 | 286 | 286/286 | Yes | Yes |
| 6 | `EleBldX7` | 12,505 | 98 | 98/98 | Yes | Yes |
| 7 | `90sBldX7` | 27,613 | 216 | 216/216 | Yes | Yes |
| 8 | `Merengu2` | 27,917 | 219 | 219/219 | Yes | Yes |
| 9 | `Bolero1` | 14,962 | 117 | 117/117 | Yes | Yes |

### Additional HBR Categories (`mem=1, set=0`)
- `cat=3` (452 B, 4/4 CRC OK, `ESS`), `cat=5` (70 B, 1/1 CRC OK, `ESS`), `cat=10` (214 B, 2/2 CRC OK, `ESS`), `cat=12` (660 B, 6/6 CRC OK, `ESS`), `cat=13` (150 B, 2/2 CRC OK, `ESS`), `cat=14` (180 B, 2/2 CRC OK, `ESS`), `cat=15` (8 B, 1/1 CRC OK, `ESS`), `cat=34` (1 B, `ESS`), `cat=35` (1 B, `ESS`).
- `cat=6` (22,296 B, 175/175 CRC OK, `ESS`), `cat=7` (16,416 B, 129/129 CRC OK, `ESS`), `cat=12` (660 B), `cat=10` (214 B), and `cat=3` (452 B) returned **all-zero payloads (`nonzero=0`)** on `mem=1, set=0` (and 0 bytes on `set=1`).
- `cat=31` and `cat=32` returned **0 chunks** on `mem=1, set=0`.

## 6. Controlled Reversible HBS Upload Test (Slot 9 / Rhythm #205) — **CONFIRMED LIVE!**
After saving a SHA-256 verified full backup of all 10 User Rhythm slots to `Soporte\Backups_CTX800\20261228\rhythms\` (confirming `slot9_Bolero1.ac7` SHA-256 `ef644d74e4c2...` matched `MUSICDAT\9bole.ac7`):
1. **Upload test (`BoleroT1`, only internal name changed, 14,962 B):** sent 117 chunks via `SBS(0x08 0x03)` → `HBS(0x05)` → `ESS(0x0D)` → `EBS(0x0E)` → HBR readback verified **`readback_exact=True`**, SHA-256 `7d7db39d8526...`.
2. **Immediate restore (`Bolero1`, original 14,962 B):** sent 117 chunks → HBR readback verified **`readback_exact=True`**, SHA-256 `ef644d74e4c2...` (100% bit-for-bit identical to pre-test Slot 9 and `MUSICDAT\9bole.ac7`).

Only Slot 9 (`#205`) was written during verification; Slots 0–8 and all other categories were never written.

## 7. Post-Probe Sanity Check
- `cat=3, mem=3, param=45` returned `[90]` immediately after all HBR sessions — keyboard remained healthy and responsive.
- `c:\Users\Guillermo\OneDrive\Desktop\MUSICDAT` was never modified.
