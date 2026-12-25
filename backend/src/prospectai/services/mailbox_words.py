"""Words that say what a mailbox is about: departments, teams and subjects, not people.

English, German and French, and the short forms that addresses use. "machine.learning@" and
"berlin.jobs@" are written like a first and a last name, but nobody is called that.

Used by services/identity.py together with the words for offices of services/contact_order.py.
A word belongs here when a team is more likely to have it than a person. When it is a first name
too, it also belongs to `NAMES_TOO`.
"""

from __future__ import annotations

_COMPANY = """
    accounting accounts accountsreceivable accountspayable advertising affairs alliances analytics
    benefits billing board brand branding business buying campaign campaigns care channel channels
    client clients comms commercial communication communications community compliance content
    corporate culture customer customers data delivery demo demos design desk developer developers
    development devops devrel digital diversity early ecommerce engineering enquiries enterprise
    event events experience expert experts facilities feedback finance founders founding front
    frontend backend fullstack fundraising future general global graduate graduates graphics
    growth headquarters helpdesk help hire hires hq human ideas impact inbound inclusion
    infrastructure infosec infra innovation inquiries inquiry insights integrations intern
    internal international interns internship internships invest investor investors invoice
    invoices invoicing it labs lead leads leadership learning legal licensing logistics management
    manager managers marketing media meet members membership mobile network new news newsletter
    office onboarding online open operations opportunities ops orders order partner partners
    partnership partnerships payments payroll people platform pr press print privacy processing
    procurement product production products program programme programs project projects protection
    public purchasing quality questions reception recruiter recruiters referral referrals
    regulatory relations reply request requests research reservations resources returns revenue
    risk robotics safety sales school security seo services shipping shop social software solutions
    source sourcing speakers staff staffing startup startups store strategy student students
    studio success summer supply sustainability system systems teams tech technical technology
    tenders testing trading trainee trainees training travel treasury university user users ux
    vendor vendors venture ventures volunteer volunteers warehouse web website welcome wellbeing
    winter work working workplace you head heads chief
    abteilung aktuelles allgemein anfrage anfragen angebot angebote ansprechpartner arbeit
    ausbildung aushilfe auftrag auftraege azubi azubis beratung bestellung bestellungen betrieb
    buchhaltung datenschutz einkauf empfang entwicklung fachkraft fertigung finanzen forschung
    frage fragen fuhrpark geschaeftsfuehrung gf impressum innendienst aussendienst kommunikation
    kunde kunden kundendienst kundenservice lager leitung lieferanten logistik marke montage
    netzwerk neu nachwuchs personalabteilung personalwesen planung praktikum praktikanten presse
    produkt produktion projekt projekte rechnung rechnungen rechnungswesen recht redaktion
    schulung sicherheit studenten studierende technik termin termine unternehmen veranstaltung
    veranstaltungen versand vertrieb verkauf vorstand werkstatt werkstudent werkstudenten
    zentral zukunft
    achats adhesion affaires aide alternance alternants client clientele clients commande commandes
    commercial comptabilite conseil direction equipe equipes evenements facturation finances
    formation fournisseurs gestion humaines ingenierie innovation juridique logistique numerique
    partenaires partenariats presse produits projets qualite question questions recherche
    relations reseau ressources sante securite service services siege stage stages stagiaires
    technique ventes
"""
_UNIVERSITY = """
    academic academics acoustics aerospace aeronautics agriculture ai algebra algorithms alumni
    anatomy anthropology archaeology architecture archive art arts astro astronomy astrophysics
    automation bachelor biochemistry biochem bio bioinformatics biology biomed biomedical
    biophysics biotech biotechnology botany bsc business campus cardiology center centre chem
    chemistry circuits civil classics climate clinic clinical cognition cognitive combinatorics
    computational compute computer computers computing control course courses crypto cryptography
    cs curriculum cyber cybersecurity database databases dean deanery dental dentistry
    dermatology dev devices diplom diploma discrete doctoral doctorate dphil dynamics earth ecology
    economics econ education ee eecs electrical electronic electronics embedded energy eng english
    enrolment enrollment entrepreneurship environment environmental epidemiology erasmus ethics
    exam exams examination faculty fellowship fellowships fluid french gene genetics genomics geo
    geography geology geometry geophysics german germanistik graphics grant grants hci history
    hospital humanities hydrology imaging immunology industrial informatics information instrument
    instruments intelligence intelligent interaction interactive journal journalism lab language
    languages laser law lecture lectures library linguistics literature logic machine machines
    maritime mass materials math mathematics maths mbb mechanical mechanics mechatronics med
    medical medicine meteorology microbiology microscopy ml modeling modelling molecular msc music
    nano nanotechnology natural networks neuro neurology neuroscience nlp nuclear numerical
    nursing nutrition ocean oncology optics optimization optimisation organic parallel particle
    pathology pediatrics performance perception pharma pharmacology pharmacy phd phds phil
    philology philosophy photonics phys physical physics physiology planetary plasma policy
    politics political polymer polymers postdoc postdocs postgraduate power preclinical
    probability programming psych psychiatry psychology publications quantum radiology reasoning
    regulation rehabilitation reinforcement robotic robotics robots scholarship scholarships
    science sciences scientific semantics seminar seminars sensing sensor sensors signal signals
    simulation social sociology software space speech sport sports stats statistics structural
    surgery systems teaching telecom theology theoretical theory thermodynamics thesis theses
    toxicology transport undergraduate urban urology veterinary vet virology vision visual
    visualization visualisation vlsi wireless workshop workshops zoology
    anglistik algorithmen architektur astronomie autonome bauingenieurwesen betriebswirtschaft
    bibliothek bildverarbeitung biologie bwl chemie chirurgie dekan dekanat datenbank datenbanken
    didaktik doktoranden eingebettete elektrotechnik energietechnik erziehungswissenschaft
    fachbereich fachschaft fakultaet fakultat geografie geographie geologie geschichte hiwi
    hiwis informatik ingenieurwesen intelligenz jura kernphysik klinik kuenstliche kunst
    kunstgeschichte landwirtschaft lehre lehramt lernen linguistik literatur maschinelles
    maschinenbau maschinellen mathe mathematik mechanik medizin medizintechnik meteorologie musik
    netze numerik oekologie oekonomie optik paedagogik pflege pharmazie philosophie photonik
    physik physiologie politik politikwissenschaft professur promotion promotionen prozess
    pruefungsamt psychologie rechnernetze rechtswissenschaft regelungstechnik rektorat robotik
    romanistik soziologie sport sprachen sprachwissenschaft statistik stochastik studienberatung
    studiengang studium systeme theologie theorie umwelt universitaet universitat verfahrenstechnik
    verkehr volkswirtschaft vwl werkstoffe wirtschaft wirtschaftsinformatik wissenschaft
    zentrum zoologie zulassung
    apprentissage automatique bibliotheque biologie bourses chaire chercheurs chimie concours
    departement doctorants doctorat droit ecole economie enseignement etudes etudiant etudiants
    faculte genie geologie histoire informatique inscriptions intelligence laboratoire langues
    lettres linguistique mathematiques mecanique medecine optique pharmacie philosophie physique
    psychologie rectorat robotique scolarite secretaire sociologie statistiques theologie these
    theses unite universite vision
"""
_PLACES = """
    africa amsterdam apac asia athens australia austria bangalore barcelona belgium berlin bern
    bonn bordeaux boston bremen brussels bruxelles budapest cologne copenhagen denmark deutschland
    dortmund dresden dublin duesseldorf dusseldorf edinburgh emea england espana essen eu europe
    finland france frankfurt geneva geneve genf germany graz hamburg hannover helsinki india
    ireland italy karlsruhe koeln koln latam leipzig lille linz lisbon lisboa london luxembourg
    lyon madrid manchester mannheim marseille milan milano montreal muenchen munchen munich nantes
    netherlands nice norway nuernberg oslo oesterreich poland porto portugal prague prag rome roma
    salzburg schweiz singapore spain stockholm strasbourg stuttgart suisse sweden switzerland
    toulouse toronto turin uk usa vienna warsaw wien zuerich zurich
"""
SUBJECTS = frozenset(f"{_COMPANY} {_UNIVERSITY} {_PLACES}".split())
# "phil@" and "phil.jobs@" are about a subject here, but "phil.example@" is written like a name.
_NAMES_TOO = """
    ai art austria bern dean demo dev eng essen france french future gene geo german grant hci
    help india ireland kunst law lehre logic london marke may milan nice page paris phil porto
    power prag price recht rome sport summer turin vienna winter work young
"""
NAMES_TOO = frozenset(_NAMES_TOO.split())
