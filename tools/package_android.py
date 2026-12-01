"""Package a verified debug APK and corresponding sources outside versioned files."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def package(output, expected_version=None):
    apk_directory = ROOT / "android/app/build/outputs/apk/debug"
    metadata = json.loads((apk_directory / "output-metadata.json").read_text(encoding="utf-8"))
    elements = metadata["elements"]
    if len(elements) != 1:
        raise ValueError("Se esperaba una única APK universal")
    version = elements[0]["versionName"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or (expected_version and expected_version != version):
        raise ValueError("La versión compilada no coincide con la entrega solicitada")
    output = output.resolve()
    if output == ROOT:
        raise ValueError("La entrega no puede reemplazar la raíz de las fuentes")
    if ROOT in output.parents:
        # The local central Entregas directory can be a junction to ignored dist/.
        ignored = subprocess.run(["git", "check-ignore", "--quiet", "--", output.relative_to(ROOT).as_posix()], cwd=ROOT)
        if ignored.returncode != 0:
            raise ValueError("La entrega debe quedar fuera de las fuentes versionadas o en una carpeta excluida de Git")
    output.mkdir(parents=True, exist_ok=True)
    apk = apk_directory / elements[0]["outputFile"]
    with zipfile.ZipFile(apk) as archive:
        native = [name for name in archive.namelist() if name.startswith("lib/") or name.endswith(".so")]
        if native:
            raise ValueError(f"Se esperaba una APK Java universal, pero contiene bibliotecas nativas: {native}")
        if "classes.dex" not in archive.namelist():
            raise ValueError("APK sin motor DEX")
    tests = []
    for source in sorted((ROOT / "android/app/build/test-results/testDebugUnitTest").glob("TEST-*.xml")):
        suite = ET.parse(source).getroot()
        result = {k: suite.attrib[k] for k in ("name", "tests", "failures", "errors")}
        if int(result["failures"]) or int(result["errors"]):
            raise ValueError(f"Hay pruebas fallidas: {result}")
        tests.append(result)
    if not tests:
        raise ValueError("No se encontraron resultados de pruebas Java")
    lint = ROOT / "android/app/build/reports/lint-results-debug.txt"
    if "0 errors," not in lint.read_text(encoding="utf-8"):
        raise ValueError("Lint no confirma cero errores")
    files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT).decode("utf-8").split("\0")
    # Use Git's ignore rules; never follow directory junctions or include local keys/caches.
    paths = sorted({name for name in files if name and (ROOT / name).is_file()})
    forbidden = {".jks", ".keystore", ".p12", ".pfx", ".apk", ".aab"}
    if any(Path(name).suffix.lower() in forbidden or any(p in {".runtime", ".gradle", ".codex-tools", ".git"} for p in Path(name).parts) for name in paths):
        raise ValueError("La lista de fuentes contiene una clave, paquete o caché local")
    source_zip = output / f"ToneMutant-Android-{version}-fuentes.zip"
    with zipfile.ZipFile(source_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in paths:
            archive.write(ROOT / name, "Tone-Mutant/" + name)
    destination = output / f"ToneMutant-Android-{version}-universal.apk"
    shutil.copy2(apk, destination)
    shutil.copy2(ROOT / "android/README.md", output / "LEEME-ANDROID.md")
    shutil.copy2(ROOT / "docs/ANDROID_TESTS.md", output / "PRUEBAS-ANDROID.md")
    revision = ROOT / f"docs/ANDROID_REVISION_{version}.md"
    if revision.exists():
        shutil.copy2(revision, output / f"REVISION-{version}.md")
    reports = output / "resultados"
    reports.mkdir(exist_ok=True)
    for source in (ROOT / "android/app/build/test-results/testDebugUnitTest").glob("TEST-*.xml"):
        shutil.copy2(source, reports / source.name)
    shutil.copy2(lint, reports / "lint.txt")
    manifest = {"version": version, "version_code": elements[0]["versionCode"], "package": metadata["applicationId"], "variant": "debug",
                "minimum_android": "7.0 / API 24", "target_sdk": 35,
                "architecture": "Java universal, 32 y 64 bits; sin bibliotecas nativas",
                "base_git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "source_state": "Incluye los cambios locales nuevos; la revisión base no identifica por sí sola estas fuentes",
                "java_tests": tests, "physical_android_tested": False, "talkback_auditory_tested": False,
                "files": {}}
    for file in sorted(output.rglob("*")):
        if file.is_file() and file.name != "MANIFIESTO.json":
            manifest["files"][file.relative_to(output).as_posix()] = {"bytes": file.stat().st_size, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
    (output / "MANIFIESTO.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "apk_bytes": destination.stat().st_size,
                      "java_tests": sum(int(s["tests"]) for s in tests),
                      "source_files": len(paths), "sha256": manifest["files"][destination.name]["sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", help="Require this compiled version before packaging")
    args = parser.parse_args()
    package(args.output, args.version)
