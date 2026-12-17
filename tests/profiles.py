"""Write small profiles for tests, with generated (fictional) resume PDFs."""

from __future__ import annotations

from pathlib import Path

import yaml


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text pdfplumber can read."""

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = "BT /F1 11 Tf 14 TL 72 740 Td " + " ".join(f"({esc(line)}) '" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(body.encode('latin-1'))} >>\nstream\n{body}\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def write_profile(folder: Path, *, search: dict, resumes: list[dict], companies: dict | None = None,
                  resume_text: dict[str, list[str]] | None = None, **resumes_extra) -> Path:
    """Write a profile folder. Each resume's file is generated from resume_text."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "resumes").mkdir(exist_ok=True)
    (folder / "search.yaml").write_text(yaml.safe_dump(search, allow_unicode=True), encoding="utf-8")
    if companies is not None:
        (folder / "companies.yaml").write_text(yaml.safe_dump(companies, allow_unicode=True), encoding="utf-8")
    for r in resumes:
        lines = (resume_text or {}).get(r["name"], [f"Resume of a fictional person: {r['name']}"])
        target = folder / r["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(make_pdf(lines))
    (folder / "resumes.yaml").write_text(
        yaml.safe_dump({"resumes": resumes, **resumes_extra}, allow_unicode=True), encoding="utf-8"
    )
    return folder


# A nurse looking for work in Germany, with one resume whose name has a space,
# an accent and an apostrophe. Fictional.
NURSE_RESUME = "Pflege Lebenslauf (Ännchen's CV)"
NURSE_SEARCH = {
    "search_words": ["Pflegefachkraft", "Registered Nurse"],
    "location": "Berlin, Germany",
    "indeed_country": "Germany",
    "job_sites": ["indeed"],
    "countries": ["DE"],
    "candidate_summary": "a registered nurse with three years on a surgical ward",
    "jobs_i_want": ["Nursing roles on hospital wards or in clinics"],
    "jobs_i_do_not_want": ["Office, sales and software roles"],
    "field": "nursing",
    "skip_titles": [
        {"words": ["software engineer", "sales", "accountant"], "reason": "not a nursing job"},
        {"words": ["head of", "director"], "unless_title_has": ["nursing"], "reason": "too senior"},
    ],
    "no_description": {"words": ["nurse", "nursing", "pflege*", "care"],
                       "reason": "no description and not a nursing title"},
    "languages_i_speak": ["English", "German"],
    "skip_jobs_needing_a_licence": False,
    "skills": ["patient care", "wound care", "triage", "medication administration"],
    "max_jobs_to_model_per_run": 5,
}


# A profile with title rules for AI and data jobs, used to test the rule
# engine with patterns and "unless" rules. Fictional.
AI_DATA_SEARCH = {
    "search_words": ["AI Engineer", "Data Scientist"],
    "location": "United States",
    "countries": [],
    "preferred_countries": ["US", "AE", "SA", "QA", "BH", "KW", "OM"],
    "preferred_regions": ["MIDDLE_EAST"],
    "skip_titles": [
        {"pattern": r"\b(qa|quality assurance|test engineer|tester)\b", "reason": "QA/test role"},
        {"pattern": r"\b(recruiter|talent acquisition|hr|people ops)\b", "reason": "recruiting/HR role"},
        {"pattern": r"\b(bdr|sdr|account executive|sales(?!.*engineer)|sales rep)\b", "reason": "pure sales role"},
        {"pattern": r"\b(help ?desk|it support|(?<!neural )network engineer)\b", "reason": "IT/support role"},
        {"pattern": r"\b(software engineer(ing)?|sde|backend engineer(ing)?|full[- ]?stack)\b",
         "unless_pattern": r"\b(ai|ml|machine learning|data|analytics)\b",
         "reason": "software engineering role"},
        {"words": ["devops", "sre", "site reliability", "infrastructure"],
         "unless_title_has": ["ai", "ml", "machine learning", "data", "mlops", "model"],
         "reason": "infra/devops role"},
    ],
    "no_description": {
        "pattern": r"\b(ai|ml|machine learning|data scientist|data|analytics|llm)\b",
        "reason": "no description and title not clearly AI/data",
    },
    "skip_jobs_needing_a_licence": True,
    "max_jobs_to_model_per_run": "unlimited",
}
AI_DATA_RESUMES = [
    {"name": "AI_Architect", "file": "resumes/AI_Architect.pdf", "description": "Designs AI systems",
     "target_roles": ["AI Architect", "ML Engineer"]},
    {"name": "AI_Consultant", "file": "resumes/AI_Consultant.pdf", "description": "Advises on AI",
     "target_roles": ["AI Consultant"]},
    {"name": "Analytics_Manager", "file": "resumes/Analytics_Manager.pdf", "description": "Leads analytics",
     "target_roles": ["Analytics Manager", "Data Scientist"]},
    {"name": "AI_Product_Manager", "file": "resumes/AI_Product_Manager.pdf", "description": "AI products",
     "target_roles": ["AI Product Manager"]},
    {"name": "Technical_Project_Manager", "file": "resumes/Technical_Project_Manager.pdf",
     "description": "Runs programs", "target_roles": ["Technical Program Manager"]},
]
AI_DATA_EXTRA = {
    "one_per_company_groups": [["AI_Architect", "AI_Consultant"],
                               ["AI_Product_Manager", "Technical_Project_Manager"]],
    "retired_resumes": ["AI_Engineer", "General"],
}
