"""The one list of subjects. Used by launch.py, hub.py and the app (standard library only, no side effects).

To add a subject: add an entry here, a matching block in core/config.py, and a subjects/<key>/topics.json.
"""
from __future__ import annotations

HUB_PORT = 8500

# key -> settings. "folder" is relative to the app folder: subjects/<code>-<name> for every subject.
# "papacambridge": the subject's past-paper page on PapaCambridge (Edexcel: papafy.com, PapaCambridge's Edexcel site).
# Cambridge papers are downloaded from PapaCambridge first (see sources.json of each subject).
SUBJECTS = {
    "physics": {
        "code": "0625", "name": "Physics", "board": "Cambridge", "level": "IGCSE",
        "port": 8501, "folder": "subjects/physics", "icon": "atom",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/igcse-physics-0625",
        "syllabus": "syllabuses/0625_physics_2026-2028_syllabus.pdf", "syllabus_years": "2026–2028",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-igcse-physics-0625/",
    },
    "chem_o": {
        "code": "0620", "name": "Chemistry", "board": "Cambridge", "level": "IGCSE",
        "port": 8503, "folder": "subjects/0620-chemistry", "icon": "flask",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/igcse-chemistry-0620",
        "syllabus": "syllabuses/0620_chemistry_2026-2028_syllabus.pdf", "syllabus_years": "2026–2028",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-igcse-chemistry-0620/",
    },
    "chem_edexcel_igcse": {
        "code": "4CH1", "name": "Chemistry", "board": "Edexcel", "level": "International GCSE (Linear)",
        "port": 8511, "folder": "subjects/4ch1-chemistry", "icon": "flask",
        "papacambridge": "https://www.physicsandmathstutor.com/past-papers/gcse-chemistry/edexcel-igcse-paper-1/",
        "syllabus": "syllabuses/4CH1_edexcel_igcse_chemistry_specification.pdf", "syllabus_years": "Issue 3 (2024)",
        "url": "https://qualifications.pearson.com/en/qualifications/edexcel-international-gcses/"
               "international-gcse-chemistry-2017.html",
        "pair": "chem_o",             # Edexcel equivalent of Cambridge 0620, shown next to it
    },
    "chem_edexcel_igcse_modular": {
        "code": "4XCH1", "name": "Chemistry", "board": "Edexcel", "level": "International GCSE (Modular)",
        "port": 8512, "folder": "subjects/4xch1-chemistry-modular", "icon": "flask",
        # June and November only, two units (4WCH1 / 4WCH2). First examined June 2025.
        "papacambridge": "https://britishstudentroom.com/past-papers/edexcel-igcse/chemistry/",
        "syllabus": "syllabuses/4XCH1_edexcel_igcse_chemistry_modular_specification.pdf",
        "syllabus_years": "Issue 2 (2024)",
        "url": "https://qualifications.pearson.com/en/qualifications/edexcel-international-gcses.html",
        "pair": "chem_o",             # Edexcel equivalent of Cambridge 0620 (modular route)
    },
    "bio_o": {
        "code": "0610", "name": "Biology", "board": "Cambridge", "level": "IGCSE",
        "port": 8508, "folder": "subjects/0610-biology", "icon": "leaf",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/igcse-biology-0610",
        "syllabus": "syllabuses/0610_biology_2026-2028_syllabus.pdf", "syllabus_years": "2026–2028",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-igcse-biology-0610/",
    },
    "bio_a": {
        "code": "9700", "name": "Biology", "board": "Cambridge", "level": "AS & A Level",
        "port": 8505, "folder": "subjects/9700-biology", "icon": "leaf",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/as-and-a-level-biology-9700",
        "syllabus": "syllabuses/9700_biology_2025-2027_syllabus.pdf", "syllabus_years": "2025–2027",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/"
               "cambridge-international-as-and-a-level-biology-9700/",
    },
    "chem_a": {
        "code": "9701", "name": "Chemistry", "board": "Cambridge", "level": "AS & A Level",
        "port": 8504, "folder": "subjects/9701-chemistry", "icon": "flask",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/as-and-a-level-chemistry-9701",
        "syllabus": "syllabuses/9701_chemistry_2025-2027_syllabus.pdf", "syllabus_years": "2025–2027",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/"
               "cambridge-international-as-and-a-level-chemistry-9701/",
    },
    "chem_edexcel": {
        "code": "YCH11", "name": "Chemistry", "board": "Edexcel", "level": "IAL (AS & A Level, Modular)",
        "port": 8509, "folder": "subjects/ych11-chemistry-ial", "icon": "flask",
        "papacambridge": "https://www.physicsandmathstutor.com/past-papers/a-level-chemistry/",
        "syllabus": "syllabuses/WCH11_edexcel_ial_chemistry_specification.pdf", "syllabus_years": "2018 (IAL)",
        "url": "https://qualifications.pearson.com/en/qualifications/edexcel-international-advanced-levels/"
               "chemistry-2018.html",
        "pair": "chem_a",             # Edexcel IAL equivalent of Cambridge 9701, shown next to it
    },
    "chem_edexcel_linear": {
        "code": "9CH0", "name": "Chemistry", "board": "Edexcel", "level": "AS & A Level (Linear, 9CH0 / 8CH0)",
        "port": 8510, "folder": "subjects/9ch0-chemistry-linear", "icon": "flask",
        "papacambridge": "https://www.physicsandmathstutor.com/past-papers/a-level-chemistry/",
        "syllabus": "syllabuses/9CH0_edexcel_chemistry_linear_specification.pdf", "syllabus_years": "2015 (9CH0)",
        "url": "https://qualifications.pearson.com/en/qualifications/edexcel-a-levels/chemistry-2015.html",
        "pair": "chem_a",             # Edexcel Linear A Level equivalent of Cambridge 9701
    },
    "psych_a": {
        "code": "9990", "name": "Psychology", "board": "Cambridge", "level": "AS & A Level",
        "port": 8507, "folder": "subjects/9990-psychology", "icon": "brain",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/as-and-a-level-psychology-9990",
        "syllabus": "syllabuses/9990_psychology_2027_syllabus.pdf", "syllabus_years": "2027",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/"
               "cambridge-international-as-and-a-level-psychology-9990/",
    },
    "maths_cie": {
        "code": "0580", "name": "Mathematics", "board": "Cambridge", "level": "IGCSE",
        "port": 8506, "folder": "subjects/0580-maths", "icon": "calculator",
        "papacambridge": "https://pastpapers.papacambridge.com/papers/caie/igcse-mathematics-0580",
        "syllabus": "syllabuses/0580_mathematics_2025-2027_syllabus.pdf", "syllabus_years": "2025–2027",
        "url": "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-igcse-mathematics-0580/",
    },
    "maths": {
        "code": "4MA1", "name": "Mathematics A", "board": "Edexcel", "level": "International GCSE",
        "port": 8502, "folder": "subjects/4ma1-maths", "icon": "calculator",
        "papacambridge": "https://papafy.com/edexcel/past-papers/edexcel-international-gcses/mathematics-a-4ma1-linear",
        "syllabus": "syllabuses/4MA1_mathematics_A_specification.pdf", "syllabus_years": "Issue 2 (2025)",
        "url": "https://qualifications.pearson.com/en/qualifications/edexcel-international-gcses/"
               "international-gcse-mathematics-a-2016.html",
        "pair": "maths_cie",          # Edexcel equivalent of 0580, shown next to it
    },
}


def label(key: str) -> str:
    s = SUBJECTS[key]
    return f"{s['code']} {s['name']}"
