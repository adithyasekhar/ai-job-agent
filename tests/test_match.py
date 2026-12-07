"""Meaning-based scoring (match.py) and the blended match %.

Ollama is never called: match._embed is replaced by a fake that returns unit vectors with a chosen cosine
similarity to the profile, so the mapping from similarity to 0-100 can be checked exactly.
"""
import numpy as np
import pytest

from jobagent import match

DIM = 768


def unit(cos):
    v = np.zeros(DIM, dtype=np.float32)
    v[0], v[1] = cos, np.sqrt(1 - cos * cos)
    return v


class FakeEmbedder:
    """Profile text -> e0; a job text -> the cosine set for the first title key found in it."""

    def __init__(self, cos_by_key):
        self.cos_by_key = cos_by_key
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        out = []
        for t in texts:
            if t.startswith(match.Q):
                out.append(unit(1.0))
            else:
                key = next(k for k in self.cos_by_key if k in t)
                out.append(unit(self.cos_by_key[key]))
        return np.vstack(out)


def job(jid, title):
    return {"id": jid, "title": title, "company": "Co", "location": "", "level": "", "type": ""}


@pytest.fixture
def fake(monkeypatch):
    f = FakeEmbedder({"Top": 0.67, "Mid": 0.60, "Floor": 0.50, "Above": 0.90, "Below": 0.20})
    monkeypatch.setattr(match, "_embed", f)
    return f


JOBS = [job("a", "Top"), job("b", "Mid"), job("c", "Floor"), job("d", "Above"), job("e", "Below")]


# ------------------------------------------------------------------ similarity -> 0-100
def test_similarity_maps_onto_calibrated_range(store, profile, fake):
    m = match.Matcher(store)
    m.ensure_jobs(JOBS, {})
    s = m.scores(profile)
    assert s["a"] == 100          # HIGH (0.67) -> 100
    assert s["c"] == 0            # LOW (0.50) -> 0
    assert s["b"] == round((0.60 - match.LOW) / (match.HIGH - match.LOW) * 100)  # 59, linear in between
    assert s["d"] == 100 and s["e"] == 0  # clipped at both ends


def test_scores_rank_by_similarity(store, profile, fake):
    m = match.Matcher(store)
    m.ensure_jobs(JOBS, {})
    s = m.scores(profile)
    assert sorted(s, key=s.get, reverse=True)[:2] in (["a", "d"], ["d", "a"])
    assert s["a"] > s["b"] > s["c"]


def test_scores_can_be_limited_to_ids(store, profile, fake):
    m = match.Matcher(store)
    m.ensure_jobs(JOBS, {})
    assert set(m.scores(profile, ids=["b", "zzz"])) == {"b"}


def test_no_jobs_embedded_gives_empty_scores(store, profile, fake):
    assert match.Matcher(store).scores(profile) == {}


# ------------------------------------------------------------------ embedding cache
def test_each_job_is_embedded_once_and_cache_survives_restart(store, profile, fake):
    m = match.Matcher(store)
    assert m.ensure_jobs(JOBS[:2], {}) == 2
    assert m.ensure_jobs(JOBS[:3], {}) == 1          # only the new one
    reloaded = match.Matcher(store)                   # a new process reads runs/embeddings.npz
    assert reloaded.ensure_jobs(JOBS[:3], {}) == 0
    job_calls = [c for c in fake.calls if not c[0].startswith(match.Q)]
    assert [len(c) for c in job_calls] == [2, 1]


def test_profile_is_reembedded_only_when_it_changes(store, profile, fake):
    m = match.Matcher(store)
    m.ensure_jobs(JOBS[:1], {})
    m.scores(profile)
    m.scores(profile)
    match.Matcher(store).scores(profile)              # same profile after restart: cached
    match.Matcher(store).scores(profile + "\n- Docker")
    profile_calls = [c for c in fake.calls if c[0].startswith(match.Q)]
    assert len(profile_calls) == 2


def test_job_description_is_part_of_the_embedded_text(store, fake):
    m = match.Matcher(store)
    m.ensure_jobs([job("a", "Top")], {"a": "builds RAG pipelines"})
    assert "builds RAG pipelines" in fake.calls[0][0]
    assert fake.calls[0][0].startswith(match.D)


# ------------------------------------------------------------------ what gets embedded for the profile
def test_profile_text_uses_resume_only(profile):
    text = match.profile_text(profile)
    assert text.startswith("## Resume summary")
    assert "PyTorch" in text
    assert "Target:" not in text          # preferences would make every AI job look like a match
    assert "Kubernetes" not in text       # the gaps section lists skills the person does NOT have


def test_profile_text_without_headings_falls_back_to_whole_text():
    assert match.profile_text("Python and SQL") == "Python and SQL"


# ------------------------------------------------------------------ blended match %
@pytest.mark.parametrize("fit, semantic, expected", [
    (8, 60, 73),          # 0.65 * 80 + 0.35 * 60
    ("8", 60, 73),        # fit can arrive as a string from the tracker
    (10, 100, 100),
    (2, 0, 13),
    (7, None, 70),        # no embedding model: AI fit alone
    (None, 55, 55),       # not AI-scored yet: semantic alone
    ("", 55, 55),
    (None, None, None),
])
def test_blended(fit, semantic, expected):
    assert match.blended(fit, semantic) == expected


def test_ai_fit_outweighs_semantic():
    assert match.blended(9, 20) > match.blended(3, 90)


def test_corrupt_cache_file_starts_fresh(store, profile, fake):
    with open(match.Matcher(store).path, "wb") as f:
        f.write(b"not a numpy file")
    m = match.Matcher(store)
    assert m.ids == []
    assert m.ensure_jobs(JOBS[:1], {}) == 1 and m.scores(profile) == {"a": 100}
