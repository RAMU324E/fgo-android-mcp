"""Attack scenarios: thousandths as in Atlas. No implicit CE, board, passive or skill buffs."""

from __future__ import annotations
from functools import lru_cache
from fractions import Fraction
from account_growth import atlas, servant, checked
from account_db import history


def factor(value):
    return Fraction(value, 1000)


def lookup(sid):
    s = servant(sid)
    return dict(
        id=str(sid),
        **{
            k: s[k]
            for k in (
                "name",
                "className",
                "rarity",
                "attribute",
                "cap",
                "cost",
                "skills",
            )
        },
        np={
            k: dict(
                card=n["card"],
                status=n["status"],
                effects=[f["kind"] for f in n["effects"]],
            )
            for k, n in s["nps"].items()
        },
    )


def _damage(
    servant_id,
    np_id,
    np_level,
    level,
    enemy_class,
    enemy_attribute,
    oc=1,
    bonus_atk=0,
    attack=0,
    card=0,
    power=0,
    np_buff=0,
    oberon=False,
    trait_hit=False,
    special=1000,
    flat=0,
    damage_taken=1000,
    extra_multiplier=1000,
    hp=None,
):
    db = atlas()
    s = servant(servant_id)
    for k, v in [
        ("attack", attack),
        ("card", card),
        ("power", power),
        ("np_buff", np_buff),
    ]:
        checked(v, -1000, 50000, k)
    for k, v in [
        ("special", special),
        ("damage_taken", damage_taken),
        ("extra_multiplier", extra_multiplier),
    ]:
        checked(v, 0, 50000, k)
    if type(oberon) is not bool or type(trait_hit) is not bool:
        raise ValueError("oberon and trait_hit must be booleans")
    checked(level, 1, len(s["atk"]), "level")
    checked(np_level, 1, 5, "np_level")
    checked(oc, 1, 5, "oc")
    checked(flat, -1000000, 1000000, "flat")
    checked(bonus_atk, 0, 50000, "bonus_atk")
    if hp is not None:
        checked(hp, 1, 10**12, "hp")
    n = s["nps"].get(str(np_id))
    if not n:
        raise ValueError(
            "specify exact NP ID (see atlas_lookup); do not assume upgrade or transformation"
        )
    damage = [f for f in n["effects"] if f["kind"].startswith("damageNp")]
    if len(damage) != 1 or damage[0]["kind"] not in {
        "damageNp",
        "damageNpIndividual",
        "damageNpPierce",
    }:
        raise ValueError("nonstandard or nondamaging NP; unsupported")
    row = damage[0]["values"][oc - 1][np_level - 1]
    if trait_hit:
        if damage[0]["kind"] != "damageNpIndividual" or not row.get("Correction"):
            raise ValueError("no supported trait multiplier")
        if special != 1000:
            raise ValueError("do not double-count the NP trait")
        special = row["Correction"]
    factors = [
        db["rate"],
        row["Value"],
        db["card"][n["card"]],
        1000 + card,
        db["class_rate"][s["className"]],
        db["relation"][s["className"]][enemy_class],
        db["attribute"][s["attribute"]][enemy_attribute],
        1000 + attack,
        max(0, 1000 + power + np_buff * (2 if oberon else 1)),
        special,
        damage_taken,
        extra_multiplier,
    ]
    atk = s["atk"][level - 1] + bonus_atk
    base = Fraction(atk)
    for v in factors:
        base *= factor(v)
    damages = [
        max(0, int(base * factor(i)) + flat) for i in range(db["low"], db["high"])
    ]
    before = []
    for f in n["effects"]:
        if f is damage[0]:
            break
        if f["buffs"]:
            a = f["values"][oc - 1]
            v = a[np_level - 1] if len(a) >= np_level else {}
            before.append(
                {
                    "buffs": f["buffs"],
                    "target": f["target"],
                    "conditions": f["conditions"],
                    "value": v.get("Value"),
                    "rate": v.get("Rate"),
                }
            )
    return dict(
        source="Atlas CN scenario; buffs and NP pre-effects must be included by caller",
        id=str(servant_id),
        np_id=str(np_id),
        atk=atk,
        base_np=row["Value"],
        trait_multiplier=special,
        pre_effects_not_auto_applied=before,
        minimum=min(damages),
        at_1000=max(0, int(base) + flat),
        mean=sum(damages) / len(damages),
        maximum=max(damages),
        rolls=len(damages),
        miss_pct=100 * sum(v < hp for v in damages) / len(damages)
        if hp is not None
        else None,
    )


@lru_cache(maxsize=1)
def calibration():
    # BV1YRUdzXEWQ, LB3 #02, LB5 #01, LB6 #18. Different cards, classes and enemy attributes.
    # Full boards, Grand bond 10, Polar 10 + max Master boost (self), BG100, Lunch100.
    enkidu = dict(
        servant_id=300800,
        np_id=300802,
        level=120,
        np_level=5,
        oc=4,
        bonus_atk=6500,
        attack=1350,
        card=1700,
        power=1500,
        np_buff=1800,
        oberon=True,
        trait_hit=True,
        extra_multiplier=1200,
        flat=500,
    )
    tests = [
        (
            "LB3",
            6656804,
            {**enkidu, "enemy_class": "caster", "enemy_attribute": "human"},
        ),
        (
            "LB5",
            14792286,
            {**enkidu, "enemy_class": "archer", "enemy_attribute": "sky"},
        ),
        (
            "LB6",
            6388655,
            dict(
                servant_id=704700,
                np_id=704701,
                level=120,
                np_level=5,
                bonus_atk=6500,
                attack=1000,
                card=2200,
                power=2000,
                np_buff=1200,
                trait_hit=True,
                extra_multiplier=1400,
                enemy_class="saber",
                enemy_attribute="star",
            ),
        ),
    ]
    records = []
    for name, target, params in tests:
        value = _damage(**params)["minimum"]
        records.append(
            dict(
                anchor=name,
                target=target,
                computed=value,
                error=abs(value - target) / target,
            )
        )
    return tuple(records)


def damage_calibration() -> dict:
    """Check three published finale guide low rolls against the installed Atlas snapshot."""
    checks = calibration()
    return {
        "source": "BV1YRUdzXEWQ",
        "anchors": list(checks),
        "ok": all(r["error"] < 0.005 for r in checks),
    }


def np_damage(scenario: dict) -> dict:
    """One NP, 200 rolls. Required: servant_id,np_id,np_level,level,enemy_class,enemy_attribute. Buffs are per mille, including pre-effects. See docs/account.md."""
    if not damage_calibration()["ok"]:
        raise ValueError("calibration failed")
    try:
        return _damage(**scenario)
    except (TypeError, KeyError, IndexError) as e:
        raise ValueError(f"invalid or unsupported scenario: {e}") from e


def team(db, slots, casts, order, limit):
    if not 1 <= len(slots) <= 6 or len(casts) > 9 or len(order) > 3:
        raise ValueError("1..6 slots, one turn, up to 9 skills and 3 NPs")
    ids = []
    charges = []
    warnings = []
    friends = 0
    owned = set()
    cost = 0
    casts_used = set()
    if type(limit) is not int or limit < 0:
        raise ValueError("invalid team cost limit")
    for pos, slot in enumerate(slots, 1):
        sid = str(slot["id"])
        ids.append(sid)
        sv = servant(sid)
        charges.append(checked(slot["initial_np"], 0, 300, "initial_np"))
        friend = slot.get("support", False)
        if type(friend) is not bool:
            raise ValueError("support is boolean")
        if friend:
            friends += 1
        else:
            if sid in owned:
                raise ValueError(
                    "duplicate own servant; mark a borrowed copy as support"
                )
            owned.add(sid)
            if db is not None and not history(db, "servants", sid, slot.get("copy", "main"))["in_latest_scan"]:
                warnings.append(f"slot {pos}: not seen in last servant scan")
            ce = slot.get("ce_id")
            if db is not None and ce and not history(db, "equips", str(ce))["in_latest_scan"]:
                warnings.append(f"slot {pos}: CE not seen")
            if ce and "ce_cost" not in slot:
                raise ValueError("specify ce_cost when CE assigned")
            cost += sv["cost"] + checked(slot.get("ce_cost", 0), 0, 99, "ce_cost")
    if friends > 1:
        raise ValueError("only one support slot")
    if limit and cost > limit:
        warnings.append("team cost exceeds limit")
    front = min(3, len(slots))
    deltas = []
    for cast in casts:
        ix = checked(cast["slot"], 1, front, "slot") - 1
        sid = ids[ix]
        skillid = str(cast["skill_id"])
        skill = servant(sid)["skills"].get(skillid)
        if not skill or skill["slot"] not in (1, 2, 3):
            raise ValueError("skill_id not found in this servant's active skills")
        key = (ix, skill["slot"])
        if key in casts_used:
            raise ValueError("skill already used; cooldown resets not modelled")
        casts_used.add(key)
        lv = checked(cast["level"], 1, 10, "skill level")
        if sid == "304800" and skill["slot"] == 3:
            stage = checked(
                slots[ix].get("ascension_form"), 1, 3, "displayed ascension_form"
            )
            if (stage == 3) != (skillid == "888575"):
                raise ValueError(
                    "Melusine: form 1/2 transforms (888550); form 3 has no charge (888575)"
                )
        if sid == "505300" and skill["slot"] == 3:
            raise ValueError(
                "Aesc S3 initially locked; cannot assume available at start"
            )
        if db is not None and not slots[ix].get("support"):
            recorded = history(db, "servants", sid, slots[ix].get("copy", "main"))[
                "values"
            ].get("skills")
            if recorded and recorded[skill["slot"] - 1] not in (None, lv):
                warnings.append(f"slot {ix + 1}: skill level differs from record")
        targets = [eff["target"] for eff in skill["charges"]]
        if len(set(targets)) < len(targets):
            warnings.append(
                f"slot {ix + 1}: skill {skillid} sums multiple charges on the same "
                "target; verify activation conditions before relying on raw_charge"
            )
        for eff in skill["charges"]:
            target = eff["target"]
            if target == "self":
                indices = [ix]
            elif target == "ptAll":
                indices = range(front)
            elif target == "ptOne":
                indices = [checked(cast.get("target"), 1, front, "target") - 1]
            else:
                raise ValueError(f"unsupported target: {target}")
            if len(eff["values"]) < lv or eff["values"][lv - 1] is None:
                raise ValueError("unsupported NP effect")
            amount = eff["values"][lv - 1] / 100
            for i in indices:
                charges[i] += amount
                deltas.append([skillid, i + 1, amount])
    if len(set(order)) != len(order):
        raise ValueError("duplicate NP slot")
    under = [
        pos for pos in order if charges[checked(pos, 1, front, "np order") - 1] < 100
    ]
    return dict(
        source="conditional one-turn estimate: initial NP and learned skills supplied, only direct gainNp, no gauge caps, loss, restrictions or delayed effects",
        cost=cost,
        initial_to_final_gains=deltas,
        raw_charge=charges[:front],
        short_slots=under,
        warnings=warnings,
    )
