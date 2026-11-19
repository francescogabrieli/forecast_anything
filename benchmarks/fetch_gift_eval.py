"""Download and verify the seven GIFT-Eval Arrow files pinned by compare_timestral."""

from __future__ import annotations

import argparse
import hashlib
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

from .compare_timestral import DATASET_REVISION, INPUT_SHA256

_SUBPATHS = {
    "saugeenday": "saugeenday/D",
    "solar": "solar/H",
    "us_births": "us_births/D",
}


def _remote_path(dataset: str) -> str:
    folder = _SUBPATHS.get(dataset, dataset)
    return f"{folder}/data-00000-of-00001.arrow"


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch_gift_eval(output: Path) -> dict[str, str]:
    """Fetch the pinned raw source files and atomically verify each SHA-256."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    result = {}
    for dataset, expected in sorted(INPUT_SHA256.items()):
        destination = output / f"{dataset}.arrow"
        if destination.is_file() and _digest(destination) == expected:
            result[dataset] = expected
            continue
        url = (
            "https://huggingface.co/datasets/Salesforce/GiftEval/resolve/"
            f"{DATASET_REVISION}/{_remote_path(dataset)}"
        )
        request = Request(url, headers={"User-Agent": "forecast-anything/phase1c"})
        with tempfile.NamedTemporaryFile(dir=output, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            try:
                with urlopen(request, timeout=120) as response:
                    while block := response.read(1024 * 1024):
                        temporary.write(block)
            except BaseException:
                temporary_path.unlink(missing_ok=True)
                raise
        actual = _digest(temporary_path)
        if actual != expected:
            temporary_path.unlink(missing_ok=True)
            raise ValueError(f"GIFT-Eval SHA-256 mismatch for {dataset}: {actual}")
        temporary_path.replace(destination)
        result[dataset] = actual
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".local/gift-eval"))
    args = parser.parse_args()
    for dataset, digest in fetch_gift_eval(args.output).items():
        print(f"{dataset} {digest}")


if __name__ == "__main__":
    main()
