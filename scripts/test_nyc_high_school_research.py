import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

from nyc_high_school_research import (
    DIRECTORY_2026_SOURCE, MYSCHOOLS, ccd_index, directory_rows, exact_pairs, select,
)


def census(beds, nces, status="Open"):
    return {
        "ST_SCHID": f"NY-310200010000-{beds}",
        "NCESSCH": nces,
        "UPDATED_STATUS_TEXT": status,
    }


class NYCResearchTest(unittest.TestCase):
    def test_full_precision_and_bidirectional_uniqueness(self):
        self.assertEqual(
            exact_pairs(
                [
                    ("02M475", "310200011475"),
                    ("02M475", "310200011475"),
                    ("02M476", "310200011476"),
                    ("02M477", "310200011476"),
                    ("02M478", "3.102E+11"),
                    ("02M479", "310200011479"),
                    ("02M479", "310200011480"),
                ]
            ),
            {"02M475": "310200011475"},
        )

    def test_ccd_drops_duplicates_and_inactive(self):
        rows = [
            census("310200011475", "360007702877"),
            census("310200011476", "360007702878", "Closed"),
            census("310200011477", "360007702879"),
            census("310200011477", "360007702880"),
            census("310200011478", "360007702881"),
            census("310200011479", "360007702881"),
        ]
        self.assertEqual(set(ccd_index(rows)), {"310200011475"})

    def test_research_lead_preserves_scope_and_vintage(self):
        school = {
            "dbn": "02M475",
            "program1": "Research",
            "method1": "An admissions method",
            "url": "https://www.myschools.nyc/en/schools/high-school/12345",
            "total_applicants1": 500,
        }
        federal = census("310200011475", "360007702877")
        queued = {
            "nces_id": "360007702877",
            "id": "public-360007702877",
            "route": "/example/#school-public-360007702877",
            "name": "Stuyvesant High School",
            "state_school_id": federal["ST_SCHID"],
        }
        mapping = {"02M475": "310200011475"}
        ccd = ccd_index([federal])
        selected = list(select([school], mapping, mapping, ccd, [queued]))
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["id"], queued["id"])
        self.assertEqual(selected[0]["historic_research_fields"], {
            "program1": "Research", "method1": "An admissions method"
        })
        self.assertIn("historical", selected[0]["directory_vintage"])
        self.assertEqual(list(select(
            [school], mapping, {"02M475": "310200011476"}, ccd, [queued]
        )), [])
        self.assertEqual(list(select(
            [school], mapping, mapping, ccd,
            [dict(queued, state_school_id="NY-310200010000-310200011476")]
        )), [])
        self.assertEqual(list(select([school], mapping, mapping, ccd, [])), [])

    def test_optional_workbook_keeps_cycles_separate(self):
        mapping = {"02M475": "310200011475"}
        federal = census("310200011475", "360007702877")
        base = {"dbn": "02M475", "program1": "Earlier program", "url": MYSCHOOLS + "12345"}
        later = {"dbn": "02M475", "program1": "Later program", "url": MYSCHOOLS + "02M475"}
        queued = {"nces_id": "360007702877", "id": "public-360007702877",
                  "name": "Stuyvesant High School", "route": "/example/"}
        args = ([base], mapping, mapping, ccd_index([federal]), [queued])
        row, = select(*args, later_directory=[later])
        self.assertEqual(row["historic_research_fields"]["program1"], "Earlier program")
        newer = row["fall_2026_admissions_directory"]
        self.assertEqual(newer["research_fields"]["program1"], "Later program")
        self.assertEqual(newer["source_url"], DIRECTORY_2026_SOURCE)
        self.assertEqual(newer["entry_school_year"], "2026-2027")
        self.assertEqual(row["current_verification_url"], MYSCHOOLS + "02M475/")
        duplicate, = select(*args, later_directory=[later, later])
        self.assertNotIn("fall_2026_admissions_directory", duplicate)
        mismatched, = select(*args, later_directory=[dict(later, url=MYSCHOOLS + "02M476")])
        self.assertEqual(mismatched["current_verification_url"], base["url"])

    def test_rejects_mislabeled_workbook(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.xlsx"
            workbook = Workbook()
            workbook.active.title = "Notes"
            workbook.active.append(["This covers Fall 2026 High School Admissions."])
            data = workbook.create_sheet("Data")
            data.append(["dbn", "school_name", "url"])
            data.append(["02M475", "Stuyvesant High School", MYSCHOOLS + "02M475"])
            workbook.save(path)
            self.assertEqual(list(directory_rows(path, 2026))[0]["dbn"], "02M475")
            with self.assertRaisesRegex(ValueError, "Fall 2024"):
                list(directory_rows(path))


if __name__ == "__main__":
    unittest.main()
