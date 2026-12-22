from prospectai.db.enums import ResumeLanguage
from prospectai.services.resume.requirements import (
    STOP_WORDS,
    Requirement,
    detect_language,
    extract_requirements,
)

EN_POSTING = """Title: Robotics Engineer
Organization: Example Robotics GmbH
URL: https://example.com/jobs/1

About us
We build warehouse robots for customers across Europe every single day.

Responsibilities:
- Design and test motion planning software
- Review code from the team

Requirements
- 3+ years of Python experience
* Experience with ROS 2
- Knowledge of C++ is a plus and Rust is nice to have

Nice to have
- Experience with CUDA

Benefits
- Free coffee and flexible working hours
"""

FR_POSTING = """Title: Ingénieur logiciel
Organization: Exemple Logiciels SAS
URL: https://example.com/emplois/2

À propos
Nous développons des outils pour les équipes de la logistique.

Vos missions
• Développer des services pour nos clients
• Participer à la revue de code de l'équipe

Profil recherché
• Maîtrise de Python et de SQL
• Anglais courant exigé

Un plus
• Connaissance de Docker et Kubernetes
"""

DE_POSTING = """Title: Softwareentwickler
Organization: Example Robotics GmbH
URL: https://example.com/jobs/3

Ihre Aufgaben
- Entwicklung von Software für unsere Roboter
Ihr Profil
- Abgeschlossenes Studium der Informatik
- Gute Deutschkenntnisse zwingend erforderlich
Wünschenswert
- Erfahrung mit Cloud-Diensten
Wir bieten
- Flexible Arbeitszeiten und ein junges Team
"""


def kinds(items: list[Requirement]) -> list[str]:
    return [r.kind for r in items]


def test_english_sections_and_cues():
    items = extract_requirements(EN_POSTING)
    assert [(r.kind, r.text) for r in items] == [
        ("responsibility", "Design and test motion planning software"),
        ("responsibility", "Review code from the team"),
        ("required", "3+ years of Python experience"),
        ("required", "Experience with ROS 2"),
        ("preferred", "Knowledge of C++ is a plus and Rust is nice to have"),
        ("preferred", "Experience with CUDA"),
    ]


def test_french_postings():
    items = extract_requirements(FR_POSTING)
    assert kinds(items) == ["responsibility", "responsibility", "required", "required", "preferred"]
    assert items[3].text == "Anglais courant exigé"


def test_german_postings():
    items = extract_requirements(DE_POSTING)
    assert [(r.kind, r.text) for r in items] == [
        ("responsibility", "Entwicklung von Software für unsere Roboter"),
        ("required", "Abgeschlossenes Studium der Informatik"),
        ("required", "Gute Deutschkenntnisse zwingend erforderlich"),
        ("preferred", "Erfahrung mit Cloud-Diensten"),
    ]


def test_header_lines_text_before_heading_and_other_sections_skipped():
    text = (
        "Title: Must have a long title here\nURL: https://example.com/x\n\n"
        "Welcome to Example Labs Ltd, a friendly place.\n"
        "You must be based in the United Kingdom.\n"
        "What we offer\n- You must love free snacks and more\n"
    )
    items = extract_requirements(text)
    assert items == [Requirement("required", "You must be based in the United Kingdom.")]


def test_flattened_bullets_short_clauses_and_duplicates():
    text = "Requirements • Python • Strong SQL skills required • Strong SQL skills required"
    assert extract_requirements(text) == [Requirement("required", "Strong SQL skills required")]


def test_long_clause_is_cut_at_word_boundary():
    clause = "Requirements\n" + " ".join(["wordy"] * 100)
    (item,) = extract_requirements(clause)
    assert len(item.text) <= 300
    assert set(item.text.split()) == {"wordy"}
    assert not item.text.endswith(" ")


def test_at_most_30_in_document_order():
    text = "Requirements\n" + "\n".join(f"- Skill number {i:03d} is needed" for i in range(50))
    items = extract_requirements(text)
    assert len(items) == 30
    assert items[0].text.endswith("000 is needed")
    assert items[-1].text.endswith("029 is needed")


def test_detect_language():
    assert detect_language(EN_POSTING) == ResumeLanguage.EN
    assert detect_language(FR_POSTING) == ResumeLanguage.FR
    assert detect_language(DE_POSTING + "Sie sind Teil des Teams und wir bieten mit Ihnen") == (
        ResumeLanguage.DE
    )


def test_detect_language_short_or_mixed_defaults_to_en():
    assert detect_language("") == ResumeLanguage.EN
    assert detect_language("Bonjour le monde") == ResumeLanguage.EN
    mixed = "le la les de des et un une est pour der die das und ist zu den dem"
    assert detect_language(mixed) == ResumeLanguage.EN


def test_apostrophes_split_and_lists_are_distinct():
    assert detect_language("l'équipe l'équipe d'un les des et pour dans une") == ResumeLanguage.FR
    lists = list(STOP_WORDS.values())
    assert all(len(words) == 30 for words in lists)
    assert not (lists[0] & lists[1]) and not (lists[0] & lists[2]) and not (lists[1] & lists[2])
