"""Prefilter (dedupe, seniority, relevance, labels) and the scored pipeline into the tracker."""
from jobagent import ai, match


def by_id(jobs):
    return {j["id"]: j for j in jobs}


# ------------------------------------------------------------------ dedupe and filtering
def test_prefilter_drops_duplicates_senior_and_irrelevant(store, raw_jobs):
    new, dropped = store.prefilter(raw_jobs)
    assert set(by_id(new)) == {"1001", "1005", "1006", "1007", "1008"}
    # 1002 is the same title + company as 1001 (company case differs) under a new id
    assert dropped == {"seen": 1, "senior": 1, "not_relevant": 1}


def test_prefilter_remembers_seen_jobs_between_runs(store, raw_jobs):
    first, _ = store.prefilter(raw_jobs)
    store.add_jobs(first, {})                         # a run adds every new job to the tracker
    new, dropped = store.prefilter(raw_jobs)          # the next 30-minute run sees the same postings
    assert new == []
    assert dropped["seen"] == len(raw_jobs)


def test_prefilter_skips_jobs_already_in_the_tracker(store, raw_jobs):
    new, _ = store.prefilter(raw_jobs[:1])
    store.add_jobs(new, {})
    store.save(store.seen_file, [])                   # even if seen_ids.json is lost
    repost = dict(raw_jobs[0], id="9999")             # same title + company, new id
    assert store.prefilter([repost])[0] == []


def test_prefilter_ignores_items_without_id(store, raw_jobs):
    assert store.prefilter([dict(raw_jobs[0], id="")])[0] == []


# ------------------------------------------------------------------ labels attached to each new job
def test_prefilter_labels(store, raw_jobs):
    jobs = by_id(store.prefilter(raw_jobs)[0])
    assert jobs["1001"]["hint_sponsorship"] == "No"
    assert jobs["1001"]["exp_level"] == "Entry" and jobs["1001"]["years"] == 2
    assert jobs["1001"]["hint_work_setup"] == "Remote"
    assert jobs["1001"]["url"] == "https://example.com/jobs/1001"   # tracking query string removed
    assert jobs["1005"]["hint_sponsorship"] == "Yes"
    assert jobs["1005"]["opt"] == "Welcome"
    assert jobs["1005"]["exp_level"] == "Entry"
    assert jobs["1005"]["hint_work_setup"] == "On-site"
    assert jobs["1006"]["hint_sponsorship"] == "Maybe"
    assert jobs["1006"]["exp_level"] == "Intermediate"
    assert jobs["1006"]["hint_work_setup"] == "Hybrid"
    assert jobs["1007"]["exp_level"] == "Intermediate"              # "Junior" title, 5+ years asked
    assert jobs["1008"]["exp_level"] == "Internship"


# ------------------------------------------------------------------ scored pipeline
def test_ai_judgment_overrides_keyword_hints(store, raw_jobs):
    new, _ = store.prefilter(raw_jobs)
    store.add_jobs(new, {"1001": {"fit": 9, "fit_reason": "strong", "sponsorship": "Maybe",
                                  "sponsorship_evidence": "q", "work_setup": "Hybrid"}})
    jobs = by_id(store.jobs())
    assert jobs["1001"]["fit"] == 9
    assert jobs["1001"]["sponsorship"] == "Maybe"           # AI read beats the regex hint
    assert jobs["1001"]["work_setup"] == "Hybrid"
    assert jobs["1005"]["fit"] is None and jobs["1005"]["fit_reason"] == "Not scored yet"
    assert jobs["1005"]["sponsorship"] == "Yes"             # unscored: the hint stays


def test_add_jobs_does_not_duplicate(store, raw_jobs):
    new, _ = store.prefilter(raw_jobs)
    store.add_jobs(new, {})
    assert store.add_jobs(new, {}) == []
    assert len(store.jobs()) == len(new)


def test_pipeline_ranks_best_fit_first(store, raw_jobs, profile):
    """prefilter -> keyword fit (no AI) -> semantic % -> blended match %, as a run without an AI key does."""
    new, _ = store.prefilter(raw_jobs)
    judgments = {}
    for j in new:
        j2 = dict(j, sponsorship=j["hint_sponsorship"])
        judgments[j["id"]] = ai.keyword_score(j2, j["description"], needs_sponsorship=False, profile=profile)
    store.add_jobs(new, judgments)
    store.set_semantic({"1001": 80, "1005": 70, "1006": 10, "1007": 40, "1008": 50})

    jobs = store.jobs()
    for r in jobs:
        assert r["match"] == match.blended(r["fit"], r["semantic"])
    ranked = [r["id"] for r in sorted(jobs, key=lambda r: r["match"], reverse=True)]
    assert ranked[0] in ("1001", "1005")      # Python / PyTorch / SQL / RAG jobs the profile covers
    assert ranked[-1] == "1006"               # Spark / Kubernetes / Snowflake / Tableau: mostly gaps


def test_semantic_without_fit_still_produces_a_match(store, raw_jobs):
    new, _ = store.prefilter(raw_jobs)
    store.add_jobs(new, {})
    store.set_semantic({"1001": 64})
    jobs = by_id(store.jobs())
    assert jobs["1001"]["match"] == 64
    assert jobs["1005"]["match"] is None      # neither score yet
