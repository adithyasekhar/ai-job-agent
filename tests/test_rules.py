"""Labelling rules: sponsorship, experience level, seniority, relevance, and the keyword fit score."""
import pytest

from jobagent import ai, rules


# ------------------------------------------------------------------ sponsorship
@pytest.mark.parametrize("desc, label", [
    ("We are unable to sponsor visas for this role.", "No"),
    ("Candidates must be a U.S. citizen.", "No"),
    ("An active secret clearance is required.", "No"),
    ("Visa sponsorship is available on a case-by-case basis.", "Maybe"),
    ("H-1B transfers accepted.", "Maybe"),
    ("Visa sponsorship is available.", "Yes"),
    ("We are happy to sponsor qualified candidates.", "Yes"),
    ("Please state your H-1B status when applying.", "Check posting"),
    ("Build models with PyTorch.", "Not mentioned"),
])
def test_sponsorship_label(desc, label):
    assert rules.sponsorship(desc)[0] == label


def test_explicit_no_wins_over_yes():
    desc = "Visa sponsorship is available for some teams. This role: must be a U.S. citizen."
    assert rules.sponsorship(desc)[0] == "No"


def test_sponsorship_evidence_quotes_the_posting():
    label, evidence = rules.sponsorship("Great team. We are unable to sponsor visas. Apply today.")
    assert label == "No" and "unable to sponsor" in evidence
    assert rules.sponsorship("Nothing relevant here.") == ("Not mentioned", "")


# ------------------------------------------------------------------ experience level
@pytest.mark.parametrize("title, level_field, desc, expected", [
    ("Machine Learning Intern", "", "", ("Internship", None)),
    ("Data Scientist", "Internship", "", ("Internship", None)),
    ("AI Engineer I", "", "", ("Entry", None)),
    ("Software Engineer 2", "", "", ("Entry", None)),
    ("Software Engineer 3", "", "", ("Intermediate", None)),
    ("Software Engineer 4", "", "", ("Experienced", None)),
    ("Data Scientist II", "", "", ("Intermediate", None)),
    ("Machine Learning Engineer", "", "2+ years of experience with ML.", ("Entry", 2)),
    ("Machine Learning Engineer", "", "4+ years of experience required.", ("Intermediate", 4)),
    ("Machine Learning Engineer", "", "7+ years of experience required.", ("Experienced", 7)),
    # a "junior" title asking for 5 years is not entry level: the posting's own number wins
    ("Junior ML Engineer", "", "5+ years of experience in software.", ("Intermediate", 5)),
    ("Junior ML Engineer", "", "1+ years of experience.", ("Entry", 1)),
    ("Machine Learning Engineer", "Entry level", "", ("Entry", None)),
    ("Machine Learning Engineer", "", "", ("Not stated", None)),
])
def test_experience_level(title, level_field, desc, expected):
    assert rules.experience_level(title, level_field, desc) == expected


def test_years_required_takes_the_smallest_number():
    assert rules.years_required("3+ years of Python experience, or 5 years of industry work") == 3
    assert rules.years_required("No experience needed") is None


# ------------------------------------------------------------------ seniority and relevance
@pytest.mark.parametrize("title, senior", [
    ("Senior AI Engineer", True), ("Sr. ML Engineer", True), ("Staff Data Scientist", True),
    ("ML Engineer III", True), ("Engineering Manager, AI", True),
    ("Machine Learning Engineer II", False), ("AI Engineer", False), ("Associate Data Scientist", False),
])
def test_is_senior(title, senior):
    assert rules.is_senior(title) is senior


def test_relevance_from_title_or_description():
    assert rules.is_relevant("Machine Learning Engineer", "")
    assert rules.is_relevant("Software Engineer", "We use PyTorch, transformers and RAG over LLMs.")
    assert not rules.is_relevant("Software Engineer", "We use PyTorch.")  # fewer than 3 AI terms
    assert not rules.is_relevant("Staff Accountant", "")


def test_configure_widens_relevance_to_profile_titles():
    assert not rules.is_relevant("Analytics Engineer", "")
    rules.configure(extra_titles=["analytics engineer"])
    assert rules.is_relevant("Analytics Engineer", "")
    assert not rules.wanted_title("Senior Analytics Engineer")


# ------------------------------------------------------------------ keyword fit (used when no AI is available)
def _job(title, sponsorship=""):
    return {"title": title, "sponsorship": sponsorship}


def test_keyword_score_counts_profile_skills_and_ignores_gaps(profile):
    out = ai.keyword_score(_job("Machine Learning Engineer"),
                           "Python, PyTorch, SQL and Kubernetes.", needs_sponsorship=False, profile=profile)
    assert "Python" in out["fit_reason"] and "PyTorch" in out["fit_reason"]
    assert "missing: Kubernetes" in out["fit_reason"]   # listed under Gaps, so it is not a skill the person has
    # 4 + 3 known * 0.8 - 1 missing * 0.6 + 0.5 AI title = 6.3
    assert out["fit"] == 6


def test_keyword_score_more_matching_skills_scores_higher(profile):
    strong = ai.keyword_score(_job("ML Engineer"), "Python, PyTorch, SQL, scikit-learn, RAG", False, profile)
    weak = ai.keyword_score(_job("ML Engineer"), "Spark, Kubernetes, Snowflake, Tableau, Airflow", False, profile)
    assert strong["fit"] > weak["fit"]


def test_keyword_score_never_claims_9_or_10(profile):
    desc = "Python SQL PyTorch scikit-learn RAG Python"
    assert ai.keyword_score(_job("AI Engineer"), desc, False, profile)["fit"] <= 8


def test_keyword_score_hard_requirements_lower_fit(profile):
    base = ai.keyword_score(_job("ML Engineer"), "Python, PyTorch", False, profile)["fit"]
    hard = ai.keyword_score(_job("ML Engineer"), "Python, PyTorch. PhD and 10+ years required.", False, profile)["fit"]
    assert hard < base


def test_keyword_score_caps_fit_when_posting_rules_out_sponsorship(profile):
    desc = "Python, PyTorch, SQL, scikit-learn, RAG"
    needs = ai.keyword_score(_job("ML Engineer", sponsorship="No"), desc, True, profile)["fit"]
    doesnt = ai.keyword_score(_job("ML Engineer", sponsorship="No"), desc, False, profile)["fit"]
    assert needs <= 4 < doesnt
