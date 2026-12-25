"""Phrases that say that a file is attached, in English, French and German.

For the warnings in services/direct_text.py, which also explains the form of the patterns: no
accents, lower case, and an upper limit for every repetition. An offer is no claim ("I can attach
my résumé if you like"), and neither is a word about something else ("the attached modules of your
product"). Everything unclear is taken as a claim, because the user can confirm it.
"""

from __future__ import annotations

_W = r"[\w/+#&.'¤-]+"
_END = r"(?=[^\w\s]|$)"

# --- English --------------------------------------------------------------------------------

_EN_FILE = (
    r"(?:resumes?|cvs?|curriculum(?: vitae)?|letters?|transcripts?|certificates?|portfolio|"
    r"thes[ei]s|grades?|proposals?|"
    r"documents?|files?|pdfs?|diplomas?|references?|cop(?:y|ies)|samples?|information|details|"
    r"overview|summary|application)"
)
_EN_WORD = rf"(?!(?:not|no|never|without|of) ){_W}"
_EN_ALSO = r"(?:also|already|just|now|therefore|hereby|both|all)"
_EN_MAIL = r"this (?:e-?mail|mail|message|letter)(?! (?:queue|broker|bus|format))"
_EN_ATTACHED = r"(?:attached|enclosed)"
# "I attach great value to clear documents."
_EN_VALUE = rf"(?! (?:{_EN_WORD} ){{0,2}}(?:value|importance|weight|significance) )"
# "Attached to open source" and "attached to a container" are about something else.
_EN_ELSEWHERE = r"(?! to (?!this |my |the (?:e-?mail|mail|message)))"
# "Shall I attach", "if I attached"
_EN_ASKED = "".join(
    f"(?<!{word} )" for word in ("shall", "should", "can", "could", "may", "must", "do", "if")
)
_EN_I = rf"{_EN_ASKED}i(?:'ve|'m| have| am)?(?: {_EN_ALSO}){{0,2}}"
_ENGLISH = (
    rf"{_EN_I} (?:attach|enclos)(?:e|ed|ing)?{_EN_VALUE}(?: {_EN_WORD}){{0,5}} {_EN_FILE}",
    rf"{_EN_I} {_EN_ATTACHED} (?:it|them|this|these|one|both|everything)",
    rf"(?:which|that) i(?:'ve| have)?(?: {_EN_ALSO})? {_EN_ATTACHED}{_EN_ELSEWHERE}",
    rf"(?<!no )(?<!any )(?:{_EN_FILE}|it|they|both|all|everything|which)(?:,? {_EN_WORD}){{0,8}},? "
    rf"(?:is|are|was|were|(?:has|have) been)(?: {_EN_ALSO})? {_EN_ATTACHED}{_EN_ELSEWHERE}",
    rf"(?:find|see)(?: {_EN_WORD}){{0,6}} {_EN_ATTACHED}"
    rf"(?:{_END}| (?:to (?:this|the)|for|with|as|in|here|below|and)|(?: {_EN_WORD}){{0,3}} "
    rf"{_EN_FILE})",
    rf"(?<!\w ){_EN_ATTACHED}(?::|[,:]? (?:is|are|you|please|my|our|here|herewith|a copy|a pdf))",
    rf"(?:the|my|our|this|these|an?|both|two|in|see|with) (?:{_EN_WORD} ){{0,2}}{_EN_ATTACHED} "
    rf"(?:{_EN_WORD} ){{0,2}}{_EN_FILE}",
    # "CV attached", and "my CV (attached) has more", where the brackets are left out.
    rf"(?<!no )(?<!any )(?:{_EN_FILE} {_EN_ATTACHED}(?:{_END}| for)|"
    rf"my (?:{_EN_WORD} ){{0,2}}{_EN_FILE} {_EN_ATTACHED}{_EN_ELSEWHERE})",
    r"(?:attachments?|enclosures?):",
)
_ENGLISH_UNLESS_OFFERED = (
    r"(?:as|in|see|read|open|find) (?:(?:the|an?|my|our|this|these|two) )?(?:pdf )?"
    r"(?:attachments?|enclosures?)(?! (?:of|feature|upload|service|handling|size|type|format))",
    rf"(?:includ|send|sent|add|put|shar|submit|provid)\w{{0,4}} (?:{_EN_WORD} ){{0,4}}{_EN_FILE} "
    rf"(?:{_EN_WORD} ){{0,3}}(?:with|to|in) {_EN_MAIL}",
    rf"with {_EN_MAIL},? {_EN_I} (?:{_EN_WORD} ){{0,3}}(?:send|submit|shar|provid)\w{{0,4}} "
    rf"(?:{_EN_WORD} ){{0,4}}{_EN_FILE}",
    rf"{_EN_FILE} (?:{_EN_WORD} ){{0,3}}(?:comes?|goes|is|are) (?:{_EN_WORD} ){{0,2}}(?:with|in) "
    rf"{_EN_MAIL}",
)
_ENGLISH_OFFER = (
    r"(?:i|we) (?:can|could|may|might|should)",
    r"(?:can|could|shall|should|may) (?:i|we)",
    r"(?:want|need|like|for) me to",
    r"(?:i|we)(?:'d| would) (?:gladly|happily|be (?:happy|glad|pleased|able) to)",
    r"(?:i|we)(?:'ll| will) (?:gladly|happily|be (?:happy|glad|pleased|able) to)",
    r"(?<!am )(?<!are )(?<!'m )(?<!'re )(?:happy|glad) to",
    r"(?:up)?on request",
)

# --- French ---------------------------------------------------------------------------------

_FR_FILE = (
    r"(?:cv|curriculum(?: vitae)?|lettres?|dossier|candidature|documents?|fichiers?|pdf|"
    r"diplomes?|releves?|portfolio|copies?|attestations?|certificats?|memoire|references?|"
    r"presentation)"
)
_FR_PIECE = r"pieces?[ -]jointes?"
_FR_WORD = rf"(?!(?:pas|plus|jamais|aucune?|sans|n'\w+|ne) ){_W}"
_FR_ATTACHED = r"(?:joint|attache|annexe)e?s?"
_FR_MAIL = r"(?:ce|cet|mon) (?:message|mail|e-?mail|courriel|courrier)"
_FRENCH = (
    r"(?<!pas )(?<!sans )ci[- ]?jointe?s?",
    rf"{_FR_PIECE} ?:",
    rf"(?<!aucun )(?<!aucune ){_FR_FILE}(?:,? {_FR_WORD}){{0,6}},? (?:est|sont) "
    rf"(?:(?:aussi|egalement|deja|bien) )?{_FR_ATTACHED}",
    rf"(?:mon|ma|mes|les?|la|l') ?(?:{_FR_WORD} ){{0,2}}{_FR_FILE} {_FR_ATTACHED}",
    rf"(?:je (?:vous )?joins|permets de (?:vous )?joindre)(?: {_FR_WORD}){{0,5}} "
    rf"(?:{_FR_FILE}|a {_FR_MAIL})",
    rf"(?:j'|je (?:vous|te) )ai (?:{_FR_WORD} ){{0,2}}(?:joint|attache|annexe)"
    rf"(?! (?:{_FR_WORD} ){{0,3}}(?:importance|valeur) )"
    rf"(?: {_FR_WORD}){{0,4}} {_FR_FILE}",
    rf"que j'ai (?:{_FR_WORD} ){{0,2}}{_FR_ATTACHED}",
)
_FRENCH_UNLESS_OFFERED = (
    rf"(?<!pas )(?<!sans )en (?:{_FR_PIECE}|annexe|p\.?j)",
    r"(?:dans|voir|cf\.?|consulte[rz]|ouvri[rz]|ouvrez) (?:(?:la|les|ma|mes|une) )?"
    rf"{_FR_PIECE}",
    rf"{_FR_FILE} (?:{_FR_WORD} ){{0,3}}(?:avec|dans|a) {_FR_MAIL}",
)
_FRENCH_OFFER = (
    r"je (?:vous )?(?:peux|pourrais|pourrai|puis)",
    r"(?:puis|pourrais)-je",
    r"je (?:vous )?(?:enverrai|transmettrai|joindrai)s?",
    r"je sera(?:i|is) (?:ravie?|heureu(?:x|se)) de",
    r"(?:voulez|souhaitez)-vous que",
    r"sur demande",
)

# --- German ---------------------------------------------------------------------------------

_DE_FILE = (
    r"(?:[\w-]{0,20}(?:lebenslauf|unterlagen|zeugnis|dokument|datei|mappe|zertifikat|arbeitsprobe|"
    r"(?:master|bachelor|diplom|abschluss)-?arbeit)\w{0,4}|"
    r"cv|pdf|anschreiben|kopien?|portfolio|bewerbung|notenspiegel|profil|exposes?)"
)
_DE_WORD = rf"(?!(?:nicht|nie|kein\w{{0,2}}|ohne) ){_W}"
_DE_ATTACHED = r"(?:angehae?ngt|angefue?gt|beigefue?gt|beigelegt|mitgeschickt)"
_DE_ATTACH = r"(?:hae?nge|fue?ge|lege)"
_DE_HAS_FILE = rf"(?<!kein )(?<!keine )(?<!keinen )(?<!nicht )(?<!ohne ){_DE_FILE}"
# "Im Anhang Ihres Artikels" is a part of the article.
_DE_OF_A_TEXT = (
    r"(?! (?:(?:ihre|deine|eure|eine)[rsm]?|von|zum?|zur|des (?!schreib|brief)|"
    r"der (?!e-?mail|mail|nachricht|bewerbung)) ?)"
)
_GERMAN = (
    r"(?<!nicht )anbei",
    r"(?:anhang|anhae?nge|anlagen?) ?:",
    rf"(?:angehae?ngte|beigefue?gte|beiliegende|beigelegte)[nrms]? (?:{_DE_WORD} ){{0,2}}"
    rf"{_DE_FILE}",
    rf"{_DE_HAS_FILE}(?:,? {_DE_WORD}){{0,6}} {_DE_ATTACHED}",
    rf"(?<!nicht )(?:{_DE_ATTACHED}|beiliegend) "
    r"(?:finden|erhalten|sende|schicke|ist|sind|meine?n?)",
    rf"{_DE_HAS_FILE}(?: {_DE_WORD}){{0,2}} (?:lieg(?:t|en)|hae?ng(?:t|en))"
    rf"(?: {_DE_WORD}){{0,3}} (?:an|bei){_END}",
    rf"{_DE_HAS_FILE} {_DE_ATTACH} ich(?: {_DE_WORD}){{0,4}} (?:an|bei){_END}",
    rf"ich {_DE_ATTACH} (?:{_DE_WORD} ){{0,4}}{_DE_FILE}(?: {_DE_WORD}){{0,3}} (?:an|bei){_END}",
)
_GERMAN_UNLESS_OFFERED = (
    rf"(?<!nicht )(?:im|als|siehe) (?:pdf-?)?anhang{_DE_OF_A_TEXT}",
    rf"(?<!nicht )(?:(?:als|siehe) anlagen?|in der anlage){_DE_OF_A_TEXT}",
    rf"mit dieser (?:e-?mail|mail|nachricht) (?:(?:u(?:e|)ber)?(?:sende|schicke|reiche) ich|"
    rf"(?:erhalten|bekommen|finden) sie)(?: {_DE_WORD}){{0,4}} {_DE_FILE}",
)
_DE_COULD = r"(?:kann|ko(?:e|)nnten?|ko(?:e|)nnen|darf|du(?:e|)rften?|sollt?e?n?|wu(?:e|)rden?)"
_GERMAN_OFFER = (
    rf"{_DE_COULD} (?:ich|wir)",
    rf"(?:ich|wir) {_DE_COULD}",
    r"auf (?:wunsch|anfrage|nachfrage)",
    # "Bei Interesse finden Sie meinen Lebenslauf im Anhang" is none.
    r"bei (?:interesse|bedarf)(?! (?:finden|ist|sind|liegt|liegen) )",
)

CLAIMS = (*_ENGLISH, *_FRENCH, *_GERMAN)
UNLESS_OFFERED = (*_ENGLISH_UNLESS_OFFERED, *_FRENCH_UNLESS_OFFERED, *_GERMAN_UNLESS_OFFERED)
OFFERS = (*_ENGLISH_OFFER, *_FRENCH_OFFER, *_GERMAN_OFFER)
