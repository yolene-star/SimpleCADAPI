"""Build the restricted worker using only SDK sources and Linux wheels."""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", type=Path, help="Dedicated build cache directory")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    sdk = here.parents[1] / "src/simplecadapi"
    with tempfile.TemporaryDirectory() as tmp:
        root = (args.context or Path(tmp)).resolve()
        root.mkdir(parents=True, exist_ok=True)
        deps = root / "dependencies"
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--target",
                str(deps),
                "--python-version",
                "3.12",
                "--python-platform",
                "x86_64-unknown-linux-gnu",
                "--only-binary",
                ":all:",
                "simplecadapi==2.3.0.post1",
                "marimo==0.25.2",
            ],
            check=True,
        )
        for file in sdk.rglob("*"):
            if (
                file.suffix not in (".py", ".json")
                or not file.is_file()
                or "webui" in file.parts
            ):
                continue
            target = root / "sdk" / file.relative_to(sdk)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        for name in ("Dockerfile", "Dockerfile.dockerignore"):
            shutil.copyfile(here / name, root / name)
        subprocess.run(
            [
                "docker",
                "build",
                "--platform=linux/amd64",
                "-t",
                "sca-agent-worker:local",
                str(root),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
