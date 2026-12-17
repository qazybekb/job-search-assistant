import re
import xml.etree.ElementTree as ET

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get


def scrape_personio(entry: dict, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    slug = entry["slug"]
    domain = entry["domain"]
    url = f"https://{slug}.jobs.{domain}/xml?language=en"
    raw_jobs = []
    try:
        resp = http_get(url)
        if resp.status_code != 200:
            raise BoardError(f"Personio {slug}: HTTP {resp.status_code}")
        root = ET.fromstring(resp.text)
        for pos in root.iter("position"):
            name_el = pos.find("name")
            title = name_el.text if name_el is not None and name_el.text else ""
            pid_el = pos.find("id")
            pid = pid_el.text if pid_el is not None and pid_el.text else ""
            office_el = pos.find("office")
            office = office_el.text if office_el is not None and office_el.text else ""
            desc_parts = []
            descs_el = pos.find("jobDescriptions")
            if descs_el is not None:
                for jd in descs_el.iter("jobDescription"):
                    val_el = jd.find("value")
                    if val_el is not None and val_el.text:
                        plain = re.sub(r"<[^>]+>", " ", val_el.text)
                        plain = re.sub(r"\s+", " ", plain).strip()
                        if plain:
                            desc_parts.append(plain)
            desc = " ".join(desc_parts)

            job_url = f"https://{slug}.jobs.{domain}/job/{pid}"
            raw_jobs.append({
                "title": title,
                "company": slug,
                "url": job_url,
                "location": office,
                "description": desc,
                "salary_range": "",
                "source": "personio_direct",
                "ats_type": "personio",
                "ats_org": slug,
                "posting_id": pid,
                "is_remote": False,
            })
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Personio {slug}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Personio {slug}")
