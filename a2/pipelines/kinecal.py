"""Download KINECAL sit-to-stand skeletons and clean them into silver Parquet.

    python -m a2.pipelines.kinecal download            # ~170 MB of STS-5 skeleton files
    python -m a2.pipelines.kinecal clean               # -> a2/data/sample-clean-data/kinecal

Only the register and the STS-5 skeleton frames are fetched from PhysioNet's open S3
bucket (CC0, no account needed); the 86 GB of depth images are skipped.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
import xml.etree.ElementTree as ET

from .adapters.kinecal import DEFAULT_GROUPS, GROUPS, MOVEMENT, KINECALMapper
from .shared.config import PROJECT_ROOT, PipelineConfig


LOGGER = logging.getLogger("movemint.kinecal")
BUCKET_URL = "https://physionet-open.s3.amazonaws.com"
VERSION_PREFIX = "kinecal/1.0.3/"
DEFAULT_RAW = PROJECT_ROOT / "a2/data/sample-raw-data/kinecal"
DEFAULT_SILVER = PROJECT_ROOT / "a2/data/sample-clean-data"
_S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def list_keys(prefix, *, delimiter=None):
    """(keys, common prefixes) under prefix in the public bucket, following pagination."""
    keys, prefixes, token = [], [], None
    while True:
        query = {"list-type": "2", "prefix": prefix}
        if delimiter:
            query["delimiter"] = delimiter
        if token:
            query["continuation-token"] = token
        with urlopen(f"{BUCKET_URL}/?{urlencode(query)}", timeout=60) as response:
            root = ET.fromstring(response.read())
        keys += [node.text for node in root.iter(f"{_S3}Key")]
        prefixes += [node.text for node in root.iter(f"{_S3}Prefix") if node.text != prefix]
        token = root.findtext(f"{_S3}NextContinuationToken")
        if not token:
            return keys, prefixes


def sts_keys():
    """register.csv plus every STS-5 skeleton frame key, one participant folder at a time."""
    _, folders = list_keys(VERSION_PREFIX + "kinecal/", delimiter="/")
    keys = [VERSION_PREFIX + "register.csv"]
    for folder in folders:
        number = folder.rstrip("/").rsplit("/", 1)[-1]
        frames, _ = list_keys(f"{folder}{number}_{MOVEMENT}/skel/")
        keys += [key for key in frames if key.endswith(".txt")]
    return keys


def _fetch(key, output):
    path = output / key[len(VERSION_PREFIX):]
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(f"{BUCKET_URL}/{key}", timeout=60) as response:
        data = response.read()
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_bytes(data)
    temporary.replace(path)  # never leave a half-written frame behind
    return True


def download(output, *, workers=16):
    """Mirror the needed keys under output in the bucket's layout; existing files are kept."""
    keys = sts_keys()
    LOGGER.info("%d files to check under %s", len(keys), output)
    fetched = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, new in enumerate(pool.map(lambda key: _fetch(key, Path(output)), keys), 1):
            fetched += new
            if done % 5000 == 0:
                LOGGER.info("Checked %d/%d files", done, len(keys))
    LOGGER.info("Downloaded %d new files", fetched)
    return len(keys)


def clean(raw, output, *, groups=DEFAULT_GROUPS, dataset_name="kinecal"):
    mapper = KINECALMapper(raw, groups=groups, dataset_name=dataset_name)
    config = PipelineConfig(input_uri=str(raw), output_uri=str(output))
    return mapper.write_parquet(config=config)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("download", help="fetch the register and STS-5 skeleton frames")
    get.add_argument("--output", type=Path, default=DEFAULT_RAW)
    get.add_argument("--workers", type=int, default=16)
    tidy = commands.add_parser("clean", help="map skeletons to silver Parquet")
    tidy.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    tidy.add_argument("--output", type=Path, default=DEFAULT_SILVER, help="silver base; appends --dataset-name")
    tidy.add_argument("--groups", nargs="+", default=list(DEFAULT_GROUPS), choices=sorted(GROUPS))
    tidy.add_argument("--dataset-name", default="kinecal")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.command == "download":
            download(args.output, workers=args.workers)
        else:
            for name, path in clean(args.raw, args.output, groups=tuple(args.groups),
                                    dataset_name=args.dataset_name).items():
                LOGGER.info("Saved %s: %s", name, path)
    except Exception as exc:
        LOGGER.error("KINECAL %s failed (%s): %s", args.command, type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
