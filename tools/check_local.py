"""Offline startup checks for the Windows checkout. Never requests credentials."""

import argparse
import importlib.metadata
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def assets(directory):
    hint = (
        "Run npm.cmd --prefix editor-web ci and npm.cmd --prefix editor-web run build"
    )
    index = directory / "index.html"
    if not index.is_file():
        raise ValueError(hint)
    refs = re.findall(
        r'(?:href|src)="(/assets/[^"]+)"', index.read_text(encoding="utf8")
    )
    if not all(any(ref.endswith(ext) for ref in refs) for ext in (".js", ".css")):
        raise ValueError(hint)
    for ref in refs:
        path = directory / ref[1:]
        if not path.is_file() or not path.stat().st_size:
            raise ValueError("Missing built asset. " + hint)
    return refs


def inspect(base=None, model=None):
    import simplecadapi as scad
    from simplecadapi._cpp import _native
    from simplecadapi.editor import direct_chat, local_agent, server
    from simplecadapi.editor.modeling_skill import TARGET, ModelingSkill
    from simplecadapi.editor.physpace import CloudError

    source = ROOT / "src/simplecadapi"
    for module in (scad, _native, direct_chat, local_agent, server):
        if not Path(module.__file__).resolve().is_relative_to(source):
            raise ValueError(
                "Wrong SDK import. Launch via tools/sca-local.ps1 with checkout src first."
            )
    version = importlib.metadata.version("simplecadapi")
    if version != "2.3.0.post1":
        raise ValueError("Install simplecadapi[editor]==2.3.0.post1 in .venv")
    marimo = importlib.metadata.version("marimo")
    if base is not None:
        url = urlsplit(direct_chat.endpoint(base))
        if url.path.lower().endswith(("/responses", "/chat/completions")):
            raise ValueError(
                "Remove /responses or /chat/completions from BaseUrl. Keep the API version prefix."
            )
        if not model or not model.strip():
            raise ValueError("Supply a non-empty Model ID.")
    if abs(scad.make_box_rsolid(1.0, 1.0, 1.0).get_volume() - 1.0) > 1e-8:
        raise ValueError("Native solid volume check failed")
    try:
        skill = ModelingSkill()
    except CloudError as error:
        raise ValueError("Check skillproj.toml and the bundled docs/skill resources.") from error
    return {
        "ok": True,
        "python": sys.version.split()[0],
        "sdk": version,
        "marimo": marimo,
        "warnings": []
        if marimo.startswith("0.25.")
        else [
            "Notebook runtime tested on marimo 0.25. Run uv pip install marimo==0.25.2 for the tested setup."
        ],
        "source": Path(scad.__file__).resolve().relative_to(ROOT).as_posix(),
        "native": Path(_native.__file__).name,
        "assets": assets(server.DIST_DIR),
        "agent_api": "/chat/completions (stream + tools)",
        "modeling_skill": {"target": TARGET, "workflows": list(skill.routes)},
        "provider_contacted": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--model")
    args = parser.parse_args()
    try:
        report = inspect(args.base, args.model)
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        reason = (
            str(error)
            if isinstance(error, ValueError)
            else "Check Python 3.12, simplecadapi[editor]==2.3.0.post1 and the Windows native extension."
        )
        print(json.dumps({"ok": False, "error": reason}), file=sys.stderr)
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
