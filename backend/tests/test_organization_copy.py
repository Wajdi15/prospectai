"""Organization copies: which pages are read for a startup or a group, and what is stored."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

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
HUB = "https://incubator.example.org"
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


def changing(text: Callable[[int], str]) -> Callable[[httpx.Request], httpx.Response]:
    """A page that says something else on every visit."""
    visits: list[int] = []

    def respond(_request: httpx.Request) -> httpx.Response:
        visits.append(1)
        return httpx.Response(200, html=text(len(visits)))

    return respond


def copy(
    session: Session, fake_web: FakeWeb, prospect: Prospect, now: datetime = NOW, **options: Any
) -> PostingSnapshot:
    http = fake_web.client()
    return organization_copy(session, http, RobotsCache(http), prospect, now=now, **options)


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


def test_start_page_that_leads_to_a_login_is_not_used(session: Session, fake_web: FakeWeb) -> None:
    redirect(fake_web, SITE, "/login?next=/")
    fake_web.add(f"{SITE}/login", text=page("login", ("/product", "Product")))
    description = "Builds an ordering API with Python and FastAPI. " * 5
    snapshot = copy(session, fake_web, make_startup(session, description=description))
    assert snapshot.method == SnapshotMethod.STORED
    assert "ordering API" in snapshot.text and "login" not in snapshot.text


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("/product/privacy-platform", "Privacy platform"),
        ("/product/newsletter-builder", "Newsletter builder"),
        ("/solutions/legal", "Legal"),
        ("/solutions/legal.html", "Legal"),
        ("/solutions/accounts-payable", "Accounts payable"),
        ("/product/privacy", "Privacy"),
        ("/platform", "News and blogs on one platform"),
        ("/about", "About our press and legal teams"),
    ],
)
def test_startup_pages_that_only_mention_a_skipped_word(
    session: Session, fake_web: FakeWeb, path: str, text: str
) -> None:
    fake_web.add(SITE, text=page("start", (path, text)))
    serve(fake_web, f"{SITE}{path}")
    copy(session, fake_web, make_startup(session))
    assert visited(fake_web) == [SITE, f"{SITE}{path}"]


@pytest.mark.parametrize(
    "path",
    [
        "/auth", "/account", "/register", "/sso", "/signin", "/sign-in", "/signup", "/se-connecter",
        "/anmelden", "/platform/login.php", "/wp-login.php", "/customer-login", "/login-page",
        "/product/customer-login.html", "/member-sign-in", "/magazine", "/tech-blog",
        "/company/news", "/company/press-releases", "/privacy-policy", "/product/privacy-policy",
        "/legal", "/legal-notice.html", "/mentions-legales", "/datenschutzerklaerung",
        "/Datenschutzerkl%C3%A4rung", "/cookie-policy", "/terms-of-service", "/about/impressum",
    ],
)  # fmt: skip
def test_startup_pages_that_are_skipped(session: Session, fake_web: FakeWeb, path: str) -> None:
    fake_web.add(SITE, text=page("start", (path, "About our product")))
    copy(session, fake_web, make_startup(session))
    assert visited(fake_web) == [SITE]


@pytest.mark.parametrize(
    "text",
    [
        "Privacy policy",
        "Legal notice",
        "Sign in to the platform",
        "Customer login",
        "Product blog",
        "Cookies",
    ],
)
def test_startup_links_that_are_skipped_by_their_text(
    session: Session, fake_web: FakeWeb, text: str
) -> None:
    fake_web.add(SITE, text=page("start", ("/about/1", text)))
    copy(session, fake_web, make_startup(session))
    assert visited(fake_web) == [SITE]


def test_links_with_a_user_or_a_port_are_refused(session: Session, fake_web: FakeWeb) -> None:
    """They must not stand in for the plain link to the same page either."""
    links = [
        ("https://sam@acme.example.com/product", "Product"),
        ("https://@acme.example.com/product", "Product"),
        ("https://acme.example.com:8443/product", "Product"),
        ("http://acme.example.com:443/product", "Product"),
        ("/product", "Product"),
        ("https://acme.example.com:443/about", "About us"),
    ]
    fake_web.add(SITE, text=page("start", *links))
    serve(fake_web, f"{SITE}/product", f"{SITE}/about")
    copy(session, fake_web, make_startup(session))
    assert visited(fake_web) == [SITE, f"{SITE}/product", f"{SITE}/about"]


def test_no_page_is_read_or_stored_twice(session: Session, fake_web: FakeWeb) -> None:
    links = [("/product", "Product"), ("/technology", "Technology"), ("/platform", "Platform")]
    fake_web.add(SITE, text=page("start", *links))
    redirect(fake_web, f"{SITE}/product", "/platform")
    redirect(fake_web, f"{SITE}/technology", "https://www.acme.example.com/platform")
    respond = changing(lambda visit: page(f"platform {visit}"))
    fake_web.routes[f"{SITE}/platform"] = respond
    fake_web.routes["https://www.acme.example.com/platform"] = respond
    snapshot = copy(session, fake_web, make_startup(session))
    assert blocks(snapshot) == [SITE, f"{SITE}/platform"]
    assert "platform 1" in snapshot.text and "platform 2" not in snapshot.text
    assert visited(fake_web).count(f"{SITE}/platform") == 1


def test_no_new_page_after_a_minute(session: Session, fake_web: FakeWeb) -> None:
    seconds = [1000.0]

    def slow(name: str, *links: tuple[str, str]) -> Callable[[httpx.Request], httpx.Response]:
        def respond(_request: httpx.Request) -> httpx.Response:
            seconds[0] += 31
            return httpx.Response(200, html=page(name, *links))

        return respond

    links = [("/product", "Product"), ("/technology", "Technology"), ("/about", "About")]
    fake_web.routes[SITE] = slow("start", *links)
    for path, _ in links:
        fake_web.routes[f"{SITE}{path}"] = slow(path)
    snapshot = copy(session, fake_web, make_startup(session), clock=lambda: seconds[0])
    assert visited(fake_web) == [SITE, f"{SITE}/product"]
    assert blocks(snapshot) == [SITE, f"{SITE}/product"]


@pytest.mark.parametrize("path", ["/startups/alpha", "/alpha", "/show?id=1"])
def test_startup_on_a_shared_site_reads_only_its_own_page(
    session: Session, fake_web: FakeWeb, path: str
) -> None:
    """The product page there is the incubator's or another startup's."""
    own = f"{HUB}{path}"
    others = ["/product", "/about", "/startups/beta/product", "/startups/alpha/product"]
    fake_web.add(own, text=page("alpha", *((other, "Product") for other in others)))
    serve(fake_web, *(f"{HUB}{other}" for other in others))
    startup = make_startup(
        session, name="Alpha Works", domain="incubator.example.org", website_url=own
    )
    assert blocks(copy(session, fake_web, startup)) == [own]
    assert visited(fake_web) == [own]


def test_page_on_a_shared_site_that_leads_to_its_start_page_is_not_used(
    session: Session, fake_web: FakeWeb
) -> None:
    own = f"{HUB}/startups/alpha"
    redirect(fake_web, own, f"{HUB}/")
    serve(fake_web, f"{HUB}/")
    description = "Alpha Works builds an ordering API with Python and FastAPI. " * 5
    startup = make_startup(
        session,
        name="Alpha Works",
        domain="incubator.example.org",
        website_url=own,
        description=description,
    )
    snapshot = copy(session, fake_web, startup)
    assert snapshot.method == SnapshotMethod.STORED
    assert "start page" not in snapshot.text and description.strip() in snapshot.text


@pytest.mark.parametrize(
    ("name", "website"),
    [
        *(("Alpha Works", f"{HUB}{path}") for path in ("", "/en", "/home", "/de/home.html")),
        ("Acme Example", f"{SITE}/product"),
    ],
)
def test_startup_on_its_own_site_reads_more_pages(
    session: Session, fake_web: FakeWeb, name: str, website: str
) -> None:
    host = "/".join(website.split("/")[:3])
    fake_web.add(website, text=page("start", ("/about", "About us")))
    serve(fake_web, f"{host}/about")
    domain = host.removeprefix("https://")
    startup = make_startup(session, name=name, domain=domain, website_url=website)
    assert blocks(copy(session, fake_web, startup)) == [website, f"{host}/about"]


def test_invalid_website_of_a_startup(session: Session, fake_web: FakeWeb) -> None:
    serve(fake_web, SITE)
    prospect = make_startup(session, website_url="http://[bad")
    snapshot = copy(session, fake_web, prospect)
    assert blocks(snapshot) == [SITE]
    assert snapshot.text.split("\n")[1] == f"URL: {SITE}"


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
            [
                "/people/view.php?id=13",
                "/people/projects",
                "/people/view.php",
                "/people/view/projects",
            ],
            id="page chosen by its query",
        ),
        pytest.param(
            f"{HOST}/people?id=12",
            [],
            ["/people?id=13", "/people/?id=14", "/people/robin-sample/projects", "/projects"],
            id="directory chosen by its query",
        ),
        pytest.param(
            f"{HOST}/people/index.php?id=12&lang=en",
            [],
            ["/people/view.php?id=13", "/people/index.php?id=13&lang=en", "/people/projects"],
            id="index file chosen by its query",
        ),
        pytest.param(
            f"{HOST}/?id=12",
            [],
            ["/?id=13", "/", "/robin-sample/projects", "/view.php?id=13"],
            id="root page chosen by its query",
        ),
        pytest.param(
            f"{HOST}/index.php?id=12",
            [],
            ["/index.php?id=13", "/view.php?id=13", "/robin-sample/projects"],
            id="root index file chosen by its query",
        ),
        pytest.param(
            f"{HOST}/#sam-sample",
            [],
            ["/#robin-sample", "/robin-sample/projects"],
            id="part of a root page",
        ),
        *(
            pytest.param(f"{HOST}/{end}", ["/projects"], [], id=f"root page with {end}")
            for end in ("?lang=en", "?utm_source=x", "index.php?L=1", "#content")
        ),
        pytest.param(
            f"{HOST}/people?lang=en;id=12",
            [],
            ["/people?lang=en;id=13", "/people/projects"],
            id="query behind a language",
        ),
        pytest.param(
            f"{HOST}/cs/data/index.php?L=1",
            ["/cs/data/projects?L=1"],
            ["/cs/projects?L=1", "/cs/data/index.php?L=0"],
            id="query that is only a language",
        ),
        pytest.param(
            f"{HOST}/cs/data?lang=en-GB",
            ["/cs/data/projects?lang=en-GB"],
            ["/cs/projects"],
            id="query that is only a language with a region",
        ),
        pytest.param(
            f"{HOST}/people#sam-sample",
            [],
            ["/people/robin-sample/projects", "/people/projects", "/people#robin-sample"],
            id="part of a page",
        ),
        *(
            pytest.param(
                f"{HOST}/cs/data{fragment}",
                ["/cs/data/projects"],
                ["/cs/projects"],
                id=f"fragment {fragment} names nothing",
            )
            for fragment in ("#", "#top", "#content", "#main")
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


@pytest.mark.parametrize("path", ["/en", "/en/", "/en-gb/", "/de/index.html", "/fr.html"])
def test_language_directory_of_the_university_is_its_root(
    session: Session, fake_web: FakeWeb, path: str
) -> None:
    start = f"https://www.example.edu{path}"
    links = [(f"/{path[1:3]}/research", "Research"), (f"{path.rstrip('/')}/projects", "Projects")]
    fake_web.add(start, text=page("group", *links))
    copy(session, fake_web, make_professor(session, website_url=start, url=start))
    assert visited(fake_web) == [start]


@pytest.mark.parametrize(
    "start",
    ["https://data.example.edu/en/", "https://example.edu/en/data", "https://example.edu/db/"],
)
def test_other_directories_are_not_a_language_root(
    session: Session, fake_web: FakeWeb, start: str
) -> None:
    projects = f"{start.rstrip('/')}/projects"
    fake_web.add(start, text=page("group", (projects, "Projects")))
    copy(session, fake_web, make_professor(session, website_url=start, url=start))
    assert visited(fake_web) == [start, projects]


@pytest.mark.parametrize(
    ("group_page", "university"),
    [
        ("https://www.example.edu/", {"domain": "cs.example.edu", "website_url": None}),
        ("https://example.edu/", {"domain": None, "website_url": "https://www.cs.example.edu/en"}),
        ("https://university.example.org/", {"website_url": "https://university.example.org"}),
        ("https://data.example.edu/", {"domain": None, "website_url": "http://[bad"}),
        ("https://data.example.edu/", {"domain": None, "website_url": None}),
    ],
)
def test_hosts_that_are_not_the_groups_own(
    session: Session, fake_web: FakeWeb, group_page: str, university: dict[str, str | None]
) -> None:
    fake_web.add(group_page, text=page("group", ("/projects", "Projects")))
    prospect = make_professor(session, website_url=group_page, url=group_page)
    for name, value in university.items():
        setattr(prospect.organization.parent, name, value)
    session.commit()
    copy(session, fake_web, prospect)
    assert visited(fake_web) == [group_page]


def test_www_is_the_same_host(session: Session, fake_web: FakeWeb) -> None:
    start, moved = "https://example.edu/cs/data", "https://www.example.edu/cs/data"
    profile = "https://example.edu/people/sam-sample.html"
    redirect(fake_web, start, moved)
    redirect(fake_web, profile, PROFILE)
    links = [(f"{start}/research", "Research"), (f"{moved}/projects", "Projects")]
    fake_web.add(moved, text=page("group", *links, (moved, "Research")))
    serve(fake_web, PROFILE, *(url for url, _ in links))
    snapshot = copy(session, fake_web, make_professor(session, website_url=start, url=profile))
    assert blocks(snapshot) == [moved, PROFILE, f"{start}/research", f"{moved}/projects"]


def test_groups_skip_only_files_and_login_pages(session: Session, fake_web: FakeWeb) -> None:
    refused = [
        ("research.pdf", "Research"),
        ("research/login", "Research"),
        ("sso", "Projects"),
        ("projects/internal", "Sign in"),
        ("signin.php", "Projects"),
        ("se-connecter", "Projets"),
        ("anmelden", "Projekte"),
        ("account", "Publications"),
    ]
    allowed = [
        ("research/privacy", "Privacy"),
        ("projects/1", "Privacy-preserving machine learning"),
        ("news/publications", "News"),
    ]
    links = [(f"{GROUP}/{path}", text) for path, text in (*refused, *allowed)]
    fake_web.add(GROUP, text=page("group", *links))
    serve(fake_web, *(url for url, _ in links))
    copy(session, fake_web, make_professor(session, website_url=GROUP, url=GROUP))
    assert visited(fake_web) == [GROUP, *(f"{GROUP}/{path}" for path, _ in allowed)]


@pytest.mark.parametrize("name", ["wp-login.php", "group-login", "login-page"])
def test_groups_skip_login_pages_with_longer_names(
    session: Session, fake_web: FakeWeb, name: str
) -> None:
    fake_web.add(GROUP, text=page("group", (f"{GROUP}/{name}", "Research projects")))
    copy(session, fake_web, make_professor(session, website_url=GROUP, url=GROUP))
    assert visited(fake_web) == [GROUP]


@pytest.mark.parametrize("name", ["image-registration", "register-allocation"])
def test_research_that_sounds_like_a_login(session: Session, fake_web: FakeWeb, name: str) -> None:
    url = f"{GROUP}/projects/{name}"
    fake_web.add(GROUP, text=page("group", (url, name.replace("-", " "))))
    serve(fake_web, url)
    copy(session, fake_web, make_professor(session, website_url=GROUP, url=GROUP))
    assert visited(fake_web) == [GROUP, url]


def test_the_english_word_these_is_no_thesis(session: Session, fake_web: FakeWeb) -> None:
    links = [(f"{GROUP}/slides", "See these slides"), (f"{GROUP}/a", "Sujets de thèse")]
    fake_web.add(GROUP, text=page("group", *links))
    serve(fake_web, *(url for url, _ in links))
    copy(session, fake_web, make_professor(session, website_url=GROUP, url=GROUP))
    assert visited(fake_web) == [GROUP, f"{GROUP}/a"]


@pytest.mark.parametrize("website", ["http://[bad", "https://sam@example.org/", None])
def test_invalid_group_page_leaves_the_profile(
    session: Session, fake_web: FakeWeb, website: str | None
) -> None:
    fake_web.add(PROFILE, text=page("profile", ("sam-sample/projects", "Projects")))
    own = "https://www.example.edu/people/sam-sample/projects"
    serve(fake_web, own)
    snapshot = copy(session, fake_web, make_professor(session, website_url=website, url=PROFILE))
    assert blocks(snapshot) == [PROFILE, own]


STAFF_LISTS = [
    "/people", "/people/", "/people/index.html", "/en/people.html", "/cs/data-systems/team",
    "/cs/persons", "/person", "/personen.php", "/staff", "/our-team", "/OurTeam", "/members",
    "/group_members", "/staff-members", "/mitglieder", "/mitarbeiter", "/mitarbeiter-innen",
    "/mitarbeiterinnen-und-mitarbeiter", "/mitarbeitende", "/das-team", "/personal", "/equipe",
    "/%C3%A9quipe", "/l-equipe", "/membres-de-l-equipe", "/personnel", "/employees",
    "/people?group=data", "/people#sam-sample",
]  # fmt: skip


@pytest.mark.parametrize("path", STAFF_LISTS)
def test_only_the_professors_page_when_the_group_page_lists_people(
    session: Session, fake_web: FakeWeb, path: str
) -> None:
    """Below such a page are those of colleagues, and it says itself what each of them does."""
    start = f"https://cs.example.edu{path}"
    colleague = "https://cs.example.edu/people/robin-sample/projects"
    links = [(colleague, "Projects"), (f"{start}/research", "Research"), (PROFILE, "Sam Sample")]
    fake_web.add(start, text=page("staff", *links))
    fake_web.add(PROFILE, text=page("profile", (colleague, "Projects")))
    serve(fake_web, colleague, f"{start}/research")
    snapshot = copy(session, fake_web, make_professor(session, website_url=start, url=PROFILE))
    assert visited(fake_web) == [PROFILE] and blocks(snapshot) == [PROFILE]


@pytest.mark.parametrize("profile", ["https://cs.example.edu/people", "https://cs.example.edu/404"])
def test_stored_text_when_only_a_list_of_people_is_known(
    session: Session, fake_web: FakeWeb, profile: str
) -> None:
    start = "https://cs.example.edu/people"
    serve(fake_web, start)
    description = "Studies how shared databases plan their queries. " * 5
    prospect = make_professor(session, website_url=start, url=profile, description=description)
    snapshot = copy(session, fake_web, prospect)
    assert snapshot.method == SnapshotMethod.STORED
    assert "staff" not in snapshot.text and "shared databases" in snapshot.text


def test_a_list_of_people_is_not_read_as_the_profile(session: Session, fake_web: FakeWeb) -> None:
    people = "https://www.example.edu/people"
    fake_web.add(GROUP, text=page("group", (f"{GROUP}/research", "Research")))
    serve(fake_web, people, f"{GROUP}/research")
    snapshot = copy(session, fake_web, make_professor(session, website_url=GROUP, url=people))
    assert blocks(snapshot) == [GROUP, f"{GROUP}/research"] and people not in visited(fake_web)


@pytest.mark.parametrize(
    "path",
    ["/people/sam-sample", "/team/data-systems", "/teamwork", "/data-systems-team", "/personalized",
     "/people-and-robots", "/membership-inference"],
)  # fmt: skip
def test_pages_that_are_no_list_of_people(session: Session, fake_web: FakeWeb, path: str) -> None:
    start = f"https://cs.example.edu{path}"
    fake_web.add(start, text=page("group", (f"{start}/research", "Research")))
    serve(fake_web, PROFILE, f"{start}/research")
    snapshot = copy(session, fake_web, make_professor(session, website_url=start, url=PROFILE))
    assert blocks(snapshot) == [start, PROFILE, f"{start}/research"]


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
