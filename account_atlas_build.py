"""Build an offline, numeric-only Atlas CN reference; no user data or artwork."""

from __future__ import annotations
import argparse
import gzip
import hashlib
import json
import os
import urllib.request
import time
import shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent
DATA = HERE / "account_atlas.json.gz"
BASE = "https://api.atlasacademy.io/export/CN/"
FILES = [
    "NiceCard",
    "NiceAttributeRelation",
    "NiceClassAttackRate",
    "NiceClassRelation",
    "NiceConstant",
    "NiceSvtGrailCost",
    "nice_servant",
]


def fetch(name, cache):
    path = cache / (name + ".json")
    if not path.exists():
        tmp = path.with_suffix(".part")
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    BASE + path.name,
                    headers={
                        "Accept-Encoding": "gzip",
                        "User-Agent": "FGO-Android-MCP/1.0 offline facts",
                    },
                )
                with (
                    urllib.request.urlopen(req, timeout=50) as response,
                    tmp.open("wb") as target,
                ):
                    source = (
                        gzip.GzipFile(fileobj=response)
                        if response.headers.get("Content-Encoding") == "gzip"
                        else response
                    )
                    shutil.copyfileobj(source, target)
                os.replace(tmp, path)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
    return path


def collect(cache):
    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(FILES, pool.map(lambda n: fetch(n, cache), FILES)))


def mats(table):
    return {
        level: {**{x["item"]["name"]: x["amount"] for x in v["items"]}, "QP": v["qp"]}
        for level, v in table.items()
    }


def servant(s):
    nps = {}
    for n in s["noblePhantasms"]:
        effects = []
        for f in n["functions"]:
            if not f.get("svals"):
                continue
            effects.append(
                dict(
                    kind=f["funcType"],
                    target=f["funcTargetType"],
                    buffs=[b["type"] for b in f.get("buffs", [])],
                    conditions=[
                        t["name"]
                        for b in f.get("buffs", [])
                        for t in b.get("tvals", [])
                    ],
                    values=[
                        [
                            {
                                k: v
                                for k, v in row.items()
                                if k in ("Value", "Correction", "Rate", "Target")
                            }
                            for row in f.get("svals" + suffix, f["svals"])
                        ]
                        for suffix in ("", "2", "3", "4", "5")
                    ],
                )
            )
        nps[str(n["id"])] = dict(
            card=str(n["card"]), status=n.get("strengthStatus"), effects=effects
        )
    skills = {}
    for k in s["skills"]:
        effects = [
            dict(
                target=f["funcTargetType"], values=[v.get("Value") for v in f["svals"]]
            )
            for f in k["functions"]
            if f["funcType"] == "gainNp" and f.get("svals")
        ]
        skills[str(k["id"])] = dict(
            slot=k["num"], status=k.get("strengthStatus"), charges=effects
        )
    return dict(
        name=s["name"],
        rarity=s["rarity"],
        className=s["className"],
        attribute=s["attribute"],
        cost=s["cost"],
        atk=s["atkGrowth"],
        exp=s["expGrowth"],
        cap=s["lvMax"],
        limits={stage["limitCount"]: stage["lvMax"] for stage in s["limits"]},
        asc=mats(s["ascensionMaterials"]),
        skill=mats(s["skillMaterials"]),
        append=mats(s["appendSkillMaterials"]),
        unlock={
            str(a["num"] - 99): sum(
                i["amount"]
                for i in a.get("unlockMaterials", [])
                if i["item"]["type"] == "svtCoin"
            )
            for a in s["appendPassive"]
        },
        nps=nps,
        skills=skills,
    )


def build(cache):
    paths = collect(cache)

    def load(name):
        return json.loads(paths[name].read_bytes())

    constants = load("NiceConstant")
    rows = {
        str(s["id"]): servant(s)
        for s in load("nice_servant")
        if s["type"] in ("normal", "heroine")
    }
    data = dict(
        schema=1,
        region="CN",
        base=BASE,
        sha256={
            k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in paths.items()
        },
        rate=constants["ATTACK_RATE"],
        low=constants["ATTACK_RATE_RANDOM_MIN"],
        high=constants["ATTACK_RATE_RANDOM_MAX"],
        card={k: v["1"]["adjustAtk"] for k, v in load("NiceCard").items() if "1" in v},
        class_rate=load("NiceClassAttackRate"),
        relation=load("NiceClassRelation"),
        attribute=load("NiceAttributeRelation"),
        grails=load("NiceSvtGrailCost"),
        servants=rows,
    )
    if len(rows) < 400 or data["low"] != 900 or data["high"] != 1100:
        raise ValueError("Unexpected Atlas export. Keep previous snapshot.")
    target = DATA.with_suffix(".part")
    target.write_bytes(
        gzip.compress(
            json.dumps(
                data, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ).encode(),
            mtime=0,
        )
    )
    os.replace(target, DATA)
    print(f"{len(rows)} servants, {DATA.stat().st_size:,} compressed bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cache",
        type=Path,
        help="Use an existing export folder; fetch missing files only",
    )
    args = parser.parse_args()
    if args.cache:
        build(args.cache)
    else:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as folder:
            build(Path(folder))
