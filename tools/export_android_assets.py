"""Generate Android data from the desktop definitions; no Qt or MIDI device access."""
import csv
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from constants import constants as c
from models.tone import Tone
from tools.export_control_catalog import describe
from ui.i18n import tr, parameter_help, module_help


def describe_bilingual(parameter):
    os.environ["TONE_MUTANT_LANGUAGE"] = "es"
    info = describe(parameter)
    os.environ["TONE_MUTANT_LANGUAGE"] = "en"
    info["display_name_en"] = tr(parameter.name)
    info["description_en"] = parameter_help(parameter)
    os.environ["TONE_MUTANT_LANGUAGE"] = "es"
    return info


def describe_module(module):
    os.environ["TONE_MUTANT_LANGUAGE"] = "es"
    label_es = tr(module.name)
    help_es = module_help(module)
    os.environ["TONE_MUTANT_LANGUAGE"] = "en"
    label_en = tr(module.name)
    help_en = module_help(module)
    os.environ["TONE_MUTANT_LANGUAGE"] = "es"
    return {
        "id": module.id,
        "name": module.name,
        "label": label_es,
        "label_en": label_en,
        "help": help_es,
        "help_en": help_en,
        "parameters": [describe_bilingual(p) for p in module.dsp_parameter_list],
    }


def export():
    target = ROOT / "android/app/src/main/assets"
    target.mkdir(parents=True, exist_ok=True)
    tone = Tone()
    tone.configure_model(c.CTX_3000_5000)
    os.environ["TONE_MUTANT_LANGUAGE"] = "es"
    data = {
        "source": "Tone-Mutant desktop definitions; see NOTICE.txt",
        "models": [c.CTX_700_800, c.CTX_3000_5000, c.CTX_8000IN_9000IN],
        "main": [describe_bilingual(p) for p in tone.main_parameter_list],
        "advanced": [describe_bilingual(p) for p in tone.advanced_parameter_list],
        "dsp": [describe_module(m) for m in c.ALL_DSP_MODULES],
        "instruments": {model: [i.to_json() for i in instruments] for model, instruments in [
            (c.CTX_700_800, c.ALL_INSTRUMENTS_700_800),
            (c.CTX_3000_5000, c.ALL_INSTRUMENTS_3000_5000),
            (c.CTX_8000IN_9000IN, c.ALL_INSTRUMENTS_8000IN_9000IN)]},
        "calibration": [i.to_json() | {"label": tr(i.name), "label_en": i.name, "help": i.description} for i in c.CALIBRATION_TONES],
        "attack": [row[2] for row in c.ATTACK_AND_RELEASE_TIME],
        "short": list(c.SHORT_PARAMS),
        "translations": {s: tr(s) for m in c.ALL_DSP_MODULES for p in m.dsp_parameter_list for s in p.choices if isinstance(s, str)},
    }
    # Include the remaining control choices as well as DSP choices.
    for p in tone.main_parameter_list + tone.advanced_parameter_list:
        data["translations"].update({s: tr(s) for s in p.choices if isinstance(s, str)})
    (target / "catalog.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (target / "empty-tone.bin").write_bytes(c.EMPTY_TONE)
    shutil.copy2(ROOT / "captures/ctx800-survey-20261019.json", target / "ctx800-survey.json")
    shutil.copy2(ROOT / "constants/ctx800_tone_catalog.json", target / "ctx800_tone_catalog.json")
    shutil.copy2(ROOT / "constants/ac7editor_remap.txt", target / "ac7editor_remap.txt")
    shutil.copy2(ROOT / "constants/yamaha_psr_ctx_voices.json", target / "yamaha_psr_ctx_voices.json")
    shutil.copy2(ROOT / "constants/ctx_effect_profiles.json", target / "ctx_effect_profiles.json")
    forced_stereo_rows = []
    fs_csv = ROOT / "services/casio_rbk/patch_data/AiX Forced Stereo Tones.csv"
    if fs_csv.is_file():
        with open(fs_csv, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if len(row) < 5:
                    continue
                try:
                    forced_stereo_rows.append({
                        "program": int(row[1].strip()),
                        "bank": int(row[2].strip()),
                        "mono_ctx": int(row[3].strip()) != 0,
                        "mono_cdp": int(row[4].strip()) != 0,
                    })
                except ValueError:
                    continue
    (target / "forced_stereo_tones.json").write_text(
        json.dumps(forced_stereo_rows, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    maps_dir = target / "maps"
    maps_dir.mkdir(exist_ok=True)
    for map_name in (
        "yamaha-xg-ctx.json",
        "yamaha-brush-ctx.json",
        "yamaha-elec-dance-ctx.json",
        "yamaha-orch-ctx.json",
        "yamaha-latin-perc-ctx.json",
        "twokit-std-latin.json",
    ):
        shutil.copy2(ROOT / "services/y2c/maps" / map_name, maps_dir / map_name)
    shutil.copy2(ROOT / "LICENSE.md", target / "LICENSE-desktop.md")
    licenses = target / "licenses"
    licenses.mkdir(exist_ok=True)
    for source in (ROOT / "licenses").iterdir():
        if source.is_file() and source.name != "rtmidi2-MIT.txt":
            shutil.copy2(source, licenses / source.name)
    (target / "NOTICE.txt").write_text(
        "Tone Mutant Android deriva de Tone Mutant de Barsik-Barbosik y de la adaptación local en español.\n"
        "El protocolo y el constructor TON derivan también de Tone Tyrant/ac7maker de michgz (MIT).\n"
        "La conversión de ritmos Yamaha STY a AC7 incluye código/tablas portadas de yamaha2casio (MIT),\n"
        "el manejo de bancos RBK de casio-registrations (LGPL-2.1), la tabla comunitaria AC7Editor remap.txt\n"
        "y el catálogo enriquecido de tonos CT-X800 de ctx800-editor (GPL-3.0).\n"
        "Consulte LICENSE-desktop.md y licenses/ para las licencias y avisos originales.\n"
        "Se conservan las condiciones aplicables al código derivado. No se relicencian recursos de terceros.\n"
        "La aplicación Android usa Java y controles Android; no incluye el entorno Python ni Qt.\n",
        encoding="utf-8")
    print(f"Android: {len(data['dsp'])} DSP; " + ", ".join(f"{k}: {len(v)} tonos" for k, v in data['instruments'].items()))


if __name__ == "__main__":
    export()
