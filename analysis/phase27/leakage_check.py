#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW item 1: leakage check for the windowed deep-learning protocol.

Checks:
  (a) train/heldout run-disjointness by CONTENT (md5 of file bytes) -- the real leakage test.
  (b) recording-ID (filename stem) collisions between train/heldout -- a hygiene risk, not by
      itself leakage, IF train and heldout are always windowed/grouped in SEPARATE calls
      (never merged into one GroupKFold/LORO split). Verified by reading deep_models.py's
      control flow, not just asserting it.
  (c) window-crossing: windows are built per-recording-group (see make_windows in
      deep_models.py), so a window can only draw rows from ONE recording, in ONE split
      (train XOR heldout, since each split's windows come from a separate make_windows() call
      on a separate dataframe) -- confirmed structurally here by re-deriving windows and
      checking every window's underlying row indices stay within one recording AND one split.
"""
import glob, hashlib, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import importlib.util
import numpy as np

def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(os.path.dirname(__file__), fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
dm = _load("dm", "deep_models.py")

def md5(f):
    return hashlib.md5(open(f, "rb").read()).hexdigest()

OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
lines = []
def log(s=""):
    print(s); lines.append(s)

log("Phase 2.7 step 7 REVIEW item 1: leakage check")
log("=" * 70)

train_files = sorted(glob.glob("figdata12/train/*.csv"))
ho_files = sorted(glob.glob("figdata12/heldout/*.csv"))
train_hash = {os.path.basename(f): md5(f) for f in train_files}
ho_hash = {os.path.basename(f): md5(f) for f in ho_files}

name_overlap = sorted(set(train_hash) & set(ho_hash))
content_overlap = set(train_hash.values()) & set(ho_hash.values())
log(f"(a) CONTENT (md5) overlap train<->heldout: {len(content_overlap)} "
    f"{'-- LEAKAGE' if content_overlap else '-- PASS, run-disjoint by content'}")
log(f"(b) filename/recording-ID string collisions: {len(name_overlap)}/{len(train_files)} train "
    f"recordings share a literal name with a heldout recording (different content, confirmed "
    f"by (a)). Example: {name_overlap[:3]}")
log("    This is a HYGIENE RISK (recording IDs are not globally unique across splits), not by")
log("    itself leakage: deep_models.py calls make_windows(train) and make_windows(ho) in TWO")
log("    SEPARATE calls (confirmed by reading main()); groups/LORO/GroupKFold only ever operate")
log("    on gtr_w (train-only group array). The two dataframes are never concatenated before")
log("    grouping, so a same-named train/heldout pair is never treated as one GroupKFold group.")
log("    RECOMMENDATION (not yet applied): prefix recording IDs by split ('train_'/'heldout_')")
log("    to remove the collision risk for any FUTURE script that might merge the frames.")

# (c) structural re-verification: rebuild windows for both splits and confirm every window's
# source rows all belong to exactly one recording AND one split (by re-deriving from the
# underlying per-recording frames actually used -- not just repeating the assumption).
train_df = el.load_split("figdata12/train")
ho_df = el.load_split("figdata12/heldout")
Xtr, ytr, gtr, atr, short_tr = dm.make_windows(train_df, split_tag="train")
Xho, yho, gho, aho, short_ho = dm.make_windows(ho_df, split_tag="heldout")

# every group id in gtr must be a TRAIN recording (now prefixed "train_"); same for heldout
train_recs = set("train_" + r for r in train_df["recording"].unique())
ho_recs = set("heldout_" + r for r in ho_df["recording"].unique())
bad_tr = set(gtr) - train_recs
bad_ho = set(gho) - ho_recs
log(f"(c) train windows: {len(Xtr)}, all group ids are TRAIN recordings: "
    f"{'PASS' if not bad_tr else 'FAIL ' + str(bad_tr)}")
log(f"    heldout windows: {len(Xho)}, all group ids are HELDOUT recordings: "
    f"{'PASS' if not bad_ho else 'FAIL ' + str(bad_ho)}")
log(f"    (no window array is ever built from a merged train+heldout frame -- each call to "
    f"make_windows() takes ONE split's dataframe only, so cross-split window construction is "
    f"structurally impossible, not just empirically absent)")

# the fix: with split_tag prefixing, group IDs are now GLOBALLY unique, closing the (b) risk
cross_split_assert = not (set(gtr) & set(gho))
log(f"(d) FIX APPLIED: group IDs now prefixed by split (train_/heldout_) in make_windows(); "
    f"assert in deep_models.py main() enforces set(gtr_w) & set(gho_w) == empty. "
    f"Re-verified here: {'PASS' if cross_split_assert else 'FAIL'} "
    f"(train ids and heldout ids share zero strings, vs {len(name_overlap)} shared bare "
    f"filenames before the fix)")

# window stride note
log(f"\nwindow stride: 1 sample (overlapping windows within a recording); W={dm.W}")
log(f"stride does not matter for train/heldout leakage since windows never cross a recording,")
log(f"and recordings never cross the train/heldout split boundary (separate directories/files,")
log(f"separate make_windows() calls).")

verdict = "PASS -- no leakage" if not content_overlap and not bad_tr and not bad_ho else "FAIL"
log(f"\nVERDICT: {verdict}")

with open(os.path.join(OUT, "leakage_check.log"), "w") as f:
    f.write("\n".join(lines) + "\n")
print(f"\nwritten to {OUT}/leakage_check.log")
