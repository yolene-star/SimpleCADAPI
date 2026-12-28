"""Run a bounded, opt-in trial with a new project. Never overwrite an allocation."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.deepseek.com"
MODEL = "deepseek-flash"
PLATE_PROMPT = "制作 100×60×5 mm 矩形板，按图加工通孔。"
PAIRS = [("ucp-1-0", "ucp-1-1"), ("ucp-2-1", "ucp-2-0"), ("ucp-3-0", "ucp-3-1")]
DRAWINGS = [("plate-A", "plate-B")]


def controls():
    from simplecadapi.editor import model_worker

    if not __debug__ or "--network=none" not in model_worker.command("verify"):
        raise RuntimeError("Use the isolated worker and enable assertions")
    image = subprocess.check_output(
        ["docker", "image", "inspect", model_worker.IMAGE, "--format", "{{.Id}}"],
        text=True,
    ).strip()
    digest = hashlib.sha256()
    paths = [
        *sorted((ROOT / "src/simplecadapi/editor").glob("*.py")),
        ROOT / "test/industrial_cases.py",
        ROOT / "test/industrial_oracle.py",
        ROOT / "tools/bench_linkage_chat.py",
        ROOT / "tools/bench_flange.py",
        ROOT / "tools/attempt_limit.py",
        Path(__file__).resolve(),
    ]
    for path in paths:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return {
        "image": image,
        "model": MODEL,
        "limit": 32,
        "runtime": digest.hexdigest(),
        "cache": "empty project, fresh process",
        "execution": "docker",
    }


def trial_settings(compare_delivery):
    settings = controls()
    if compare_delivery:
        settings.update(comparison="auto_delivery", hints_fixed="1", timeout_s=240)
    return settings


def attach(client, raw):
    """Route an attachment through DirectChat. Block image data at the HTTP boundary."""
    encoded = base64.b64encode(raw).decode("ascii")
    stream = client.stream
    client.stream = lambda body: stream(dict(body, plate_png=encoded))
    return encoded


def run_one(folder, name, settings, *, key=None):
    from industrial_cases import PROMPTS
    from industrial_oracle import check_step

    from simplecadapi.editor.direct_chat import DirectChat, connect_direct
    from tools.bench_linkage_chat import run_turn

    compare_delivery = settings.get("comparison") == "auto_delivery"
    if settings != trial_settings(compare_delivery):
        raise ValueError("Changed runtime or image")
    trial = folder / name
    trial.mkdir(exist_ok=False)
    plate = name.startswith("plate-")
    os.environ["SCA_AGENT_EXECUTION"] = "docker"
    if compare_delivery:
        if plate:
            raise ValueError("Delivery comparison requires an assembly")
        os.environ["SCA_AGENT_ASSEMBLY_HINTS"] = settings["hints_fixed"]
        os.environ["SCA_AGENT_AUTO_DELIVERY"] = name[-1]
        os.environ["SCA_AGENT_TIMEOUT_SECONDS"] = str(settings["timeout_s"])
    else:
        os.environ["SCA_AGENT_ASSEMBLY_HINTS"] = "0" if plate else name[-1]
    workspace = trial / "workspace"
    client = (
        connect_direct(workspace, BASE, MODEL)
        if key is None
        else DirectChat(workspace, BASE, MODEL, key)
    )
    thread = client.execute("create", {"title": "plate" if plate else "ucp"})["id"]
    prompt = PLATE_PROMPT if plate else PROMPTS["ucp"][0]
    meta = dict(settings, trial=name, hints=os.environ["SCA_AGENT_ASSEMBLY_HINTS"])
    if compare_delivery:
        meta["auto_delivery"] = os.environ["SCA_AGENT_AUTO_DELIVERY"]
    encoded = None
    if plate:
        raw = (ROOT / "docs/evidence/image-pair" / (name[-1] + ".png")).read_bytes()
        meta["png_sha256"] = hashlib.sha256(raw).hexdigest()
        encoded = attach(client, raw)
    send = client._http.open

    def checked(req, *args, **kwargs):
        if (
            req.full_url != BASE + "/chat/completions"
            or json.loads(req.data)["model"] != MODEL
        ):
            raise RuntimeError("Unexpected model endpoint")
        if encoded and (
            encoded.encode() in req.data
            or b"data:image/" in req.data
            or b'"image_url":' in req.data
        ):
            raise RuntimeError("Image must stay local")
        return send(req, *args, **kwargs)

    client._http.open = checked
    (trial / "meta.json").write_text(json.dumps(meta), "utf8")
    dest = trial / "initial"
    row = run_turn(client, thread, 1, prompt, dest)
    row["verified"] = False
    if row["delivered"]:
        ev = row["evidence"]
        path = client.root / ev["directory"] / ev["step"]
        try:
            if plate:
                from tools.bench_image_plate import reopened

                dims, holes = reopened(path)
                row.update(dimensions=dims, holes=holes)
                expected = (
                    [(-35, 0), (35, 0)]
                    if name == "plate-A"
                    else [(-35, -15), (-35, 15), (35, -15), (35, 15)]
                )
                if len(holes) != len(expected) or any(
                    sum(
                        (x - a) ** 2 + (y - b) ** 2 <= 0.01 and abs(d - 6) <= 0.1
                        for x, y, d in holes
                    )
                    != 1
                    for a, b in expected
                ):
                    raise ValueError("Hole pattern mismatch")
            else:
                check_step(path, "ucp", 1)
            row["verified"] = True
        except (AssertionError, OSError, ValueError, RuntimeError, TypeError) as exc:
            row["geometry_error"] = type(exc).__name__
    (dest / "result.json").write_text(
        json.dumps(row, ensure_ascii=False, indent=2), "utf8"
    )
    print(
        name,
        row["attempts"],
        row["elapsed_s"],
        row["verified"],
        row.get("error"),
        flush=True,
    )


def batch_key():
    """Prompt only once for concurrent workers on a clean installation."""
    import getpass
    import warnings

    from simplecadapi.editor import direct_chat

    store = getattr(direct_chat, "deepseek_credentials", None)
    if store and store.load(BASE):
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass(f"API key for {BASE} ({MODEL}): ").strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("Invalid API key")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=["ucp", "plate", "all"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--paid", action="store_true")
    parser.add_argument(
        "--compare-delivery",
        action="store_true",
        help="Vary only automatic delivery, with assembly hints enabled in both arms",
    )
    parser.add_argument(
        "--single",
        choices=[n for wave in PAIRS + DRAWINGS for n in wave],
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--key-stdin", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.compare_delivery and args.batch != "ucp":
        parser.error("--compare-delivery requires --batch ucp")
    waves = (
        PAIRS
        if args.batch == "ucp"
        else DRAWINGS
        if args.batch == "plate"
        else PAIRS + DRAWINGS
    )
    folder = args.output.resolve()
    if not args.paid:
        print("No API calls. Maximum requests:", sum(map(len, waves)) * 32)
        return
    lock = folder / "controls.json"
    if args.single:
        record = json.loads(lock.read_bytes())
        if record["waves"] != [list(w) for w in waves] or not any(
            args.single in w for w in waves
        ):
            raise ValueError("Not in this batch")
        if args.compare_delivery != (
            record["settings"].get("comparison") == "auto_delivery"
        ):
            raise ValueError("Different experiment selected")
        key = sys.stdin.readline().strip() if args.key_stdin else None
        if key == "":
            raise ValueError("Missing API key")
        run_one(folder, args.single, record["settings"], key=key)
        return
    settings = trial_settings(args.compare_delivery)
    folder.mkdir(parents=True, exist_ok=False)
    lock.write_text(
        json.dumps({"settings": settings, "waves": waves}, indent=2), "utf8"
    )
    key = batch_key()
    for wave in waves:
        jobs = []
        for name in wave:
            print("start", name, flush=True)
            jobs.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "tools.bench_cad_pairs",
                        "--paid",
                        "--batch",
                        args.batch,
                        "--output",
                        str(folder),
                        *(["--compare-delivery"] if args.compare_delivery else []),
                        "--single",
                        name,
                        *(["--key-stdin"] if key else []),
                    ],
                    stdin=subprocess.PIPE if key else None,
                )
            )
            if key:
                with jobs[-1].stdin as pipe:
                    pipe.write((key + "\n").encode("ascii"))
        codes = [job.wait() for job in jobs]
        if any(codes):
            raise RuntimeError("Incomplete wave; no automatic retries")
        if all(
            json.loads((folder / n / "initial/result.json").read_bytes())[
                "known_tokens"
            ]["total_tokens"]
            == 0
            for n in wave
        ):
            raise RuntimeError("No recorded usage, pausing the batch")


if __name__ == "__main__":
    main()
