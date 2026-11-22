"""Text match between each model output and the manuscripts.
The free text of an output (specialist and chief sections) is compared with the blinded text of every sampled
manuscript (TF-IDF on one- and two-word terms, cosine similarity). An output is flagged when the manuscript it is
filed under is not the most similar one. Input: revision/data/output_text_match.csv (rewritten from
corpus/normalized/ when present). Output: results/output_text_match.csv
"""

import json

import numpy as np
import pandas as pd

from common import DATA, LABEL, MODELS, RAW, ROOT, analytic_sample, kappa, load_runs, save, tracker

NORM = ROOT / "corpus" / "normalized"
MATCH_CSV = DATA / "output_text_match.csv"


def _strings(obj, out):
    if isinstance(obj, dict):
        for v in obj.values():
            _strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _strings(v, out)
    elif isinstance(obj, str) and len(obj) > 25:
        out.append(obj)


def output_text(path) -> str:
    r = json.loads(path.read_text())
    out = []
    _strings({k: r.get(k) for k in ("specialist_scores", "chief_reviewer")}, out)
    return " ".join(out)


def build_match_table() -> pd.DataFrame:
    from sklearn.feature_extraction.text import TfidfVectorizer

    ids = [p for p in tracker().index if (NORM / f"{p}.md").exists()]
    vec = TfidfVectorizer(ngram_range=(1, 2), max_df=0.5, sublinear_tf=True,
                          token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9\-]{2,}\b")
    X = vec.fit_transform([(NORM / f"{p}.md").read_text() for p in ids])
    pos = {p: i for i, p in enumerate(ids)}
    rows = []
    for model in MODELS:
        for pmcid in analytic_sample().pmcid:
            for path in sorted((RAW / model / pmcid).glob("run_*.json")):
                try:
                    text = output_text(path)
                except json.JSONDecodeError:
                    continue
                s = (X @ vec.transform([text]).T).toarray().ravel()
                order = np.argsort(-s, kind="stable")
                rows.append({
                    "model": model, "run": int(path.stem.split("_")[1]), "pmcid": pmcid,
                    "similarity_own": round(float(s[pos[pmcid]]), 4),
                    "rank_own": int(np.where(order == pos[pmcid])[0][0]) + 1,
                    "most_similar_pmcid": ids[order[0]],
                    "similarity_most_similar": round(float(s[order[0]]), 4),
                })
    return pd.DataFrame(rows).sort_values(["model", "run", "pmcid"]).reset_index(drop=True)


def main():
    if NORM.exists():
        build_match_table().to_csv(MATCH_CSV, index=False)
    match = pd.read_csv(MATCH_CSV)
    runs = load_runs().merge(analytic_sample()[["pmcid", "tier"]], on="pmcid")
    runs = runs.dropna(subset=["pred_tier"]).merge(match, on=["model", "run", "pmcid"], how="left")
    runs["flagged"] = runs.rank_own > 1
    rows = []
    for model in MODELS:
        for run, d in runs[runs.model == model].groupby("run"):
            kept = d[~d.flagged]
            rows.append({
                "model": LABEL[model], "run": run, "n_valid": len(d), "n_flagged": int(d.flagged.sum()),
                "kappa_all": kappa(d.tier, d.pred_tier),
                "kappa_without_flagged": kappa(kept.tier, kept.pred_tier),
                "mean_signed_difference_all": float((d.pred_tier - d.tier).mean()),
                "mean_signed_difference_without_flagged": float((kept.pred_tier - kept.tier).mean()),
            })
    out = pd.DataFrame(rows)
    save(out, "output_text_match.csv")
    print(out.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
