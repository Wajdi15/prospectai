"""Deterministic, local suggestions from CV text.

Nothing here calls a model. Each suggestion keeps the CV line it came from so the user
can check it, and nothing is saved until the user approves it.

Deliberately NOT extracted: location, nationality, work authorization, date of birth,
contact details. Those are entered by the user or not at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from prospectai.logging_setup import redact

# canonical name -> extra aliases. Matching is case-insensitive unless listed in
# _CASE_SENSITIVE (short names that are also common words).
SKILLS: dict[str, tuple[str, ...]] = {
    "Python": (),
    "Java": (),
    "JavaScript": ("JS",),
    "TypeScript": ("TS",),
    "C++": ("cpp",),
    "C#": ("csharp",),
    "Go": ("Golang",),
    "Rust": (),
    "Kotlin": (),
    "Swift": (),
    "Ruby": (),
    "PHP": (),
    "Scala": (),
    "R": (),
    "MATLAB": (),
    "Julia": (),
    "SQL": (),
    "Bash": ("shell",),
    "React": ("React.js", "ReactJS"),
    "Next.js": ("NextJS",),
    "Vue.js": ("Vue", "VueJS"),
    "Angular": (),
    "Svelte": (),
    "Node.js": ("NodeJS", "Node"),
    "Express": ("Express.js",),
    "Tailwind CSS": ("Tailwind",),
    "HTML": ("HTML5",),
    "CSS": ("CSS3",),
    "FastAPI": (),
    "Django": (),
    "Flask": (),
    "Spring Boot": ("Spring",),
    ".NET": ("dotnet",),
    "GraphQL": (),
    "REST APIs": ("REST", "RESTful"),
    "gRPC": (),
    "PostgreSQL": ("Postgres",),
    "MySQL": (),
    "SQLite": (),
    "MongoDB": (),
    "Redis": (),
    "Elasticsearch": (),
    "Kafka": ("Apache Kafka",),
    "Spark": ("Apache Spark", "PySpark"),
    "Airflow": ("Apache Airflow",),
    "dbt": (),
    "Docker": (),
    "Kubernetes": ("K8s",),
    "Terraform": (),
    "Ansible": (),
    "Linux": (),
    "AWS": ("Amazon Web Services",),
    "Azure": ("Microsoft Azure",),
    "GCP": ("Google Cloud", "Google Cloud Platform"),
    "CI/CD": (),
    "GitHub Actions": (),
    "Git": (),
    "Nginx": (),
    "Machine Learning": ("ML",),
    "Deep Learning": (),
    "Computer Vision": (),
    "NLP": ("Natural Language Processing",),
    "LLMs": ("Large Language Models", "LLM"),
    "PyTorch": (),
    "TensorFlow": (),
    "Keras": (),
    "scikit-learn": ("sklearn",),
    "pandas": (),
    "NumPy": (),
    "OpenCV": (),
    "Hugging Face": ("HuggingFace", "Transformers"),
    "MLOps": (),
    "Data Analysis": (),
    "Data Engineering": (),
    "Statistics": (),
    "Medical Imaging": (),
    "Signal Processing": (),
    "Reinforcement Learning": (),
    "Microservices": (),
    "System Design": (),
    "Distributed Systems": (),
    "Unit Testing": (),
    "Pytest": (),
    "Playwright": (),
    "Selenium": (),
    "Agile": ("Scrum",),
    "Figma": (),
    "UX Design": ("UX",),
    "Technical Writing": (),
    "Project Management": (),
}
_CASE_SENSITIVE = {
    "Go",
    "R",
    "JS",
    "TS",
    "ML",
    "UX",
    "Node",
    "Spring",
    "REST",
    "LLM",
    "Express",
    "Spark",
    "Swift",
    "Git",
}

LANGUAGES = (
    "English",
    "French",
    "German",
    "Spanish",
    "Italian",
    "Portuguese",
    "Dutch",
    "Arabic",
    "Chinese",
    "Mandarin",
    "Japanese",
    "Korean",
    "Russian",
    "Polish",
    "Swedish",
    "Danish",
    "Norwegian",
    "Finnish",
    "Turkish",
    "Greek",
    "Hindi",
    "Romanian",
    "Czech",
    "Hungarian",
)

_EDUCATION = re.compile(
    r"\b(Bachelor|Master|MSc|M\.Sc|BSc|B\.Sc|MEng|BEng|PhD|Ph\.D|Doctorate|MBA|"
    r"Engineering degree|Engineer's degree|Diploma|Licence|Degree in)\b",
    re.IGNORECASE,
)
_CERTIFICATION = re.compile(r"\b(Certified|Certification|Certificate)\b", re.IGNORECASE)
_LANGUAGE_CONTEXT = re.compile(r"\blanguages?\b|\bnative\b|\bfluent\b|\bC1\b|\bB2\b", re.I)
# Letters and digits a name may not touch. Accented Latin letters and combining accents count,
# so "Réduit" is not R, "Goût" is not Go and "prévue" is not Vue.js.
_WORD = r"A-Za-z0-9\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff\u0300-\u036f"
_BOUNDARY = rf"(?<![{_WORD}+#.]){{}}(?![{_WORD}+#])"


@dataclass(frozen=True)
class Suggestion:
    kind: str  # "skill" | "education" | "certification" | "language"
    text: str
    source_line: str


def _skill_patterns() -> list[tuple[str, re.Pattern[str]]]:
    patterns = []
    for canonical, aliases in SKILLS.items():
        for term in (canonical, *aliases):
            flags = 0 if term in _CASE_SENSITIVE else re.IGNORECASE
            patterns.append((canonical, re.compile(_BOUNDARY.format(re.escape(term)), flags)))
    return patterns


_SKILL_PATTERNS = _skill_patterns()
_LANGUAGE_PATTERNS = [(lang, re.compile(_BOUNDARY.format(lang))) for lang in LANGUAGES]


def _snippet(line: str) -> str:
    # Cut before redacting: the redaction patterns are slow on very long lines.
    return redact(" ".join(line[:400].split()))[:160]


def find_skills(text: str) -> list[str]:
    """Canonical skill names found in the text, in order of first appearance."""
    found: list[tuple[int, str]] = []
    for canonical, pattern in _SKILL_PATTERNS:
        match = pattern.search(text)
        if match:
            found.append((match.start(), canonical))
    found.sort()
    result: list[str] = []
    for _, canonical in found:
        if canonical not in result:
            result.append(canonical)
    return result


def skill_spans(text: str) -> list[tuple[int, int, str]]:
    """Where the text names a skill: start, end and canonical name of every match."""
    return [
        (match.start(), match.end(), canonical)
        for canonical, pattern in _SKILL_PATTERNS
        for match in pattern.finditer(text)
    ]


def extract_suggestions(text: str) -> list[Suggestion]:
    suggestions: list[Suggestion] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, line: str) -> None:
        key = (kind, value.casefold())
        if key not in seen:
            seen.add(key)
            suggestions.append(Suggestion(kind, value, _snippet(line)))

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for canonical, pattern in _SKILL_PATTERNS:
            if pattern.search(line):
                add("skill", canonical, line)
        if _EDUCATION.search(line):
            add("education", _snippet(line), line)
        if _CERTIFICATION.search(line):
            add("certification", _snippet(line), line)
        if _LANGUAGE_CONTEXT.search(line):
            for language, pattern in _LANGUAGE_PATTERNS:
                if pattern.search(line):
                    add("language", language, line)
    return suggestions
