"""Organization copies: which pages are read for a startup or a group, and what is stored."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ResumeLanguage, SnapshotMethod, SourceType
from prospectai.db.models import Evidence, PostingSnapshot, Prospect
from prospectai.services.contact_store import record_evidence
from prospectai.services.normalize import sha256_text
from prospectai.services.resume.organization_copy import (
    direct_language,
    newest_copy,
    organization_copy,
)
from prospectai.services.resume.postings import PostingError
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.direct_data import make_professor, make_startup

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
SITE = "https://acme.example.com"
GROUP = "https://cs.example.edu/cs/data-systems"
PROFILE = "https://www.example.edu/people/sam-sample.html"


def page(name: str, *links: tuple[str, str], length: int = 300) -> str:
    """A page whose text names it, so a test can see which ones ended up in the copy."""
    anchors = " ".join(f'<a href="{url}">{text}</a>' for url, text in links)
    text = (f"This is the {name} page. " * 100)[:length]
    return f"<html><head><title>{name}</title></head><body><p>{text}</p>{anchors}</body></html>"


def serve(fake_web: FakeWeb, *urls: str) -> None:
    for url in urls:
        fake_web.add(url, text=page(url))


def redirect(fake_web: FakeWeb, url: str, target: str) -> None:
    fake_web.add(url, text="", status=301, headers={"location": target})


def copy(
    session: Session, fake_web: FakeWeb, prospect: Prospect, now: datetime = NOW
) -> PostingSnapshot:
    http = fake_web.client()
    return organization_copy(session, http, RobotsCache(http), prospect, now=now)


def visited(fake_web: FakeWeb) -> list[str]:
    return [url for url in fake_web.urls() if not url.endswith("/robots.txt")]


def blocks(snapshot: PostingSnapshot) -> list[str]:
    """The pages in the copy, by the URL line of each block."""
    _, *pages = snapshot.text.split("\n\n")
    return [block.split("\n")[0].removeprefix("URL: ") for block in pages]


def add_excerpt(session: Session, excerpt: str, number: int = 1, **subject: int) -> None:
    record_evidence(
        session,
        source_url=f"https://news.example.org/{number}",
        source_type=SourceType.OFFICIAL_WEBSITE,
        retrieved_at=utcnow(),
        excerpt=excerpt,
        **subject,
    )
    session.commit()


# --- startups -------------------------------------------------------------------------------


def test_startup_reads_start_page_and_three_more(session: Session, fake_web: FakeWeb) -> None:
    links = [
        ("/blog/product-update", "Product blog"),
        ("/login", "Log in to the platform"),
        ("/news/technology", "Technology news"),
        ("/legal/about", "Legal"),
        ("/cookies", "About cookies"),
        ("/privacy", "Privacy at our company"),
        ("/product.pdf", "Product sheet"),
        ("https://other.example.org/product", "Product of a partner"),
        ("https://blog.acme.example.com/product", "Product"),
        ("mailto:info@acme.example.com", "About us"),
        ("/careers", "Careers"),
        ("/about", "About us"),
        ("/product/pricing", "Product prices"),
        ("/product", "Product"),
        ("/engineering", "How we build it"),
        ("/pictures", "Pictures"),
    ]
    fake_web.add(SITE, text=page("start", *links))
    serve(fake_web, *(f"{SITE}{url}" for url, _ in links if url.startswith("/")))
    snapshot = copy(session, fake_web, make_startup(session))

    expected = [SITE, f"{SITE}/product", f"{SITE}/engineering", f"{SITE}/about"]
    assert visited(fake_web) == expected
    assert blocks(snapshot) == expected
    assert snapshot.method == SnapshotMethod.ORGANIZATION_PAGES
    assert snapshot.text.split("\n")[:5] == [
        "Organization: Acme Example",
        f"URL: {SITE}",
        "Position wanted: Junior full-time job",
        "",
        f"URL: {SITE}",
    ]
    assert snapshot.id is not None and snapshot.fetched_at == NOW and not snapshot.is_demo
    assert snapshot.sha256 == sha256_text(snapshot.text)


@pytest.mark.parametrize(
    "links",
    [
        [("/de/produkte", "Unsere Lösungen"), ("/de/technologie", ""), ("/de/ueber-uns", "")],
        [("/fr/a", "Notre plateforme"), ("/fr/b", "Ingénierie"), ("/fr/c", "À propos")],
        [("/x/%C3%BCber-uns", ""), ("/x/karriere", ""), ("/x/carri%C3%A8res", "")],
    ],
)
def test_startup_links_in_german_and_french(
    session: Session, fake_web: FakeWeb, links: list[tuple[str, str]]
) -> None:
    fake_web.add(SITE, text=page("start", ("/x/bilder", "Bilder"), *links))
    serve(fake_web, f"{SITE}/x/bilder", *(f"{SITE}{url}" for url, _ in links))
    copy(session, fake_web, make_startup(session))
    assert visited(fake_web) == [SITE, *(f"{SITE}{url}" for url, _ in links)]


def test_startup_slots_are_filled_when_a_kind_is_missing(
    session: Session, fake_web: FakeWeb
) -> None:
    """A page that cannot be read, or says the same as another, does not use up a slot."""
    links = [(f"/product/{name}", "Product") for name in ("one", "copy", "two", "three", "four")]
    fake_web.add(SITE, text=page("start", ("/platform", "Platform"), *links))
    serve(fake_web, *(f"{SITE}/product/{name}" for name in ("two", "three", "four")))
    for name in ("one", "copy"):
        fake_web.add(f"{SITE}/product/{name}", text=page("same"))
    snapshot = copy(session, fake_web, make_startup(session))
    assert blocks(snapshot) == [SITE, *(f"{SITE}/product/{n}" for n in ("one", "two", "three"))]
    assert f"{SITE}/product/four" not in visited(fake_web)


def test_startup_page_that_leads_elsewhere_is_not_used(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=page("start", ("/product", "Product"), ("/careers", "Careers")))
    redirect(fake_web, f"{SITE}/product", "https://shop.example.org/product")
    redirect(fake_web, f"{SITE}/careers", "/login?next=/careers")
    serve(fake_web, "https://shop.example.org/product", f"{SITE}/login")
    snapshot = copy(session, fake_web, make_startup(session))
    assert blocks(snapshot) == [SITE]
    assert "https://shop.example.org/product" not in fake_web.urls()


# --- professors -----------------------------------------------------------------------------


def test_professor_stays_below_the_group_page(session: Session, fake_web: FakeWeb) -> None:
    links = [
        ("/cs/other-group/research", "Research"),
        ("/news", "Research news"),
        ("/cs/data-systems/team", "Team"),
        ("research", "Research"),
        (PROFILE, "Prof. Sam Sample"),
        ("https://www.example.edu/people/robin-sample.html", "Research of Robin Sample"),
    ]
    fake_web.add(f"{GROUP}/index.html", text=page("group", *links))
    serve(
        fake_web,
        "https://cs.example.edu/cs/other-group/research",
        "https://cs.example.edu/news",
        f"{GROUP}/team",
        f"{GROUP}/research",
        PROFILE,
        "https://www.example.edu/people/robin-sample.html",
    )
    prospect = make_professor(session, website_url=f"{GROUP}/index.html", url=PROFILE)
    snapshot = copy(session, fake_web, prospect)
    expected = [f"{GROUP}/index.html", PROFILE, f"{GROUP}/research"]
    assert visited(fake_web) == expected
    assert blocks(snapshot) == expected
    assert snapshot.text.split("\n")[:3] == [
        "Organization: Data Systems Group, Example University",
        f"URL: {GROUP}/index.html",
        "Position wanted: Doctorate",
    ]


def test_at_most_four_pages_with_the_profile(session: Session, fake_web: FakeWeb) -> None:
    names = ("projekte", "publications", "forschung", "theses")
    fake_web.add(GROUP, text=page("group", *((f"{GROUP}/{name}", name) for name in names)))
    serve(fake_web, PROFILE, *(f"{GROUP}/{name}" for name in names))
    snapshot = copy(session, fake_web, make_professor(session, website_url=GROUP, url=PROFILE))
    assert blocks(snapshot) == [GROUP, PROFILE, f"{GROUP}/forschung", f"{GROUP}/projekte"]


@pytest.mark.parametrize("profile", [GROUP, f"{GROUP}/", f"{GROUP}/index.html", f"{GROUP}#top"])
def test_group_page_that_is_the_profile_is_read_once(
    session: Session, fake_web: FakeWeb, profile: str
) -> None:
    names = ("research", "projects", "publications")
    fake_web.add(GROUP, text=page("group", *((f"{GROUP}/{name}", name) for name in names)))
    serve(fake_web, *(f"{GROUP}/{name}" for name in names))
    copy(session, fake_web, make_professor(session, website_url=GROUP, url=profile))
    assert visited(fake_web) == [GROUP, *(f"{GROUP}/{name}" for name in names)]


HOST = "https://cs.example.edu"


@pytest.mark.parametrize(
    ("group_page", "allowed", "refused"),
    [
        pytest.param(
            f"{HOST}/cs/data",
            ["/cs/data/projects", "/cs//data/research"],
            [
                "/cs/database/projects",
                "/cs/projects",
                "/cs/data/../other/projects",
                "/cs/data/%2e%2e/other/projects",
                "/cs/data/%252e%252e/other/projects",
                "/cs/data%2f..%2fother/projects",
                "/cs/data/..;/other/projects",
                "/cs/data\\..\\other\\projects",
                "/cs/data/..//../other/projects",
                "https://www.example.edu/cs/data/projects",
                "https://other.cs.example.edu/cs/data/projects",
                "//example.edu/cs/data/projects",
            ],
            id="last segment without an extension",
        ),
        pytest.param(
            f"{HOST}/cs/data/",
            ["/cs/data/projects", "https://CS.Example.EDU/cs/data/research"],
            ["/cs/projects", "/cs/database/projects"],
            id="path ending in a slash",
        ),
        pytest.param(
            f"{HOST}/cs/data/Default.aspx",
            ["/cs/data/projects"],
            ["/cs/projects", "/projects"],
            id="default file",
        ),
        pytest.param(
            f"{HOST}/cs/data/index.en.html",
            ["/cs/data/projects.en.html"],
            ["/cs/projects.en.html"],
            id="index file with a language",
        ),
        pytest.param(
            f"{HOST}/people/sam-sample.html",
            ["/people/sam-sample/projects"],
            [
                "/people/robin-sample.html",
                "/people/robin-sample/projects",
                "/people/projects",
                "/people/sam-sample-junior/projects",
            ],
            id="any other file page",
        ),
        pytest.param(
            f"{HOST}/people/view.php?id=12",
            [],
            ["/people/view.php?id=13", "/people/projects", "/people/view.php"],
            id="page chosen by its query",
        ),
        pytest.param(
            f"{HOST}/people?id=12",
            [],
            ["/people?id=13", "/people/?id=14"],
            id="directory chosen by its query",
        ),
    ],
)
def test_what_counts_as_below_the_group_page(
    session: Session,
    fake_web: FakeWeb,
    group_page: str,
    allowed: list[str],
    refused: list[str],
) -> None:
    # The refused links come first: any that is followed would take a slot.
    links = [(url, "Research projects") for url in (*refused, *allowed)]
    fake_web.add(group_page, text=page("group", *links))
    copy(session, fake_web, make_professor(session, website_url=group_page, url=group_page))
    expected = [url if url.startswith("https") else f"{HOST}{url}" for url in allowed]
    assert visited(fake_web)[0] == group_page
    assert sorted(visited(fake_web)[1:]) == sorted(
        url.replace("CS.Example.EDU", "cs.example.edu") for url in expected
    )


@pytest.mark.parametrize(
    "group_page",
    [
        "https://example.edu/index.html",
        "https://www.example.edu/",
        "https://www.example.edu",
        "https://WWW.example.edu/index.php?id=12",
    ],
)
def test_group_page_at_the_university_root_reads_one_page(
    session: Session, fake_web: FakeWeb, group_page: str
) -> None:
    links = [
        ("/research", "Research"),
        ("/cs/projects", "Projects"),
        ("/index.php?id=13", "Thesis"),
    ]
    start = group_page.replace("WWW", "www")
    fake_web.add(start, text=page("group", *links))
    copy(session, fake_web, make_professor(session, website_url=group_page, url=group_page))
    assert visited(fake_web) == [start]


def test_group_on_its_own_subdomain(session: Session, fake_web: FakeWeb) -> None:
    own = "https://data.example.edu"
    links = [
        ("https://cs.example.edu/projects", "Projects"),
        ("/projects", "Projects"),
        ("/index.php?id=13", "Publications"),
    ]
    fake_web.add(f"{own}/", text=page("group", *links))
    serve(fake_web, f"{own}/projects", f"{own}/index.php?id=13", "https://cs.example.edu/projects")
    prospect = make_professor(session, website_url=f"{own}/", url=f"{own}/")
    copy(session, fake_web, prospect)
    assert visited(fake_web) == [f"{own}/", f"{own}/projects", f"{own}/index.php?id=13"]


def test_root_page_of_an_unknown_university_reads_one_page(
    session: Session, fake_web: FakeWeb
) -> None:
    """Without the university nobody can tell whether the host belongs to the group alone."""
    own = "https://data.example.edu/"
    fake_web.add(own, text=page("group", ("/projects", "Projects")))
    prospect = make_professor(session, website_url=own, url=own, parent_id=None)
    copy(session, fake_web, prospect)
    assert visited(fake_web) == [own]


def test_professor_redirects_must_stay_in_the_area(session: Session, fake_web: FakeWeb) -> None:
    names = ("research", "projects", "publications")
    fake_web.add(GROUP, text=page("group", *((f"{GROUP}/{name}", name) for name in names)))
    other = "https://cs.example.edu/cs/other-group/research"
    redirect(fake_web, f"{GROUP}/research", other)
    redirect(fake_web, f"{GROUP}/projects", f"{GROUP}/projects/")
    redirect(fake_web, f"{GROUP}/publications", "https://www.example.edu/publications")
    redirect(fake_web, PROFILE, "https://www.example.edu/people/")
    serve(
        fake_web,
        other,
        f"{GROUP}/projects/",
        "https://www.example.edu/publications",
        "https://www.example.edu/people/",
    )
    snapshot = copy(session, fake_web, make_professor(session, website_url=GROUP, url=PROFILE))
    assert blocks(snapshot) == [GROUP, f"{GROUP}/projects/"]


@pytest.mark.parametrize(
    ("start", "target", "used"),
    [
        (GROUP, f"{GROUP}/", True),
        (GROUP, f"{GROUP}/en/index.html", True),
        (GROUP.replace("https:", "http:"), GROUP, True),
        (GROUP, "https://cs.example.edu/cs/", False),
        (GROUP, "https://cs.example.edu/cs/other-group/", False),
        ("https://www.example.edu/", "https://www.example.edu/en/", False),
    ],
)
def test_where_the_start_page_may_lead(
    session: Session, fake_web: FakeWeb, start: str, target: str, used: bool
) -> None:
    redirect(fake_web, start, target)
    fake_web.add(target, text=page("moved", (f"{target.rstrip('/')}/projects", "Projects")))
    description = "Studies how shared databases plan their queries. " * 5
    prospect = make_professor(session, website_url=start, url=start, description=description)
    snapshot = copy(session, fake_web, prospect)
    assert ("moved" in snapshot.text) is used
    expected = SnapshotMethod.ORGANIZATION_PAGES if used else SnapshotMethod.STORED
    assert snapshot.method == expected


def test_profile_is_read_when_the_group_page_is_not(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(PROFILE, text=page("profile", (f"{GROUP}/research", "Research")))
    snapshot = copy(session, fake_web, make_professor(session, website_url=GROUP, url=PROFILE))
    assert blocks(snapshot) == [PROFILE]


# --- reading --------------------------------------------------------------------------------


def test_robots_and_denied_hosts_are_respected(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(
        f"{SITE}/robots.txt", text="User-agent: *\nDisallow: /product", content_type="text/plain"
    )
    links = [("/product", "Product"), ("https://www.linkedin.com/company/acme", "About us")]
    fake_web.add(SITE, text=page("start", *links))
    serve(fake_web, f"{SITE}/product", "https://www.linkedin.com/company/acme")
    assert blocks(copy(session, fake_web, make_startup(session))) == [SITE]
    assert visited(fake_web) == [SITE]

    fake_web.requests.clear()
    denied = "https://www.linkedin.com/in/sam-sample"
    fake_web.add(denied, text=page("denied"))
    description = "Studies how shared databases plan their queries. " * 5
    professor = make_professor(session, website_url=denied, url=denied, description=description)
    assert copy(session, fake_web, professor).method == SnapshotMethod.STORED
    assert fake_web.requests == []


def test_pages_are_cut_at_8000_characters(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=f"<p>{'a' * 9000}</p><a href='/product'>Product</a>")
    fake_web.add(f"{SITE}/product", text=f"<p>{'b' * 9000}</p>")
    text = copy(session, fake_web, make_startup(session)).text
    assert text.count("a" * 100) == 80 and "a" * 8001 not in text
    assert "b" * 8000 in text and "b" * 8001 not in text


def test_page_text_is_plain(session: Session, fake_web: FakeWeb) -> None:
    body = "Soft\u00adware\u200b for\u0007 shops\u2028and \u202ewarehouses. " * 10
    fake_web.add(SITE, text=f"<p>{body}</p><script>steal()</script><p>URL\ue000 list</p>")
    text = copy(session, fake_web, make_startup(session)).text
    assert "Software for shops and warehouses." in text
    assert "steal" not in text
    assert all(ch == "\n" or ch.isprintable() for ch in text)


def test_no_page_text_in_the_log(
    session: Session, fake_web: FakeWeb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake_web.add(SITE, text=page("confidential"))
    copy(session, fake_web, make_startup(session))
    assert "confidential" not in caplog.text


def test_no_write_lock_while_pages_are_read(
    client: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """Pages take seconds each. Another request must be able to save something meanwhile."""
    prospect = make_startup(session)
    session.expire_all()  # so that every row is read again, which would flush the change below
    prospect.organization.description = "Changed, but not saved yet."
    saved: list[str] = []

    def respond(_request: httpx.Request) -> httpx.Response:
        with client.app.state.session_factory() as other:  # type: ignore[attr-defined]
            other.execute(sa.text("PRAGMA busy_timeout=0"))
            other.execute(sa.update(Evidence).values(source_title="Saved meanwhile"))
            other.commit()
        saved.append("yes")
        return httpx.Response(200, html=page("start"))

    fake_web.routes[SITE] = respond
    snapshot = copy(session, fake_web, prospect)
    session.commit()
    assert saved and snapshot.method == SnapshotMethod.ORGANIZATION_PAGES


# --- stored text ----------------------------------------------------------------------------


def test_stored_text_when_nothing_is_readable(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=page("start", length=199))
    prospect = make_startup(session)
    excerpt = "Acme Example, which builds an ordering API for shops, raised a seed round. " * 3
    add_excerpt(session, excerpt, opportunity_id=prospect.opportunity_id)
    other = make_startup(session, name="Beta Example")
    add_excerpt(session, "About somebody else.", opportunity_id=other.opportunity_id)
    snapshot = copy(session, fake_web, prospect)
    assert snapshot.method == SnapshotMethod.STORED
    assert snapshot.text == (
        f"Organization: Acme Example\nURL: {SITE}\nPosition wanted: Junior full-time job\n\n"
        "Builds an ordering API with Python and FastAPI.\n\n"
        "Acme Example raises a seed round\n\n"
        f"{excerpt.strip()}"
    )


def test_stored_text_never_comes_from_another_group(session: Session, fake_web: FakeWeb) -> None:
    prospect = make_professor(session, description="Studies shared databases. " * 10)
    other = make_professor(session, name="Robin Sample", group="Robotics Group")
    university = prospect.organization.parent
    university.description = "The whole university."
    add_excerpt(session, "Robots that walk.", 1, opportunity_id=other.opportunity_id)
    add_excerpt(session, "Robots that swim.", 2, organization_id=other.organization_id)
    add_excerpt(session, "A page of the university.", 3, organization_id=university.id)
    add_excerpt(session, "Query plans.", 4, prospect_id=prospect.id)
    text = copy(session, fake_web, prospect).text
    assert "Studies shared databases." in text and "Query plans." in text
    assert "Query planning for shared databases" in text
    assert "Robots" not in text and "university" not in text
    # How to reach somebody says nothing about the work.
    assert "Professor of Computer Science" not in text and "@" not in text


def test_too_little_text_is_refused(session: Session, fake_web: FakeWeb) -> None:
    """The 200 characters are counted without the lines ProspectAI adds itself."""
    startup = make_startup(session, description="x" * 164)  # with the sign and a gap: 198
    refused = "Too little is published about Acme Example to tailor a résumé."
    with pytest.raises(PostingError) as error:
        copy(session, fake_web, startup)
    assert str(error.value) == refused
    assert session.query(PostingSnapshot).count() == 0
    startup.opportunity.description = "x" * 166
    startup.organization.description = None
    assert copy(session, fake_web, startup).method == SnapshotMethod.STORED

    professor = make_professor(session)
    with pytest.raises(PostingError) as error:
        copy(session, fake_web, professor)
    assert str(error.value) == (
        "Too little is published about Data Systems Group, Example University to tailor a résumé."
    )


def test_200_characters_on_all_pages_together_are_enough(
    session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(SITE, text=f"<p>{'a' * 100}</p><a href='/about'></a>")
    fake_web.add(f"{SITE}/about", text=f"<p>{'b' * 100}</p>")
    snapshot = copy(session, fake_web, make_startup(session))
    assert snapshot.method == SnapshotMethod.ORGANIZATION_PAGES


def test_demo_prospects_are_never_fetched(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=page("start"))
    prospect = make_startup(session, is_demo=True, description="Builds an ordering API. " * 10)
    snapshot = copy(session, fake_web, prospect)
    assert fake_web.requests == []
    assert snapshot.method == SnapshotMethod.STORED and snapshot.is_demo


# --- reuse and language ---------------------------------------------------------------------


def test_unchanged_text_reuses_the_copy(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=page("start"))
    prospect = make_startup(session)
    assert newest_copy(session, prospect.opportunity_id) is None
    first = copy(session, fake_web, prospect)
    later = NOW + timedelta(days=2)
    assert copy(session, fake_web, prospect, later).id == first.id
    assert first.fetched_at == later
    assert session.query(PostingSnapshot).count() == 1

    fake_web.add(SITE, text=page("changed"))
    second = copy(session, fake_web, prospect, later + timedelta(hours=1))
    assert second.id != first.id
    assert newest_copy(session, prospect.opportunity_id) is second

    # Only the newest copy counts: going back to the first text is a change again.
    fake_web.add(SITE, text=page("start"))
    third = copy(session, fake_web, prospect, later + timedelta(hours=2))
    assert third.id not in (first.id, second.id)

    other = make_startup(session, name="Beta Example", description="Builds things. " * 20)
    assert copy(session, fake_web, other).opportunity_id == other.opportunity_id
    assert newest_copy(session, prospect.opportunity_id) is third


def test_nothing_is_committed(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(SITE, text=page("start"))
    copy(session, fake_web, make_startup(session))
    session.rollback()
    assert session.query(PostingSnapshot).count() == 0


def test_language_of_the_newest_copy(session: Session, fake_web: FakeWeb) -> None:
    prospect = make_startup(session)
    assert direct_language(session, prospect.opportunity_id) == ResumeLanguage.EN
    german = "Wir bauen eine Plattform für den Handel und sind auch mit der Logistik vertraut. " * 5
    fake_web.add(SITE, text=f"<p>{german}</p>")
    copy(session, fake_web, prospect)
    assert direct_language(session, prospect.opportunity_id) == ResumeLanguage.DE
    fake_web.add(SITE, text=page("start"))
    copy(session, fake_web, prospect, NOW + timedelta(days=1))
    assert direct_language(session, prospect.opportunity_id) == ResumeLanguage.EN
