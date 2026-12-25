"""Synthetic demo of the research workflow.

Creates one research run per hunter, writes a result file into results/ as Claude would,
and imports it through the normal importer. Every organization, person, address and page
is fictional and uses domains reserved for documentation (example.com, .org, .net).
Every row created is marked `is_demo` and can be removed with `remove_demo`.

Each demo result also contains items that must be rejected or deduplicated, so the import
report shows those rules working. Nothing is ever fetched for these prospects.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    FactKind,
    FactSource,
    FactStatus,
    ResearchAgent,
    ResearchMode,
    ResumeLanguage,
    ResumeStatus,
    SnapshotMethod,
    SuppressionKind,
    WantedPosition,
)
from prospectai.db.models import (
    Campaign,
    Contact,
    ContactChannel,
    Draft,
    Evidence,
    FactEntry,
    FactStatement,
    Opportunity,
    Organization,
    PostingSnapshot,
    Prospect,
    ResearchRun,
    Resume,
    SuppressionEntry,
)
from prospectai.paths import AppPaths
from prospectai.services.exchange_files import delete_run_files, write_atomic
from prospectai.services.normalize import sha256_text
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_import import FolderImport, import_result_file
from prospectai.services.research_tasks import RunRequest, create_run
from prospectai.services.resume.template import (
    STARTER_SNIPPET,
    delete_template,
    is_demo_template,
    store_template,
    template_info,
)

# A personal webmail address, built at runtime: the demo shows that these are rejected.
PERSONAL_MAILBOX = "hiring.manager.demo@" + "mail.com"


def _day(days_ago: int) -> str:
    return (utcnow() - timedelta(days=days_ago)).date().isoformat()


def _evidence(url: str, title: str, excerpt: str, source_type: str = "official_website"):
    return {
        "source_url": url,
        "source_title": title,
        "source_type": source_type,
        "retrieved_at": utcnow().isoformat(),
        "excerpt": excerpt,
    }


def _job_items() -> list[dict[str, Any]]:
    northwind_url = "https://careers.northwind.example.com/jobs/backend-engineer-python"
    northwind = {
        "kind": "job",
        "title": "Backend Engineer (Python, FastAPI)",
        "url": northwind_url,
        "organization": {
            "name": "Northwind Example GmbH",
            "website": "https://northwind.example.com",
            "country": "DE",
            "org_type": "company",
            "description": "Fictional logistics software company used for the demo.",
        },
        "location_text": "Berlin, Germany (hybrid, 2 office days)",
        "country": "DE",
        "remote_policy": "hybrid",
        "posted_at": _day(4),
        "summary": "Builds shipment-tracking APIs with Python, FastAPI and PostgreSQL.",
        "requirements_text": '"You need a valid EU work permit. English required, German a plus."',
        "fit_notes": "Python, FastAPI and PostgreSQL appear in the profile skills.",
        "evidence": [
            _evidence(
                northwind_url,
                "Backend Engineer - Northwind Example",
                "Join our platform team as a Backend Engineer working with Python and FastAPI.",
            )
        ],
        "channels": [
            {
                "type": "application_url",
                "value": f"{northwind_url}/apply",
                "source_url": northwind_url,
            },
            {
                "type": "published_organizational_email",
                "value": "jobs@northwind.example.com",
                "source_url": "https://northwind.example.com/careers",
                "excerpt": "Questions about open roles? Write to jobs@northwind.example.com.",
            },
        ],
        "contacts": [
            {
                "full_name": "Jordan Sample",
                "role_title": "Head of Engineering",
                "is_decision_maker": True,
                "source_url": "https://northwind.example.com/about/team",
                "excerpt": "Jordan Sample, Head of Engineering, leads our platform teams.",
            }
        ],
    }
    bluebird_url = "https://jobs.example.org/bluebird/platform-engineer"
    bluebird = {
        "kind": "job",
        "title": "Platform Engineer",
        "url": bluebird_url,
        "organization": {
            "name": "Bluebird Example B.V.",
            "website": "https://bluebird.example.org",
            "country": "NL",
        },
        "location_text": "Remote (EU time zones)",
        "country": "NL",
        "remote_policy": "remote",
        "posted_at": _day(9),
        "summary": "Runs Kubernetes infrastructure and CI pipelines for a payments product.",
        "requirements_text": '"Candidates must live in the EU."',
        "evidence": [
            _evidence(
                bluebird_url,
                "Platform Engineer at Bluebird Example",
                "Bluebird Example is hiring a Platform Engineer to run our Kubernetes clusters.",
                "job_board_api",
            )
        ],
        "channels": [
            {
                "type": "application_url",
                "value": f"{bluebird_url}#apply",
                "source_url": bluebird_url,
            }
        ],
    }
    harbor_url = "https://harbor.example.net/careers/ml-engineer"
    harbor = {
        "kind": "job",
        "title": "Machine Learning Engineer, Clinical NLP",
        "url": harbor_url,
        "organization": {
            "name": "Harbor Example Health",
            "website": "https://harbor.example.net",
            "country": "DE",
        },
        "location_text": "Munich, Germany",
        "country": "DE",
        "remote_policy": "onsite",
        "posted_at": _day(2),
        "deadline_at": _day(-30),
        "summary": "Trains language models on de-identified clinical notes.",
        "evidence": [
            _evidence(
                harbor_url,
                "ML Engineer - Harbor Example Health",
                "We are looking for a Machine Learning Engineer for clinical NLP in Munich.",
            )
        ],
        "channels": [
            {"type": "application_url", "value": f"{harbor_url}/apply", "source_url": harbor_url}
        ],
    }
    guessed_email = {
        **harbor,
        "title": "Python Developer (contract)",
        "url": "https://harbor.example.net/careers/python-developer",
        "channels": [
            {
                "type": "published_professional_email",
                "value": PERSONAL_MAILBOX,
                "source_url": "https://harbor.example.net/careers/python-developer",
                "excerpt": f"Apply via {PERSONAL_MAILBOX}",
            }
        ],
    }
    no_evidence = {
        **bluebird,
        "title": "Data Engineer",
        "url": f"{bluebird_url}-data",
        "evidence": [],
    }
    same_posting_again = {**northwind, "url": f"{northwind_url}?utm_source=newsletter"}
    return [northwind, bluebird, harbor, guessed_email, no_evidence, same_posting_again]


def _client_items() -> list[dict[str, Any]]:
    cargoline_url = "https://cargoline.example.com/news/seed-round"
    cargoline = {
        "kind": "client",
        "title": "Seed-funded logistics startup hiring its first backend engineer",
        "url": cargoline_url,
        "organization": {
            "name": "Cargoline Example Ltd",
            "website": "https://cargoline.example.com",
            "country": "GB",
            "description": "Fictional freight-booking startup used for the demo.",
        },
        "country": "GB",
        "summary": "Announced a seed round and plans to rebuild its booking API this year.",
        "fit_notes": "Matches the offered API development service.",
        "evidence": [
            _evidence(
                cargoline_url,
                "Cargoline Example raises seed round",
                "Cargoline Example closed its seed round and is rebuilding its booking API.",
            )
        ],
        "contacts": [
            {
                "full_name": "Casey Placeholder",
                "role_title": "Co-founder and CTO",
                "is_decision_maker": True,
                "source_url": "https://cargoline.example.com/about",
                "excerpt": "Casey Placeholder, co-founder and CTO, leads product and engineering.",
            }
        ],
        "channels": [
            {
                "type": "application_url",
                "value": "https://cargoline.example.com/contact",
                "source_url": "https://cargoline.example.com/contact",
            },
            {
                "type": "business_phone",
                "value": "+44 20 7946 0991",
                "source_url": "https://cargoline.example.com/contact",
                "excerpt": "Call our London office on +44 20 7946 0991.",
            },
        ],
    }
    mediwell_url = "https://tenders.example.org/mediwell/patient-portal-api"
    mediwell = {
        "kind": "client",
        "title": "Clinic network tender for a patient-portal API",
        "url": mediwell_url,
        "organization": {
            "name": "Mediwell Example Clinics",
            "website": "https://mediwell.example.org",
            "country": "NL",
            "org_type": "nonprofit",
        },
        "country": "NL",
        "deadline_at": _day(-21),
        "summary": "Public tender for building and maintaining a patient-portal API.",
        "evidence": [
            _evidence(
                mediwell_url,
                "Tender: patient-portal API",
                "Mediwell Example Clinics invites proposals to build a patient-portal API.",
                "public_dataset",
            )
        ],
        "channels": [
            {
                "type": "published_organizational_email",
                "value": "procurement@mediwell.example.org",
                "source_url": mediwell_url,
                "excerpt": "Questions: procurement@mediwell.example.org (before the deadline).",
            }
        ],
    }
    wrong_kind = {**mediwell, "kind": "job", "url": f"{mediwell_url}-2"}
    return [cargoline, mediwell, wrong_kind]


def _research_items() -> list[dict[str, Any]]:
    phd_url = "https://uni.example.org/jobs/phd-trustworthy-ml-health"
    phd = {
        "kind": "research",
        "title": "Funded PhD position: trustworthy machine learning for health records",
        "url": phd_url,
        "organization": {
            "name": "Example University",
            "website": "https://uni.example.org",
            "country": "DE",
            "org_type": "university",
        },
        "country": "DE",
        "remote_policy": "onsite",
        "deadline_at": _day(-45),
        "summary": "Four-year funded PhD in a machine learning group working with hospitals.",
        "requirements_text": '"MSc in computer science or a related field. English C1."',
        "evidence": [
            _evidence(
                phd_url,
                "PhD position - Example University",
                "The Trustworthy ML group offers a funded PhD position starting in spring.",
                "official_website",
            )
        ],
        "channels": [
            {"type": "application_url", "value": f"{phd_url}/apply", "source_url": phd_url}
        ],
        "contacts": [
            {
                "full_name": "Dr. Riley Example",
                "role_title": "Group leader, Trustworthy ML",
                "is_decision_maker": True,
                "source_url": "https://uni.example.org/groups/trustworthy-ml",
                "excerpt": "The group is led by Dr. Riley Example.",
                "channels": [
                    {
                        "type": "published_professional_email",
                        "value": "r.example@uni.example.org",
                        "source_url": phd_url,
                        "excerpt": "Informal questions: r.example@uni.example.org",
                    }
                ],
            }
        ],
    }
    rse_url = "https://climate.example.net/vacancies/research-software-engineer"
    rse = {
        "kind": "research",
        "title": "Research Software Engineer, Climate Modelling Group",
        "url": rse_url,
        "organization": {
            "name": "Example Institute for Climate Research",
            "website": "https://climate.example.net",
            "country": "NL",
            "org_type": "research_institute",
        },
        "country": "NL",
        "posted_at": _day(6),
        "summary": "Maintains Python tooling for climate model output.",
        "evidence": [
            _evidence(
                rse_url,
                "Vacancy: Research Software Engineer",
                "We are hiring a Research Software Engineer for our climate modelling group.",
            )
        ],
        "channels": [
            {"type": "application_url", "value": f"{rse_url}/apply", "source_url": rse_url}
        ],
    }
    return [phd, rse]


def _startup_items() -> list[dict[str, Any]]:
    site = "https://sampleshelf.example.com"
    news_url = "https://news.example.net/sampleshelf-seed-round"

    def person(name: str, role: str, address: str | None = None) -> dict[str, Any]:
        page = f"{site}/team"
        found = {
            "full_name": name,
            "role_title": role,
            "source_url": page,
            "excerpt": f"{name}, {role}",
        }
        if address:
            found["channels"] = [
                {
                    "type": "published_professional_email",
                    "value": address,
                    "source_url": page,
                    "excerpt": f"{name}, {role}, {address}",
                }
            ]
        return found

    sampleshelf = {
        "kind": "startup",
        "title": "Sampleshelf Example raises a seed round",
        "url": site,
        "organization": {
            "name": "Sampleshelf Example GmbH",
            "website": site,
            "country": "DE",
            "description": "Fictional inventory software for small shops, built with Python and "
            "PostgreSQL and used for the demo.",
        },
        "location_text": "Hamburg, Germany",
        "country": "DE",
        "summary": "Makes inventory software for small shops. Its stock API is written in Python "
        "with FastAPI, and stock levels are kept in PostgreSQL.",
        "fit_notes": "The product is a Python API, which fits a backend role.",
        "signal": {
            "type": "funding",
            "title": "Sampleshelf Example raises a seed round",
            "url": news_url,
            "date": _day(40),
        },
        "evidence": [
            _evidence(
                news_url,
                "Sampleshelf Example raises a seed round",
                "Sampleshelf Example closed its seed round and wants to double its product team.",
                "web_search",
            ),
            _evidence(
                f"{site}/product",
                "Product - Sampleshelf Example",
                "Every till talks to our stock API, a FastAPI service with a PostgreSQL database.",
            ),
        ],
        # Not in the order in which to write to them. The engineer is listed and never suggested.
        "contacts": [
            person("Kim Example", "Software Engineer", "kim.example@sampleshelf.example.com"),
            person("Drew Example", "Head of Product", "drew.example@sampleshelf.example.com"),
            person("Quinn Sample", "Founder and CEO", "quinn.sample@sampleshelf.example.com"),
            person("Avery Sample", "CTO", "avery.sample@sampleshelf.example.com"),
        ],
        "channels": [
            {
                "type": "published_organizational_email",
                "value": "jobs@sampleshelf.example.com",
                "source_url": f"{site}/contact",
                "excerpt": "Want to work with us? Write to jobs@sampleshelf.example.com.",
            }
        ],
    }
    old_title = "Placeholder Parcels Example opens its first office"
    old_sign = {
        **sampleshelf,
        "title": old_title,
        "url": "https://placeholder-parcels.example.org",
        "organization": {
            "name": "Placeholder Parcels Example B.V.",
            "website": "https://placeholder-parcels.example.org",
            "country": "NL",
        },
        "signal": {"type": "launch", "title": old_title, "url": news_url, "date": _day(300)},
    }
    return [sampleshelf, old_sign]


def _professor_items() -> list[dict[str, Any]]:
    department = "https://cs.sample-university.example.org"
    group_url = f"{department}/data-systems"
    profile_url = f"{department}/people/morgan-sample"
    # Only the year is given: a day some weeks ago would be in last year every January.
    year = utcnow().year
    work_url = "https://papers.example.net/adaptive-query-planning"
    work = "Adaptive query planning for small data warehouses"
    quote = "We welcome inquiries about doctoral places by email at any time."
    professor = {
        "full_name": "Morgan Sample",
        "role_title": "Professor of Data Systems",
        "is_decision_maker": True,
        "source_url": profile_url,
        "excerpt": "Morgan Sample is Professor of Data Systems.",
        "channels": [
            {
                "type": "published_professional_email",
                "value": "morgan.sample@sample-university.example.org",
                "source_url": profile_url,
                "excerpt": "Email: morgan.sample@sample-university.example.org",
            }
        ],
    }
    coordinator = {
        "full_name": "Taylor Example",
        "role_title": "Contact for PhD applications",
        "source_url": group_url,
        "excerpt": "Contact for PhD applications: Taylor Example",
        "channels": [
            {
                "type": "published_professional_email",
                "value": "taylor.example@sample-university.example.org",
                "source_url": group_url,
                "excerpt": "Taylor Example, taylor.example@sample-university.example.org",
            }
        ],
    }
    data_systems = {
        "kind": "professor",
        "title": work,
        "url": profile_url,
        "organization": {
            "name": "Sample University",
            "website": "https://www.sample-university.example.org",
            "country": "DE",
            "org_type": "university",
        },
        "group": {"name": "Example Data Systems Group", "url": group_url},
        "country": "DE",
        "summary": "The group works on query processing for databases that run on small machines. "
        "Its prototypes are written in Python and tested with PostgreSQL.",
        "fit_notes": "The prototypes use Python and PostgreSQL.",
        "signal": {"type": "publication", "title": work, "url": work_url, "year": year},
        "application_policy": "email_ok",
        "application_policy_quote": quote,
        "application_policy_url": group_url,
        "evidence": [
            _evidence(
                profile_url,
                "Morgan Sample - Sample University",
                "Research interests: databases, query processing and data pipelines.",
            ),
            _evidence(
                work_url,
                work,
                f"{work}. Morgan Sample. {year}. We plan queries again while they run.",
                "research_database",
            ),
        ],
        "contacts": [coordinator, professor],
        "channels": [
            {
                "type": "published_organizational_email",
                "value": "office@cs.sample-university.example.org",
                "source_url": f"{department}/contact",
                "excerpt": "Department office: office@cs.sample-university.example.org",
            }
        ],
    }
    without_professor = {
        **data_systems,
        "title": "Index structures for sensor data",
        "contacts": [coordinator],
    }
    return [data_systems, without_professor]


@dataclass(frozen=True)
class DemoSet:
    """One search. Those for startups and professors also ask what the user looks for."""

    agent: ResearchAgent
    items: Callable[[], list[dict[str, Any]]]
    position: WantedPosition | None = None
    fields: tuple[str, ...] = ()


DEMO_SETS = (
    DemoSet(ResearchAgent.JOB_HUNTER, _job_items),
    DemoSet(ResearchAgent.CLIENT_HUNTER, _client_items),
    DemoSet(ResearchAgent.RESEARCH_HUNTER, _research_items),
    DemoSet(ResearchAgent.STARTUP_HUNTER, _startup_items, WantedPosition.JUNIOR_JOB),
    DemoSet(
        ResearchAgent.PROFESSOR_HUNTER,
        _professor_items,
        WantedPosition.DOCTORATE,
        ("Data and databases",),
    ),
)


DEMO_TEMPLATE = (
    "\\documentclass{article}\n"
    + STARTER_SNIPPET
    + "\\begin{document}\n"
    + "".join(
        f"% prospectai:begin {block}\n% prospectai:end {block}\n"
        for block in ("summary", "experience", "projects", "skills", "education")
    )
    + "\\end{document}\n"
)
DEMO_POSTING = (
    "Backend Engineer (Python, FastAPI) at Northwind Example GmbH. You will build "
    "shipment-tracking APIs with Python, FastAPI and PostgreSQL. Requirements: experience with "
    "Python and FastAPI services. Knowledge of PostgreSQL is a plus."
)


def _demo_facts(session: Session, profile_id: int) -> tuple[list[FactEntry], list[FactStatement]]:
    specs = (
        (
            FactKind.JOB,
            "Backend Developer",
            "Sample Works Ltd",
            "2021 - 2024",
            ["Python", "FastAPI"],
            ["Built a shipment-tracking API with Python and FastAPI for Sample Works."],
        ),
        (
            FactKind.PROJECT,
            "Parcel Tracker",
            "Personal project",
            "2024",
            ["Python", "PostgreSQL"],
            ["Wrote a small parcel-tracking service backed by PostgreSQL."],
        ),
        (
            FactKind.EDUCATION,
            "BSc Computer Science",
            "Example University",
            "2017 - 2020",
            [],
            ["Completed a bachelor's degree in computer science."],
        ),
    )
    entries: list[FactEntry] = []
    statements: list[FactStatement] = []
    for order, (kind, title, org, dates, techs, texts) in enumerate(specs):
        entry = FactEntry(
            profile_id=profile_id,
            kind=kind,
            title=title,
            organization=org,
            dates_text=dates,
            technologies=techs,
            source=FactSource.MANUAL,
            status=FactStatus.APPROVED,
            sort_order=order,
            key=f"{kind.value}|{title.lower()}|{org.lower()}",
            is_demo=True,
        )
        session.add(entry)
        session.flush()
        entries.append(entry)
        for number, text in enumerate(texts):
            statement = FactStatement(
                entry_id=entry.id,
                text=text,
                technologies=techs,
                source=FactSource.MANUAL,
                status=FactStatus.APPROVED,
                sort_order=number,
                key=text.lower(),
                is_demo=True,
            )
            session.add(statement)
            session.flush()
            statements.append(statement)
    return entries, statements


def _load_demo_resume(session: Session, paths: AppPaths) -> None:
    """A fictional template, facts for Alex Example and one draft résumé."""
    if template_info(paths) is None:
        store_template(paths, [("demo-resume.tex", DEMO_TEMPLATE.encode("utf-8"))], demo=True)
    profile = ProfileService(session).get()
    prospect = session.scalars(
        sa.select(Prospect)
        .join(Opportunity, Prospect.opportunity_id == Opportunity.id)
        .where(Prospect.is_demo.is_(True), Opportunity.title.like("Backend Engineer (Python%"))
    ).first()
    if profile is None or prospect is None or prospect.opportunity_id is None:
        return
    already = session.scalar(sa.select(Resume.id).where(Resume.is_demo.is_(True)).limit(1))
    if already is not None:
        return
    entries, statements = _demo_facts(session, profile.id)
    snapshot = PostingSnapshot(
        opportunity_id=prospect.opportunity_id,
        method=SnapshotMethod.STORED,
        text=DEMO_POSTING,
        sha256=sha256_text(DEMO_POSTING),
        fetched_at=utcnow(),
        language=ResumeLanguage.EN,
        is_demo=True,
    )
    session.add(snapshot)
    session.flush()
    job, project, school = entries
    bullet_job, bullet_project, _ = statements
    content = {
        "summary": {
            "text": "Backend developer building Python and FastAPI services.",
            "statement_ids": [bullet_job.id],
            "origin": "user",
        },
        "entries": [
            {
                "entry_id": job.id,
                "bullets": [
                    {"text": bullet_job.text, "statement_ids": [bullet_job.id], "origin": "user"}
                ],
            },
            {
                "entry_id": project.id,
                "bullets": [
                    {
                        "text": bullet_project.text,
                        "statement_ids": [bullet_project.id],
                        "origin": "user",
                    }
                ],
            },
        ],
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "coverage": [],
    }
    session.add(
        Resume(
            prospect_id=prospect.id,
            snapshot_id=snapshot.id,
            version=1,
            language=ResumeLanguage.EN,
            status=ResumeStatus.DRAFT,
            selection={
                "entry_ids": [job.id, project.id, school.id],
                "statement_ids": [s.id for s in statements],
            },
            requirements=[
                {"kind": "required", "text": "Experience with Python and FastAPI services"},
                {"kind": "preferred", "text": "Knowledge of PostgreSQL"},
            ],
            content=content,
            content_version=1,
            flags=[],
            is_demo=True,
        )
    )
    session.commit()


def load_demo(session: Session, paths: AppPaths) -> list[FolderImport]:
    outcomes = []
    for demo_set in DEMO_SETS:
        items = demo_set.items()
        request = RunRequest(
            demo_set.agent,
            ResearchMode.MANUAL,
            count=len(items),
            position=demo_set.position,
            fields=list(demo_set.fields),
        )
        run = create_run(session, paths, request, demo=True)
        result = {
            "format": "prospectai.research_result.v1",
            "task_id": run.task_uuid,
            "items": items,
            "notes": "Synthetic demo data. Every organization and person is fictional.",
        }
        target = paths.results_dir / f"{run.task_uuid}.json"
        write_atomic(target, json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        outcomes.append(import_result_file(session, paths, target))
    _load_demo_resume(session, paths)
    return outcomes


def _remove_demo_campaigns(session: Session) -> int:
    """The campaigns that the demo made. One with a run or prospect of the user stays as theirs:
    deleting it would delete their prospects."""
    made_by_demo = Campaign.is_demo.is_(True)
    in_use = sa.or_(
        sa.exists().where(Prospect.campaign_id == Campaign.id),
        sa.exists().where(ResearchRun.campaign_id == Campaign.id),
    )
    removed = session.execute(sa.delete(Campaign).where(made_by_demo, sa.not_(in_use))).rowcount
    session.execute(sa.update(Campaign).where(made_by_demo).values(is_demo=False))
    return removed


def remove_demo(session: Session, paths: AppPaths) -> int:
    """Delete every demo row and the demo task files. Returns the number of rows removed."""
    task_ids = session.scalars(
        sa.select(ResearchRun.task_uuid).where(ResearchRun.is_demo.is_(True))
    ).all()
    removed = 0
    resume_ids = session.scalars(sa.select(Resume.id).where(Resume.is_demo.is_(True))).all()
    # Do-not-contact entries that point at demo organizations or people.
    for kind, model in (
        (SuppressionKind.ORGANIZATION, Organization),
        (SuppressionKind.CONTACT, Contact),
    ):
        demo_ids = [str(i) for i in session.scalars(sa.select(model.id).where(model.is_demo))]
        if demo_ids:
            removed += session.execute(
                sa.delete(SuppressionEntry).where(
                    SuppressionEntry.kind == kind,
                    SuppressionEntry.value_normalized.in_(demo_ids),
                )
            ).rowcount
    for model in (
        Resume,
        PostingSnapshot,
        FactStatement,
        FactEntry,
        Draft,
        Evidence,
        Prospect,
        ContactChannel,
        Contact,
        Opportunity,
        Organization,
    ):
        removed += session.execute(sa.delete(model).where(model.is_demo.is_(True))).rowcount
    removed += session.execute(sa.delete(ResearchRun).where(ResearchRun.is_demo.is_(True))).rowcount
    removed += _remove_demo_campaigns(session)
    session.commit()
    delete_run_files(paths, filter(None, task_ids))
    for resume_id in resume_ids:
        shutil.rmtree(paths.resume_output_dir / str(resume_id), ignore_errors=True)
    if is_demo_template(paths):
        delete_template(paths)
    return removed
