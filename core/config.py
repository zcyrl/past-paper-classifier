"""Paths and shared settings.

The app serves more than one subject. The launcher sets CLASSIFIER_SUBJECT:
  physics (default)  -> Cambridge IGCSE Physics 0625, files in subjects/physics/ (data/, topics.json, ...)
  maths              -> Edexcel International GCSE Maths 4MA1, files in subjects/4ma1-maths/
  chem_o             -> Cambridge IGCSE Chemistry 0620 (same paper layout as 0625), files in subjects/0620-chemistry/
  bio_o              -> Cambridge IGCSE Biology 0610 (same paper layout as 0625), files in subjects/0610-biology/
  chem_a             -> Cambridge AS & A Level Chemistry 9701, files in subjects/9701-chemistry/
  chem_edexcel       -> Edexcel International AS & A Level Chemistry (XCH11/YCH11, WCH11–WCH16), files in subjects/ych11-chemistry-ial/
  chem_edexcel_linear -> Edexcel GCE A Level Chemistry Linear (9CH0 / AS 8CH0), files in subjects/9ch0-chemistry-linear/
  chem_edexcel_igcse -> Edexcel International GCSE Chemistry 4CH1 (Papers 1C and 2C), files in subjects/4ch1-chemistry/
  chem_edexcel_igcse_modular -> Edexcel International GCSE Chemistry (Modular) 4XCH1 (Units 4WCH1 and 4WCH2), files in subjects/4xch1-chemistry-modular/
  bio_a              -> Cambridge AS & A Level Biology 9700 (same paper layout as 9701), files in subjects/9700-biology/
  psych_a            -> Cambridge AS & A Level Psychology 9990 (Papers 1–4), files in subjects/9990-psychology/
  maths_cie          -> Cambridge IGCSE Mathematics 0580 (Extended Papers 2 and 4), files in subjects/0580-maths/
Each subject has its own papers, database, topics and output, so they never mix.
The list of subjects (codes, ports, syllabus files) lives in core/subjects.py.
"""
import os
from pathlib import Path

from .subjects import SUBJECTS, HUB_PORT

ROOT = Path(__file__).resolve().parent.parent
SUBJECT = os.environ.get("CLASSIFIER_SUBJECT", "physics").strip().lower()
if SUBJECT not in SUBJECTS:
    SUBJECT = "physics"
INFO = SUBJECTS[SUBJECT]
CHEMISTRY = SUBJECT in ("chem_o", "chem_a", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse",
                        "chem_edexcel_igcse_modular")   # periodic table / data pages to skip
EDEXCEL = SUBJECT in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse",
                      "chem_edexcel_igcse_modular")   # Pearson Edexcel PDFs & boundaries
CIE_CATEGORIES = SUBJECT in ("chem_o", "bio_o", "chem_a", "bio_a", "psych_a", "maths_cie")   # Cambridge, paper type chosen in the app
CIE_COMPONENTS = SUBJECT in ("chem_a", "bio_a", "psych_a", "maths_cie")             # files named by paper + variant (9701 style)
SYLLABUS_PDF = ROOT / INFO["syllabus"]

# Cambridge A Level chemistry only: which paper numbers belong to each paper type, which variants each session has,
CATEGORY_PAPERS = {}
VARIANTS = {}
SINGLE_VARIANT_BEFORE = 0
SECTION_LETTERS = False          # O Level Paper 2 numbers its questions A1, A2 ... B6, B7

BASE = (ROOT / INFO["folder"]).resolve()
DATA = BASE / "data"
PAPERS = DATA / "papers"          # downloaded / dropped-in PDFs (qp + ms)
OUTPUT = BASE / "output"          # generated booklets
CACHE = DATA / "cache"            # preview images
DB_PATH = DATA / "classifier.db"
TOPICS_FILE = BASE / "topics.json"
SOURCES_FILE = BASE / "sources.json"
SETTINGS_FILE = BASE / "settings.json"

for p in (DATA, PAPERS, OUTPUT, CACHE):
    p.mkdir(parents=True, exist_ok=True)

if SUBJECT == "maths":
    SYLLABUS = "4MA1"
    SESSION_CODES = {"j": "Jan", "s": "Jun", "w": "Nov"}
    SESSION_NAMES = {"j": "January", "s": "May/June", "w": "November"}
    SESSION_ORDER = {"j": 0, "s": 1, "w": 2}
    CATEGORIES = ["theory"]
    CATEGORY_LABELS = {"theory": "Higher tier (1H / 2H, incl. R papers)"}
    PROFILE = {
        "app_title": "4MA1 Maths Classifier",
        "subject_title": "Edexcel IGCSE Maths 4MA1",
        "booklet_title": "IGCSE Maths 4MA1",
        "file_prefix": "4MA1",
        "paper_word": {"theory": "Questions"},
        "kind_line": {"theory": "Edexcel International GCSE Maths A  •  Higher tier Papers 1H & 2H"},
        "years_range": (2017, 2026),
        "years_default": (2019, 2025),
        # Each unit is its own booklet only with a 1H / 2H topics file (one that has "twins"); the syllabus-based
        # topics file uses normal topic booklets. See app.py (Build page).
        "booklet_by_unit": False,
        "example_name": "4ma1-1h-que-20230520.pdf (Pearson name) or 4ma1_1h_s23_qp.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_4ma1",
        "classify_sample": "Solve the simultaneous equations 3x + 2y = 7 and x - y = 4",
    }
elif SUBJECT == "chem_o":
    # Cambridge IGCSE Chemistry 0620: same paper layout as Physics 0625
    SYLLABUS = "0620"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["theory", "mcq"]
    CATEGORY_LABELS = {"mcq": "Multiple choice (P1 ≤2015 / P2 2016+)",
                       "theory": "Theory (P3 ≤2015 / P4 2016+)"}
    PROFILE = {
        "app_title": "0620 Chemistry Classifier",
        "subject_title": "IGCSE Chemistry 0620",
        "booklet_title": "IGCSE Chemistry 0620",
        "file_prefix": "0620",
        "paper_word": {"mcq": "MCQ", "theory": "Theory"},
        "kind_line": {"mcq": "Multiple choice  •  Paper 1 (2010–2015) / Paper 2 (2016+)",
                      "theory": "Theory  •  Paper 3 (2010–2015) / Paper 4 (2016+)"},
        "years_range": (2010, 2026),
        "years_default": (2016, 2025),
        "booklet_by_unit": False,
        "example_name": "0620_s19_qp_42.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_0620",
        "classify_sample": "Describe how the rate of reaction changes when the marble chips are powdered.",
    }
elif SUBJECT == "bio_o":
    # Cambridge IGCSE Biology 0610: same paper layout as Physics 0625 and Chemistry 0620
    SYLLABUS = "0610"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["theory", "mcq"]
    CATEGORY_LABELS = {"mcq": "Multiple choice (P1 ≤2015 / P2 2016+)",
                       "theory": "Theory (P3 ≤2015 / P4 2016+)"}
    PROFILE = {
        "app_title": "0610 Biology Classifier",
        "subject_title": "IGCSE Biology 0610",
        "booklet_title": "IGCSE Biology 0610",
        "file_prefix": "0610",
        "paper_word": {"mcq": "MCQ", "theory": "Theory"},
        "kind_line": {"mcq": "Multiple choice  •  Paper 1 (2010–2015) / Paper 2 (2016+)",
                      "theory": "Theory  •  Paper 3 (2010–2015) / Paper 4 (2016+)"},
        "years_range": (2010, 2026),
        "years_default": (2016, 2025),
        "booklet_by_unit": False,
        "example_name": "0610_s19_qp_42.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_0610",
        "classify_sample": "Explain how water moves from the soil into a root hair cell and up the xylem.",
    }
elif SUBJECT == "chem_a":
    SYLLABUS = "9701"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["as", "a2", "mcq"]
    CATEGORY_LABELS = {"mcq": "Multiple choice (Paper 1, AS)", "as": "AS theory (Paper 2)",
                       "a2": "A Level theory (Paper 4)"}
    CATEGORY_PAPERS = {"mcq": [1], "as": [2], "a2": [4]}
    VARIANTS = {"m": [2], "s": [1, 2, 3], "w": [1, 2, 3]}
    PROFILE = {
        "app_title": "9701 Chemistry Classifier",
        "subject_title": "AS & A Level Chemistry 9701",
        "booklet_title": "A Level Chemistry 9701",
        "file_prefix": "9701",
        "paper_word": {"mcq": "MCQ", "as": "AS Theory", "a2": "A2 Theory"},
        "kind_line": {"mcq": "Cambridge AS & A Level Chemistry  •  Paper 1 Multiple choice",
                      "as": "Cambridge AS & A Level Chemistry  •  Paper 2 AS structured questions",
                      "a2": "Cambridge AS & A Level Chemistry  •  Paper 4 A Level structured questions"},
        "years_range": (2010, 2026),
        "years_default": (2016, 2025),
        "booklet_by_unit": False,
        "example_name": "9701_s19_qp_42.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_9701",
        "classify_sample": "Construct a Born-Haber cycle and calculate the lattice energy of magnesium oxide.",
    }
elif SUBJECT == "chem_edexcel":
    # Pearson Edexcel International AS & A Level (IAL) Chemistry (XCH11 / YCH11, 2018 spec, Units WCH11–WCH16)
    SYLLABUS = "YCH11"
    SESSION_CODES = {"j": "Jan", "s": "Jun", "w": "Oct"}
    SESSION_NAMES = {"j": "January", "s": "June", "w": "October"}
    SESSION_ORDER = {"j": 0, "s": 1, "w": 2}
    CATEGORIES = ["u1", "u2", "u3", "u4", "u5", "u6", "lin"]
    CATEGORY_LABELS = {
        "lin": "Borrowed from 9CH0 / 8CH0 (Linear) — pre-2019 questions for the same topics",
        "u1": "Unit 1 · Structure, Bonding & Intro Organic (WCH11, IAS)",
        "u2": "Unit 2 · Energetics, Groups 1/2/7 & Organic (WCH12, IAS)",
        "u3": "Unit 3 · Practical Skills in Chemistry I (WCH13, IAS)",
        "u4": "Unit 4 · Rates, Equilibria & Further Organic (WCH14, IA2)",
        "u5": "Unit 5 · Transition Metals & Organic Nitrogen (WCH15, IA2)",
        "u6": "Unit 6 · Practical Skills in Chemistry II (WCH16, IA2)",
    }
    PROFILE = {
        "app_title": "YCH11 Edexcel IAL Chemistry Classifier",
        "subject_title": "Edexcel IAL Chemistry (WCH11–WCH16)",
        "booklet_title": "Edexcel IAL Chemistry",
        "file_prefix": "WCH11",
        "paper_word": {
            "u1": "Unit 1", "u2": "Unit 2", "u3": "Unit 3",
            "u4": "Unit 4", "u5": "Unit 5", "u6": "Unit 6",
            "lin": "Linear 9CH0",
        },
        "kind_line": {
            "lin": "Edexcel A Level Chemistry 9CH0 / AS 8CH0  •  linear papers used as a source for the IAL topics",
            "u1": "Edexcel IAL Chemistry  •  Unit 1 (WCH11) Structure, Bonding & Intro Organic",
            "u2": "Edexcel IAL Chemistry  •  Unit 2 (WCH12) Energetics, Groups 1, 2 & 7, Halogenoalkanes & Alcohols",
            "u3": "Edexcel IAL Chemistry  •  Unit 3 (WCH13) Practical Skills in Chemistry I",
            "u4": "Edexcel IAL Chemistry  •  Unit 4 (WCH14) Rates, Equilibria & Further Organic Chemistry",
            "u5": "Edexcel IAL Chemistry  •  Unit 5 (WCH15) Transition Metals & Organic Nitrogen Chemistry",
            "u6": "Edexcel IAL Chemistry  •  Unit 6 (WCH16) Practical Skills in Chemistry II",
        },
        "years_range": (2016, 2026),
        "years_default": (2019, 2025),
        "booklet_by_unit": False,
        "example_name": "wch11_s23_qp.pdf or June 2023 (IAL) QP.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_wch11",
        "classify_sample": "Construct a Born-Haber cycle for calcium chloride and calculate the lattice energy.",
    }
elif SUBJECT == "chem_edexcel_linear":
    # Pearson Edexcel GCE A Level Chemistry Linear (9CH0 Papers 1-3, plus AS 8CH0 Papers 1-2, 2015 specification)
    SYLLABUS = "9CH0"
    SESSION_CODES = {"s": "Jun"}
    SESSION_NAMES = {"s": "May/June"}
    SESSION_ORDER = {"s": 0}
    CATEGORIES = ["p1", "p2", "p3", "as1", "as2"]
    CATEGORY_LABELS = {
        "p1": "Paper 1 · Advanced Inorganic & Physical (9CH0/01)",
        "p2": "Paper 2 · Advanced Organic & Physical (9CH0/02)",
        "p3": "Paper 3 · General & Practical Principles (9CH0/03)",
        "as1": "AS Paper 1 · Core Inorganic & Physical (8CH0/01)",
        "as2": "AS Paper 2 · Core Organic & Physical (8CH0/02)",
    }
    PROFILE = {
        "app_title": "9CH0 Edexcel Chemistry Classifier",
        "subject_title": "Edexcel A Level Chemistry (9CH0 / 8CH0)",
        "booklet_title": "Edexcel A Level Chemistry 9CH0",
        "file_prefix": "9CH0",
        "paper_word": {
            "p1": "Paper 1", "p2": "Paper 2", "p3": "Paper 3",
            "as1": "AS Paper 1", "as2": "AS Paper 2",
        },
        "kind_line": {
            "p1": "Edexcel A Level Chemistry 9CH0  •  Paper 1 (9CH0/01) Advanced Inorganic & Physical",
            "p2": "Edexcel A Level Chemistry 9CH0  •  Paper 2 (9CH0/02) Advanced Organic & Physical",
            "p3": "Edexcel A Level Chemistry 9CH0  •  Paper 3 (9CH0/03) General & Practical Principles",
            "as1": "Edexcel AS Chemistry 8CH0  •  Paper 1 (8CH0/01) Core Inorganic & Physical",
            "as2": "Edexcel AS Chemistry 8CH0  •  Paper 2 (8CH0/02) Core Organic & Physical",
        },
        "years_range": (2016, 2026),
        "years_default": (2017, 2025),
        "booklet_by_unit": False,
        "example_name": "9ch0_1_s23_qp.pdf or June 2023 QP - Paper 1 Edexcel Chemistry A-level.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_9ch0",
        "classify_sample": "Construct a Born-Haber cycle for calcium chloride and calculate the lattice energy.",
    }
elif SUBJECT == "chem_edexcel_igcse":
    # Pearson Edexcel International GCSE Chemistry (9-1) 4CH1: Paper 1C (2 h, 110 marks, core content, also the
    # Double Award 4SD0/1C paper) and Paper 2C (1 h 15, 70 marks, all content incl. the Chemistry-only 'C' statements).
    # Each has an R version sat in some time zones. First examined June 2019.
    SYLLABUS = "4CH1"
    SESSION_CODES = {"j": "Jan", "s": "Jun", "w": "Nov"}
    SESSION_NAMES = {"j": "January", "s": "May/June", "w": "November"}
    SESSION_ORDER = {"j": 0, "s": 1, "w": 2}
    CATEGORIES = ["p1", "p2"]
    CATEGORY_LABELS = {
        "p1": "Paper 1C (4CH1/1C, incl. 1CR)",
        "p2": "Paper 2C (4CH1/2C, incl. 2CR)",
    }
    PROFILE = {
        "app_title": "4CH1 Edexcel Chemistry Classifier",
        "subject_title": "Edexcel International GCSE Chemistry 4CH1",
        "booklet_title": "IGCSE Chemistry 4CH1",
        "file_prefix": "4CH1",
        "paper_word": {"p1": "Paper 1C", "p2": "Paper 2C"},
        "kind_line": {
            "p1": "Edexcel International GCSE Chemistry 4CH1  •  Paper 1C (incl. 1CR)",
            "p2": "Edexcel International GCSE Chemistry 4CH1  •  Paper 2C (incl. 2CR)",
        },
        "years_range": (2019, 2026),
        "years_default": (2019, 2025),
        "booklet_by_unit": False,
        "example_name": "4ch1_1c_s24_qp.pdf or June 2024 QP.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_4ch1",
        "classify_sample": "Describe how to prepare a pure, dry sample of copper(II) sulfate crystals from copper(II) oxide.",
    }
elif SUBJECT == "chem_edexcel_igcse_modular":
    # Pearson Edexcel International GCSE Chemistry (Modular) 4XCH1: Unit 1 (4WCH1/1C) and Unit 2 (4WCH2/1C),
    # 90 marks each, June and November only, first examined June 2025. The content is the same as the linear
    # 4CH1 but split into Part 1 / Part 2 of each of the four chemistry areas (see the specification, pages 9-10).
    # Category "lin" holds 4CH1 linear papers borrowed as a question source (there are almost no 4XCH1 papers yet).
    SYLLABUS = "4XCH1"
    SESSION_CODES = {"j": "Jan", "s": "Jun", "w": "Nov"}
    SESSION_NAMES = {"j": "January", "s": "May/June", "w": "November"}
    SESSION_ORDER = {"j": 0, "s": 1, "w": 2}
    CATEGORIES = ["u1", "u2", "lin"]
    CATEGORY_LABELS = {
        "u1": "Unit 1 (4WCH1/1C) Principles, Inorganic, Physical & Organic — Part 1",
        "u2": "Unit 2 (4WCH2/1C) Principles, Inorganic, Physical & Organic — Part 2",
        "lin": "Borrowed from 4CH1 (Linear) — questions for the same topics",
    }
    PROFILE = {
        "app_title": "4XCH1 Edexcel Chemistry (Modular) Classifier",
        "subject_title": "Edexcel International GCSE Chemistry (Modular) 4XCH1",
        "booklet_title": "IGCSE Chemistry 4XCH1 (Modular)",
        "file_prefix": "4XCH1",
        "paper_word": {"u1": "Unit 1", "u2": "Unit 2", "lin": "Modular"},
        "kind_line": {
            "u1": "Edexcel IGCSE Chemistry (Modular)  •  Unit 1 (4WCH1/1C)",
            "u2": "Edexcel IGCSE Chemistry (Modular)  •  Unit 2 (4WCH2/1C)",
            "lin": "Edexcel IGCSE Chemistry 4CH1  •  linear papers used as a source for the modular topics",
        },
        "years_range": (2019, 2027),
        "years_default": (2019, 2026),
        "booklet_by_unit": False,
        "example_name": "4wch1_s25_qp.pdf or 4ch1_1c_s24_qp.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_4xch1",
        "classify_sample": "Describe how to prepare a pure, dry sample of copper(II) sulfate crystals from copper(II) oxide.",
    }
elif SUBJECT == "bio_a":
    # Cambridge AS & A Level Biology 9700: same paper layout as 9701
    SYLLABUS = "9700"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["as", "a2", "mcq"]
    CATEGORY_LABELS = {"mcq": "Multiple choice (Paper 1, AS)", "as": "AS theory (Paper 2)",
                       "a2": "A Level theory (Paper 4)"}
    CATEGORY_PAPERS = {"mcq": [1], "as": [2], "a2": [4]}
    VARIANTS = {"m": [2], "s": [1, 2, 3], "w": [1, 2, 3]}
    PROFILE = {
        "app_title": "9700 Biology Classifier",
        "subject_title": "AS & A Level Biology 9700",
        "booklet_title": "A Level Biology 9700",
        "file_prefix": "9700",
        "paper_word": {"mcq": "MCQ", "as": "AS Theory", "a2": "A2 Theory"},
        "kind_line": {"mcq": "Cambridge AS & A Level Biology  •  Paper 1 Multiple choice",
                      "as": "Cambridge AS & A Level Biology  •  Paper 2 AS structured questions",
                      "a2": "Cambridge AS & A Level Biology  •  Paper 4 A Level structured questions"},
        "years_range": (2010, 2026),
        "years_default": (2016, 2025),
        "booklet_by_unit": False,
        "example_name": "9700_s19_qp_42.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_9700",
        "classify_sample": "Explain how the countercurrent multiplier in the loop of Henle concentrates urine.",
    }
elif SUBJECT == "psych_a":
    # Cambridge AS & A Level Psychology 9990: Papers 1 & 2 (AS) and Papers 3 & 4 (A Level), first examined in 2018.
    SYLLABUS = "9990"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["p1", "p2", "p3", "p4"]
    CATEGORY_LABELS = {
        "p1": "Paper 1 Approaches & debates (AS)",
        "p2": "Paper 2 Research methods (AS)",
        "p3": "Paper 3 Specialist options: debates (A Level)",
        "p4": "Paper 4 Specialist options: application (A Level)",
    }
    CATEGORY_PAPERS = {"p1": [1], "p2": [2], "p3": [3], "p4": [4]}
    VARIANTS = {"m": [2], "s": [1, 2, 3], "w": [1, 2, 3]}
    PROFILE = {
        "app_title": "9990 Psychology Classifier",
        "subject_title": "AS & A Level Psychology 9990",
        "booklet_title": "A Level Psychology 9990",
        "file_prefix": "9990",
        "paper_word": {"p1": "Paper 1", "p2": "Paper 2", "p3": "Paper 3", "p4": "Paper 4"},
        "kind_line": {
            "p1": "Cambridge AS & A Level Psychology  •  Paper 1 Approaches, Issues and Debates",
            "p2": "Cambridge AS & A Level Psychology  •  Paper 2 Research Methods",
            "p3": "Cambridge AS & A Level Psychology  •  Paper 3 Specialist Options: Approaches, Issues and Debates",
            "p4": "Cambridge AS & A Level Psychology  •  Paper 4 Specialist Options: Application and Research Methods",
        },
        "years_range": (2018, 2026),
        "years_default": (2018, 2026),
        "booklet_by_unit": False,
        "example_name": "9990_s24_qp_12.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_9990",
        "classify_sample": "From the study by Milgram (obedience), outline two ethical guidelines that were broken.",
    }
elif SUBJECT == "maths_cie":
    # Cambridge IGCSE Mathematics 0580, Extended tier: Paper 2 (non-calculator from 2025, short answers before)
    # and Paper 4 (calculator, structured). Core papers 1 and 3 are not used.
    SYLLABUS = "0580"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["p4", "p2"]
    CATEGORY_LABELS = {"p2": "Paper 2 (Extended, non-calculator from 2025)", "p4": "Paper 4 (Extended, calculator)"}
    CATEGORY_PAPERS = {"p2": [2], "p4": [4]}
    VARIANTS = {"m": [2], "s": [1, 2, 3], "w": [1, 2, 3]}
    PROFILE = {
        "app_title": "0580 Maths Classifier",
        "subject_title": "IGCSE Mathematics 0580",
        "booklet_title": "IGCSE Mathematics 0580",
        "file_prefix": "0580",
        "paper_word": {"p2": "Paper 2", "p4": "Paper 4"},
        "kind_line": {"p2": "Cambridge IGCSE Mathematics  •  Paper 2 Extended",
                      "p4": "Cambridge IGCSE Mathematics  •  Paper 4 Extended"},
        "years_range": (2010, 2026),
        "years_default": (2018, 2025),
        "booklet_by_unit": False,
        "example_name": "0580_s19_qp_42.pdf",
        "qr_placeholder": "https://omaradel77.github.io/ms_0580",
        "classify_sample": "Find the equation of the line perpendicular to y = 2x + 3 that passes through (4, 1).",
    }
else:
    SYLLABUS = "0625"
    SESSION_CODES = {"m": "F/M", "s": "M/J", "w": "O/N"}
    SESSION_NAMES = {"m": "Feb/March", "s": "May/June", "w": "Oct/Nov"}
    SESSION_ORDER = {"m": 0, "s": 1, "w": 2}
    CATEGORIES = ["theory", "mcq"]
    CATEGORY_LABELS = {"mcq": "Multiple choice (P1 ≤2015 / P2 2016+)",
                       "theory": "Theory (P3 ≤2015 / P4 2016+)"}
    PROFILE = {
        "app_title": "0625 Classifier",
        "subject_title": "IGCSE Physics 0625",
        "booklet_title": "IGCSE Physics 0625",
        "file_prefix": "0625",
        "paper_word": {"mcq": "MCQ", "theory": "Theory"},
        "kind_line": {"mcq": "Multiple choice  •  Paper 1 (2010–2015) / Paper 2 (2016+)",
                      "theory": "Theory  •  Paper 3 (2010–2015) / Paper 4 (2016+)"},
        "years_range": (2010, 2026),
        "years_default": (2010, 2020),
        "booklet_by_unit": False,
        "example_name": "0625_s17_qp_42.pdf",
        "qr_placeholder": "https://your-site.com/ms/0625",
        "classify_sample": "A ball is dropped and reaches terminal velocity.",
    }

# Brand colour (matches the teal of the contents pages)
BRAND_RGB = (0.0, 0.53, 0.72)


# ---------------------------------------------------------------- every paper in the syllabus
# The current syllabuses list these components (see syllabuses/). Each one is a paper type in the app: it can be
# downloaded, processed, reviewed and built into its own classified booklet. DEFAULT_CATEGORIES are pre-selected.
PAPER_VARIANTS = {}          # paper number -> {session: variants} where a paper has more variants than VARIANTS
if SUBJECT in ("physics", "chem_o", "bio_o"):
    # 2016+: P1 Core MCQ, P2 Extended MCQ, P3 Core theory, P4 Extended theory, P5 Practical, P6 Alternative to practical
    # 2010-2015: P1 MCQ, P2 Core theory, P3 Extended theory, P5 Practical, P6 Alternative to practical
    CATEGORIES = ["theory", "mcq", "theory_core", "mcq_core", "atp", "practical"]
    DEFAULT_CATEGORIES = ["theory", "mcq"]
    CATEGORY_LABELS = {
        "theory": "Paper 4 Theory, Extended (Paper 3 up to 2015)",
        "mcq": "Paper 2 Multiple choice, Extended (Paper 1 up to 2015)",
        "theory_core": "Paper 3 Theory, Core (Paper 2 up to 2015)",
        "mcq_core": "Paper 1 Multiple choice, Core (from 2016)",
        "atp": "Paper 6 Alternative to practical",
        "practical": "Paper 5 Practical test",
    }
    PROFILE["paper_word"].update({"theory_core": "Core Theory", "mcq_core": "Core MCQ", "atp": "ATP",
                                  "practical": "Practical"})
    PROFILE["kind_line"].update({
        "theory_core": "Theory (Core)  •  Paper 2 (2010–2015) / Paper 3 (2016+)",
        "mcq_core": "Multiple choice (Core)  •  Paper 1 (2016+)",
        "atp": "Alternative to practical  •  Paper 6",
        "practical": "Practical test  •  Paper 5",
    })
elif SUBJECT in ("chem_a", "bio_a"):
    CATEGORIES = ["as", "a2", "mcq", "prac", "pae"]
    DEFAULT_CATEGORIES = ["as", "a2", "mcq"]
    CATEGORY_PAPERS = {**CATEGORY_PAPERS, "prac": [3], "pae": [5]}
    PAPER_VARIANTS = {3: {"m": [2, 3, 4], "s": [1, 2, 3, 4, 5], "w": [1, 2, 3, 4, 5]}}   # practical: many variants
    CATEGORY_LABELS = {**CATEGORY_LABELS, "prac": "Advanced practical skills (Paper 3, AS)",
                       "pae": "Planning, analysis and evaluation (Paper 5, A Level)"}
    _subj = "Chemistry" if SUBJECT == "chem_a" else "Biology"
    PROFILE["paper_word"].update({"prac": "Practical", "pae": "Planning"})
    PROFILE["kind_line"].update({
        "prac": f"Cambridge AS & A Level {_subj}  •  Paper 3 Advanced practical skills",
        "pae": f"Cambridge AS & A Level {_subj}  •  Paper 5 Planning, analysis and evaluation",
    })
elif SUBJECT == "maths_cie":
    CATEGORIES = ["p4", "p2", "p3", "p1"]
    DEFAULT_CATEGORIES = ["p4", "p2"]
    CATEGORY_PAPERS = {"p1": [1], "p2": [2], "p3": [3], "p4": [4]}
    CATEGORY_LABELS = {"p4": "Paper 4 Extended, calculator", "p2": "Paper 2 Extended, non-calculator",
                       "p3": "Paper 3 Core, calculator", "p1": "Paper 1 Core, non-calculator"}
    PROFILE["paper_word"].update({"p1": "Paper 1", "p3": "Paper 3"})
    PROFILE["kind_line"].update({"p1": "Cambridge IGCSE Mathematics  •  Paper 1 Core",
                                 "p3": "Cambridge IGCSE Mathematics  •  Paper 3 Core"})
elif SUBJECT == "chem_edexcel":
    DEFAULT_CATEGORIES = ["u1", "u2", "u4", "u5"]
elif SUBJECT == "chem_edexcel_linear":
    DEFAULT_CATEGORIES = ["p1", "p2", "p3"]
elif SUBJECT == "chem_edexcel_igcse":
    DEFAULT_CATEGORIES = ["p1", "p2"]
elif SUBJECT == "chem_edexcel_igcse_modular":
    DEFAULT_CATEGORIES = ["u1", "u2"]
elif SUBJECT == "maths":
    CATEGORIES = ["theory", "foundation"]
    DEFAULT_CATEGORIES = ["theory"]
    CATEGORY_LABELS = {"theory": "Higher tier (1H, 2H and the R papers)",
                       "foundation": "Foundation tier (1F, 2F and the R papers)"}
    PROFILE["paper_word"].update({"theory": "Higher", "foundation": "Foundation"})
    PROFILE["kind_line"].update({"theory": "Edexcel International GCSE Maths A  •  Higher tier Papers 1H & 2H",
                                 "foundation": "Edexcel International GCSE Maths A  •  Foundation tier Papers 1F & 2F"})
else:
    DEFAULT_CATEGORIES = list(CATEGORIES)
CIE_CATEGORIES = SUBJECT != "maths"          # every subject except 4MA1 picks its paper types from CATEGORIES in the app


def is_mcq(category) -> bool:
    """Multiple-choice paper types (answer key in the mark scheme, 40 questions)."""
    return str(category or "").startswith("mcq")
