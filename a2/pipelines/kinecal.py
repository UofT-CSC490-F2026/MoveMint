"""Download selected KINECAL skeletons and clean them into silver Parquet.

    python -m a2.pipelines.kinecal download            # ~170 MB of STS-5 skeleton files
    python -m a2.pipelines.kinecal clean               # -> a2/data/sample-clean-data/kinecal

Only the register and selected movement skeleton frames are fetched from PhysioNet's open S3
bucket (CC0, no account needed); the 86 GB of depth images are skipped.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import logging
from pathlib import Path
import random
import re
import threading
import time
from urllib.parse import quote, urlencode, urlparse
from urllib.request import urlopen
import xml.etree.ElementTree as ET

from .adapters.kinecal import (
    DEFAULT_GROUPS, EXERCISE_MOVEMENTS, GROUPS, MOVEMENT, KINECALMapper, register_groups,
)
from .shared.config import PROJECT_ROOT, PipelineConfig


LOGGER = logging.getLogger("movemint.kinecal")
BUCKET_URL = "https://physionet-open.s3.amazonaws.com"
VERSION_PREFIX = "kinecal/1.0.3/"
INVENTORY_VERSION = 1
# Exact release folder names supported by the clinical adapters.
MOVEMENTS = tuple(EXERCISE_MOVEMENTS.values())
ETAG = re.compile(r"[a-f0-9]{32}")  # single-part upload: the ETag is the object's MD5
DEFAULT_RAW = PROJECT_ROOT / "a2/data/sample-raw-data/kinecal"
DEFAULT_SILVER = PROJECT_ROOT / "a2/data/sample-clean-data"
_S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def list_objects(prefix, *, delimiter=None):
    """([{key, size, etag}], common prefixes) under prefix in the public bucket, following pagination."""
    objects, prefixes, token = [], [], None
    while True:
        query = {"list-type": "2", "prefix": prefix}
        if delimiter:
            query["delimiter"] = delimiter
        if token:
            query["continuation-token"] = token
        with urlopen(f"{BUCKET_URL}/?{urlencode(query)}", timeout=60) as response:
            root = ET.fromstring(response.read())
        objects += [{"key": node.findtext(f"{_S3}Key"), "size": int(node.findtext(f"{_S3}Size")),
                     "etag": node.findtext(f"{_S3}ETag").strip('"')}
                    for node in root.iter(f"{_S3}Contents")]
        prefixes += [node.text for node in root.iter(f"{_S3}Prefix") if node.text != prefix]
        token = root.findtext(f"{_S3}NextContinuationToken")
        if not token:
            return objects, prefixes


def list_keys(prefix, *, delimiter=None):
    """(keys, common prefixes) under prefix in the public bucket, following pagination."""
    objects, prefixes = list_objects(prefix, delimiter=delimiter)
    return [entry["key"] for entry in objects], prefixes


def build_inventory(register_text, groups, *, movement=MOVEMENT):
    """List every skeleton frame of the selected groups' participants, with sizes and MD5 ETags.

    The inventory pins a cloud run's inputs without downloading frames: about one listing
    call per participant. The cloud worker then fetches and checks every listed frame.
    """
    participants = register_groups(register_text, groups)
    (register,), _ = list_objects(VERSION_PREFIX + "register.csv")
    _, folders = list_keys(VERSION_PREFIX + "kinecal/", delimiter="/")
    objects = []
    for folder in folders:
        number = folder.rstrip("/").rsplit("/", 1)[-1]
        if number not in participants:
            continue
        frames, _ = list_objects(f"{folder}{number}_{movement}/skel/")
        objects += [{**entry, "key": entry["key"][len(VERSION_PREFIX):]}
                    for entry in frames if entry["key"].endswith(".txt")]
    inventory = {"schema_version": INVENTORY_VERSION, "release": VERSION_PREFIX, "movement": movement,
                 "groups": list(groups), "register": {"size": register["size"], "etag": register["etag"]},
                 "objects": sorted(objects, key=lambda entry: entry["key"])}
    return validate_inventory(inventory)


def validate_inventory(inventory):
    """Refuse an inventory that is not a complete, safe listing of this release's frames."""
    if (not isinstance(inventory, dict) or inventory.get("schema_version") != INVENTORY_VERSION
            or inventory.get("release") != VERSION_PREFIX or inventory.get("movement") not in MOVEMENTS):
        raise ValueError(f"Expected a KINECAL {VERSION_PREFIX} inventory of a supported movement")
    groups = inventory.get("groups")
    if not isinstance(groups, list) or not groups or len(set(groups)) != len(groups) or set(groups) - set(GROUPS):
        raise ValueError("Inventory groups must be distinct KINECAL register groups")
    frame = re.compile(rf"kinecal/(\d+)/\1_{re.escape(inventory['movement'])}/skel/[A-Za-z0-9_]+\.txt")
    objects = inventory.get("objects")
    if not isinstance(objects, list) or not objects:
        raise ValueError("Inventory lists no skeleton frames")
    keys = [entry.get("key") if isinstance(entry, dict) else None for entry in objects]
    if keys != sorted(set(keys), key=str) or not all(isinstance(key, str) and frame.fullmatch(key) for key in keys):
        raise ValueError("Inventory keys must be unique, sorted skeleton frame paths")
    for entry in [inventory.get("register"), *objects]:
        if (not isinstance(entry, dict) or type(entry.get("size")) is not int or entry["size"] < 0
                or not isinstance(entry.get("etag"), str) or not ETAG.fullmatch(entry["etag"])):
            raise ValueError("Every inventory object needs a size and a single-part MD5 ETag")
    return inventory


def _checked(data, entry, name):
    if len(data) != entry["size"] or hashlib.md5(data, usedforsecurity=False).hexdigest() != entry["etag"]:
        raise ValueError(f"PhysioNet object differs from the inventory: {name}")
    return data


_connections = threading.local()  # one kept-alive HTTPS connection per fetch thread


def _backoff(attempt, retry_after=None):
    """Seconds before the next attempt: Retry-After when given, else exponential with jitter (capped at 30 s)."""
    if retry_after and retry_after.isdigit():
        return min(int(retry_after), 60)
    return min(30.0, 2.0 ** attempt) * random.uniform(0.5, 1.5)


def _get(key, attempts=5, sleep=time.sleep):
    """GET one object, retrying network errors, throttling and 5xx with backoff; other statuses fail at once."""
    for attempt in range(attempts):
        connection = getattr(_connections, "value", None)
        if connection is None:
            connection = _connections.value = http.client.HTTPSConnection(urlparse(BUCKET_URL).netloc, timeout=60)
        try:
            connection.request("GET", "/" + quote(key))
            response = connection.getresponse()
            data = response.read()
        except (OSError, http.client.HTTPException):
            connection.close()
            _connections.value = None
            if attempt == attempts - 1:
                raise
            sleep(_backoff(attempt))
            continue
        if response.status == 200:
            return data  # a changed object fails the checksum instead
        error = OSError(f"PhysioNet returned HTTP {response.status} for {key}")
        if (response.status != 429 and response.status < 500) or attempt == attempts - 1:
            raise error
        sleep(_backoff(attempt, response.getheader("Retry-After")))


def fetch_register():
    """The KINECAL register.csv bytes."""
    return _get(VERSION_PREFIX + "register.csv")


def fetch_inventory(inventory, register_bytes, root, *, workers=32):
    """Lay out register.csv and every listed frame under root, each checked against the inventory."""
    validate_inventory(inventory)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "register.csv").write_bytes(_checked(register_bytes, inventory["register"], "register.csv"))

    def fetch(entry):
        path = root / entry["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_checked(_get(inventory["release"] + entry["key"]), entry, entry["key"]))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, _ in enumerate(pool.map(fetch, inventory["objects"]), 1):
            if done % 1000 == 0 or done == len(inventory["objects"]):
                LOGGER.info("Fetched %d/%d frames", done, len(inventory["objects"]))
    return root


def skeleton_keys(exercise="sit_to_stand"):
    """Register plus selected movement skeletons; never fetch depth images."""
    movement = EXERCISE_MOVEMENTS[exercise]
    _, folders = list_keys(VERSION_PREFIX + "kinecal/", delimiter="/")
    keys = [VERSION_PREFIX + "register.csv"]
    for folder in folders:
        number = folder.rstrip("/").rsplit("/", 1)[-1]
        frames, _ = list_keys(f"{folder}{number}_{movement}/skel/")
        keys += [key for key in frames if key.endswith(".txt")]
    return keys


def sts_keys():
    """Backward-compatible sit-to-stand key listing."""
    return skeleton_keys()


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


def download(output, *, workers=16, exercise="sit_to_stand"):
    """Mirror the needed keys under output in the bucket's layout; existing files are kept."""
    keys = skeleton_keys(exercise)
    LOGGER.info("%d files to check under %s", len(keys), output)
    fetched = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, new in enumerate(pool.map(lambda key: _fetch(key, Path(output)), keys), 1):
            fetched += new
            if done % 5000 == 0:
                LOGGER.info("Checked %d/%d files", done, len(keys))
    LOGGER.info("Downloaded %d new files", fetched)
    return len(keys)


def clean(raw, output, *, groups=DEFAULT_GROUPS, dataset_name=None, exercise="sit_to_stand"):
    mapper = KINECALMapper(raw, groups=groups, dataset_name=dataset_name, exercise_id=exercise)
    config = PipelineConfig(input_uri=str(raw), output_uri=str(output))
    return mapper.write_parquet(config=config)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("download", help="fetch the register and selected movement skeleton frames")
    get.add_argument("--output", type=Path, default=DEFAULT_RAW)
    get.add_argument("--workers", type=int, default=16)
    tidy = commands.add_parser("clean", help="map skeletons to silver Parquet")
    tidy.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    tidy.add_argument("--output", type=Path, default=DEFAULT_SILVER, help="silver base; appends --dataset-name")
    tidy.add_argument("--groups", nargs="+", default=list(DEFAULT_GROUPS), choices=sorted(GROUPS))
    tidy.add_argument("--dataset-name", help="Override source/output name; defaults to a separate folder per exercise")
    for command in (get, tidy):
        command.add_argument("--exercise", choices=tuple(EXERCISE_MOVEMENTS), default="sit_to_stand")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.command == "download":
            download(args.output, workers=args.workers, exercise=args.exercise)
        else:
            for name, path in clean(args.raw, args.output, groups=tuple(args.groups),
                                    dataset_name=args.dataset_name, exercise=args.exercise).items():
                LOGGER.info("Saved %s: %s", name, path)
    except Exception as exc:
        LOGGER.error("KINECAL %s failed (%s): %s", args.command, type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
