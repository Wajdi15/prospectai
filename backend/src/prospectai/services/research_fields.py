"""The research fields a user can choose, and the words that show a page is about one.

The terms are compared as whole words, ignoring case (services/scoring.py, Terms), so forms with
other endings are listed. A word that is on most pages ("software", "cloud", "data") is not a term
by itself: it would match every page. Nor is "AI", which is also in the French "j'ai".
"""

from __future__ import annotations

from collections.abc import Iterable

from prospectai.services.normalize import clean_text

MAX_OWN_FIELDS = 5
MAX_OWN_FIELD_LENGTH = 60

FIELDS: dict[str, tuple[str, ...]] = {
    "AI and machine learning": (
        "artificial intelligence", "AI models", "AI systems", "AI methods", "AI algorithms",
        "AI research", "AI applications", "AI agents", "AI safety", "AI-based", "AI-powered",
        "generative AI", "explainable AI", "trustworthy AI", "applied AI", "machine learning",
        "deep learning", "reinforcement learning", "neural network", "neural networks",
        "computer vision", "natural language processing", "NLP", "language model",
        "language models", "LLM", "LLMs",
        "KI", "künstliche Intelligenz", "künstlicher Intelligenz", "künstlichen Intelligenz",
        "maschinelles Lernen", "maschinellen Lernens", "maschinellem Lernen",
        "neuronale Netze", "neuronaler Netze", "neuronalen Netzen", "Sprachmodelle",
        "Sprachverarbeitung", "maschinelles Sehen",
        "IA", "intelligence artificielle", "apprentissage automatique", "apprentissage profond",
        "apprentissage par renforcement", "réseau de neurones", "réseaux de neurones",
        "vision par ordinateur", "traitement du langage naturel", "modèles de langage",
    ),
    "Software engineering": (
        "software engineering", "software development", "software architecture",
        "software testing", "software quality", "software systems", "software verification",
        "programming language", "programming languages", "compiler", "compilers",
        "static analysis", "program analysis", "formal verification", "DevOps",
        "Softwaretechnik", "Softwareentwicklung", "Softwarearchitektur", "Softwarequalität",
        "Softwaretests", "Programmiersprache", "Programmiersprachen", "Programmanalyse",
        "formale Verifikation", "Compilerbau",
        "génie logiciel", "ingénierie logicielle", "développement logiciel",
        "développement de logiciels", "architecture logicielle", "qualité logicielle",
        "langage de programmation",
        "langages de programmation", "compilateur", "compilateurs", "analyse statique",
        "vérification formelle",
    ),
    "Data and databases": (
        "database", "databases", "data management", "data engineering", "data science",
        "data mining", "data analysis", "data integration", "data warehouse", "data pipelines",
        "big data", "query optimization", "query processing", "SQL", "knowledge graph",
        "knowledge graphs",
        "Datenbank", "Datenbanken", "Datenbanksystem", "Datenbanksysteme", "Datenbanksystemen",
        "Datenmanagement", "Datenanalyse", "Datenintegration", "Anfrageoptimierung",
        "Wissensgraph", "Wissensgraphen",
        "base de données", "bases de données", "gestion de données", "gestion des données",
        "analyse de données", "science des données", "fouille de données",
        "entrepôt de données", "graphes de connaissances",
    ),
    "Security, cloud and networks": (
        "cybersecurity", "cyber security", "IT security", "information security",
        "network security", "computer security", "cryptography", "malware",
        "cloud computing", "cloud infrastructure", "cloud security", "cloud services",
        "cloud platform", "cloud platforms", "cloud-native", "distributed systems",
        "computer networks", "network protocols", "edge computing",
        "Cybersicherheit", "IT-Sicherheit", "Informationssicherheit", "Netzwerksicherheit",
        "Kryptographie", "Kryptografie", "verteilte Systeme", "verteilter Systeme",
        "verteilten Systemen", "Cloud-Infrastruktur", "Cloud-Dienste", "Rechnernetze",
        "Kommunikationsnetze",
        "cybersécurité", "sécurité informatique", "sécurité des réseaux", "cryptographie",
        "systèmes distribués", "réseaux informatiques", "informatique en nuage",
        "infrastructure cloud", "services cloud",
    ),
    "Health tech": (
        "digital health", "eHealth", "e-health", "health tech", "healthtech", "medtech",
        "medical imaging", "medical devices", "medical informatics", "health informatics",
        "biomedical engineering", "bioinformatics", "clinical data", "telemedicine",
        "electronic health records",
        "digitale Gesundheit", "Medizintechnik", "Medizininformatik", "medizinische Bildgebung",
        "medizinischen Bildgebung", "Telemedizin", "Bioinformatik", "Gesundheitsdaten",
        "elektronische Patientenakte",
        "santé numérique", "e-santé", "imagerie médicale", "dispositifs médicaux",
        "informatique médicale", "ingénierie biomédicale", "bio-informatique", "télémédecine",
        "données de santé",
    ),
    "Quantum computing": (
        "quantum computing", "quantum computer", "quantum computers", "quantum computation",
        "quantum algorithm", "quantum algorithms", "quantum information", "quantum circuits",
        "quantum error correction", "quantum software", "qubit", "qubits",
        "Quantencomputing", "Quantencomputer", "Quantencomputern", "Quantenrechner",
        "Quanteninformatik", "Quanteninformation", "Quantenalgorithmen",
        "Quantenfehlerkorrektur",
        "informatique quantique", "ordinateur quantique", "ordinateurs quantiques",
        "calcul quantique", "information quantique", "algorithmes quantiques",
    ),
    "Fintech": (
        "fintech", "fintechs", "financial technology", "digital payments", "payment systems",
        "open banking", "online banking", "digital banking", "algorithmic trading", "blockchain",
        "cryptocurrency", "cryptocurrencies", "fraud detection", "quantitative finance",
        "insurtech",
        "Finanztechnologie", "Finanztechnologien", "Zahlungsverkehr", "Zahlungssysteme",
        "Kryptowährung", "Kryptowährungen", "Betrugserkennung", "Finanzmathematik",
        "technologie financière", "technologies financières", "paiements numériques",
        "moyens de paiement", "systèmes de paiement", "banque en ligne", "cryptomonnaie",
        "cryptomonnaies", "détection de fraude", "finance quantitative",
    ),
}  # fmt: skip
_BY_LABEL = {label.casefold(): terms for label, terms in FIELDS.items()}
_LABELS = {label.casefold(): label for label in FIELDS}


class FieldError(ValueError):
    """The chosen fields cannot be used. The text is shown to the user."""


def check_fields(fields: list[str]) -> list[str]:
    """The fields as they go into a task: known ones by their label, the user's own ones cleaned.

    The order stays, because an email names the first field. What is there twice is dropped
    without a word: nothing is lost.
    """
    chosen: dict[str, str] = {}
    for field in map(clean_text, fields):
        key = field.casefold()
        if key:
            chosen.setdefault(key, _LABELS.get(key, field))
    if not chosen:
        raise FieldError("Choose at least one research field.")
    own = [field for key, field in chosen.items() if key not in _LABELS]
    if len(own) > MAX_OWN_FIELDS:
        raise FieldError(f"Add at most {MAX_OWN_FIELDS} fields of your own.")
    if any(len(field) > MAX_OWN_FIELD_LENGTH for field in own):
        raise FieldError(f"A field of your own can have at most {MAX_OWN_FIELD_LENGTH} characters.")
    return list(chosen.values())


def field_terms(fields: Iterable[str]) -> list[str]:
    """The terms of the chosen fields. A field the user added stands for itself."""
    terms: dict[str, str] = {}
    for name in (" ".join(field.split()) for field in fields):
        for term in _BY_LABEL.get(name.casefold(), (name,) if name else ()):
            terms.setdefault(term.casefold(), term)
    return list(terms.values())
