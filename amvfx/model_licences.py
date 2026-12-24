"""Shipped model licence manifest, generated from the catalog.

Research #17: every catalog model, its weights licence, its
commercial-use class (models_library.commercial_use) and whether it
is wired into the pipeline, in one shipped document
(docs/MODEL_LICENCES.md + docs/models_licences.json) instead of
knowledge scattered through catalog notes. Both files are GENERATED
from models_library.CATALOG -- regenerate with
``python -m amvfx model-licences --write``; tests fail when either
file is stale against the catalog.

The wired gate: a wired model must never be non-commercial or
unknown-licence, and a wired *restricted* model (commercially usable
only under conditions, e.g. CreativeML Open RAIL++-M) must carry an
explicit acknowledgement below naming the restriction. That keeps
the two long-wired Marigold models honest -- they are RAIL, not
permissive, and this manifest says so -- while any NEW restricted
model wired without a deliberate, reviewed acknowledgement fails
the gate, as does any non-commercial/unknown model wired at all.
Acknowledgements for models that are no longer wired+restricted
are stale and also fail, so the list cannot quietly rot.
"""
import json
import os

# Wired + restricted, deliberately: id -> why it stays wired and
# what the restriction means for a commercial user. Adding a model
# here is a reviewed decision, not a formality: the manifest prints
# this text next to the model.
RESTRICTED_WIRED_ACKNOWLEDGEMENTS = {
    "normals": "CreativeML Open RAIL++-M: commercial use is "
               "allowed, but the RAIL use restrictions travel "
               "with the weights (and outputs must not be used "
               "for the prohibited purposes the licence lists). "
               "Wired as the gpu-profile normal model since "
               "before this manifest; an Apache-2.0 normals "
               "replacement (Lotus Normal / TIPSv2 / Marigold V2 "
               "in the catalog) still needs a user-clip "
               "benchmark before it can displace it.",
    "iid": "CreativeML Open RAIL++-M: commercial use is allowed, "
           "but the RAIL use restrictions travel with the "
           "weights (and outputs must not be used for the "
           "prohibited purposes the licence lists). Wired as "
           "the gpu-profile basecolor/roughness/metallic model "
           "since before this manifest; no permissive "
           "replacement is benchmarked yet (Material Anything "
           "keeps an SD2.1 RAIL base, Marigold V2 has no "
           "roughness/metallic head; PRISM-Flux is an "
           "Apache-2.0 candidate with no published "
           "benchmark, and the Mike0021 PBR LoRA is an "
           "Apache-2.0 candidate whose author benchmark "
           "beats IID on metallic but not roughness - "
           "neither is benchmarked on a user clip yet).",
}

MANIFEST_MD = os.path.join("docs", "MODEL_LICENCES.md")
MANIFEST_JSON = os.path.join("docs", "models_licences.json")


def _catalog(catalog=None):
    if catalog is None:
        from . import models_library
        return models_library.CATALOG
    return catalog


def gate_violations(catalog=None, acknowledgements=None):
    """Wired-licence gate violations, [] when the catalog is clean.

    Fails (returns a named violation) when a wired model is
    non-commercial or unknown-licence, when a wired restricted
    model has no acknowledgement, or when an acknowledgement is
    stale (its model is missing, unwired, or no longer
    restricted)."""
    from . import models_library
    acks = (RESTRICTED_WIRED_ACKNOWLEDGEMENTS
            if acknowledgements is None else acknowledgements)
    violations = []
    seen_ack = set()
    for entry in _catalog(catalog):
        if not isinstance(entry, dict) or not entry.get("wired"):
            continue
        cls = models_library.commercial_use(entry)
        mid = str(entry.get("id") or "?")
        if cls in ("non-commercial", "unknown"):
            violations.append(
                f"wired model {mid!r} is {cls} "
                f"(licence {entry.get('license')!r}) -- a wired "
                f"model must be permissive, or restricted with "
                f"an explicit acknowledgement")
        elif cls == "restricted":
            if mid in acks and str(acks[mid]).strip():
                seen_ack.add(mid)
            else:
                violations.append(
                    f"wired model {mid!r} is restricted "
                    f"(licence {entry.get('license')!r}) with no "
                    f"acknowledgement in "
                    f"RESTRICTED_WIRED_ACKNOWLEDGEMENTS -- review "
                    f"the restriction and record it, or unwire "
                    f"the model")
    for mid in acks:
        if mid not in seen_ack:
            violations.append(
                f"stale restricted-wired acknowledgement for "
                f"{mid!r}: the model is missing, unwired or no "
                f"longer restricted -- remove the acknowledgement")
    return violations


def licence_manifest(catalog=None, acknowledgements=None):
    """The manifest dict generated from the catalog (deterministic:
    catalog order, no timestamps, so staleness is a plain diff)."""
    from . import models_library
    acks = (RESTRICTED_WIRED_ACKNOWLEDGEMENTS
            if acknowledgements is None else acknowledgements)
    models = []
    for entry in _catalog(catalog):
        if not isinstance(entry, dict):
            continue
        cls = models_library.commercial_use(entry)
        wired = bool(entry.get("wired"))
        row = {
            "id": str(entry.get("id") or ""),
            "name": str(entry.get("name") or ""),
            "pass": str(entry.get("pass") or ""),
            "repo": str(entry.get("repo") or ""),
            "profile": str(entry.get("profile") or ""),
            "license": str(entry.get("license") or ""),
            "commercial_class": cls,
            "wired": wired,
            "wired_state": ("wired" if wired
                            else "discoverable (not wired)"),
        }
        if wired and cls == "restricted" and row["id"] in acks:
            row["restricted_acknowledgement"] = str(acks[row["id"]])
        models.append(row)
    violations = gate_violations(catalog, acks)
    counts = {}
    for row in models:
        counts[row["commercial_class"]] = \
            counts.get(row["commercial_class"], 0) + 1
    return {
        "schema": 1,
        "generated_from": "amvfx.models_library.CATALOG",
        "regenerate": "python -m amvfx model-licences --write",
        "commercial_classes": {
            "yes": "permissive weights licence",
            "restricted": "commercially usable only under the "
                          "licence's conditions (e.g. Open RAIL "
                          "use restrictions)",
            "non-commercial": "weights must not be used "
                              "commercially",
            "unknown": "no licence stated -- silence is not "
                       "permission",
        },
        "summary": {
            "models": len(models),
            "wired": sum(1 for r in models if r["wired"]),
            "by_commercial_class": dict(sorted(counts.items())),
        },
        "wired_gate": {
            "rule": "a wired model must be permissive, or "
                    "restricted with an explicit acknowledgement "
                    "in amvfx/model_licences.py; wired "
                    "non-commercial or unknown-licence models "
                    "always fail",
            "ok": not violations,
            "violations": violations,
        },
        "models": models,
    }


def render_markdown(manifest=None):
    manifest = manifest or licence_manifest()

    def cell(text):
        return (str(text).replace("|", "\\|")
                .replace("\r", " ").replace("\n", " "))

    lines = [
        "# AMVFX model licences",
        "",
        "Generated from `amvfx.models_library.CATALOG` -- do not "
        "edit by hand.",
        "Regenerate with `python -m amvfx model-licences --write`. "
        "Tests fail when",
        "this file (or `docs/models_licences.json`) is stale "
        "against the catalog,",
        "or when a wired model is non-commercial, "
        "unknown-licence, or restricted",
        "without an explicit acknowledgement.",
        "",
        "Commercial classes: `yes` = permissive weights licence; "
        "`restricted` =",
        "commercially usable only under the licence's conditions "
        "(e.g. Open RAIL",
        "use restrictions); `non-commercial` = weights must not "
        "be used",
        "commercially; `unknown` = no licence stated (silence is "
        "not permission).",
        "The licence named is the *weights* licence, not the "
        "code licence.",
        "",
        f"Models: {manifest['summary']['models']} "
        f"({manifest['summary']['wired']} wired). "
        f"Wired gate: "
        f"{'OK' if manifest['wired_gate']['ok'] else 'VIOLATED'}"
        + ("" if manifest["wired_gate"]["ok"] else
           " -- " + "; ".join(manifest["wired_gate"]["violations"])),
        "",
        "| Model | Pass | Repo | Profile | Licence (weights) | "
        "Commercial class | Wired |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in manifest["models"]:
        lines.append(
            f"| {cell(row['name'])} (`{cell(row['id'])}`) "
            f"| {cell(row['pass'])} | `{cell(row['repo'])}` "
            f"| {cell(row['profile'])} | {cell(row['license'])} "
            f"| {cell(row['commercial_class'])} "
            f"| {cell(row['wired_state'])} |")
    acked = [r for r in manifest["models"]
             if r.get("restricted_acknowledgement")]
    if acked:
        lines += ["", "## Wired restricted models "
                      "(acknowledged)", ""]
        for row in acked:
            lines.append(
                f"- **{cell(row['name'])}** (`{cell(row['id'])}`, "
                f"{cell(row['license'])}): "
                f"{row['restricted_acknowledgement']}")
    lines.append("")
    return "\n".join(lines)


def render_json(manifest=None):
    manifest = manifest or licence_manifest()
    return json.dumps(manifest, indent=2) + "\n"


def app_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write_manifest(root=None):
    """Regenerate both shipped files under root (default: the app
    folder). Returns the two paths written."""
    root = root or app_root()
    manifest = licence_manifest()
    written = []
    for rel, text in ((MANIFEST_MD, render_markdown(manifest)),
                      (MANIFEST_JSON, render_json(manifest))):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.append(path)
    return written


def stale_files(root=None):
    """Shipped manifest files whose contents differ from a fresh
    generation (missing counts as stale). [] = up to date."""
    root = root or app_root()
    manifest = licence_manifest()
    stale = []
    for rel, text in ((MANIFEST_MD, render_markdown(manifest)),
                      (MANIFEST_JSON, render_json(manifest))):
        try:
            with open(os.path.join(root, rel),
                      encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = None
        if current != text:
            stale.append(rel)
    return stale
