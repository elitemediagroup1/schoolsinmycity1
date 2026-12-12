# NYC high school research selector

This script selects uncovered schools and attaches historical research leads. Use a current official program page to substantiate each claim for an individually written guide.

## Data sources

- [NYC Public Schools directory data](https://infohub.nyced.org/reports/admissions-and-enrollment/directory-data) publishes the [Fall 2024 high school workbook](https://infohub.nyced.org/docs/default-source/default-document-library/ose/fall-2024---hs-directory-data.xlsx). The workbook describes that admissions cycle. Its course names, programs and admission methods are historical. Use MySchools and current NYCPS campus sources to verify present-day details.
- The optional [Fall 2026 high school workbook](https://infohub.nyced.org/docs/default-source/default-document-library/ose/fall-2026---hs-directory-data-wgo.xlsx) describes entry in the 2026–27 school year. The city opened applications October 7, 2025, closed them December 3, 2025 and released offers March 5, 2026. Some columns describe an even earlier admissions round, so the selector excludes applicant and seat counts. Each selected campus retains its Fall 2024 fields separately from its Fall 2026 fields. [Fall 2026 timeline](https://www.schools.nyc.gov/enrollment/enroll-grade-by-grade/high-school/fall-2026-shsat-guide)
- The [current NYCPS admissions page](https://www.schools.nyc.gov/enrollment/enroll-grade-by-grade/high-school) lists the Fall 2027 intake. Its applications closed December 4, 2026 and offers are scheduled for March 3, 2027. Use the school-specific MySchools link in the output and verify every current claim against live pages. A program published for an earlier admissions cycle may have changed or ended.
- [NYC DOE Office of Organizational Data public LCGMS report](https://www.nycenet.edu/PublicApps/LCGMS.aspx) supplies the public spreadsheet. Click **Downloadable School Data in Excel Format** to export it. The export served in December 2026 is an HTML table encoded as UTF-16, with exact 12-digit codes under BEDS Number and full DBNs under ATS System Code. [The NYCPS LCGMS data dictionary](https://infohub.nyced.org/docs/default-source/default-document-library/organization-of-school-information-lcgms.pdf) defines both fields.
- [2019–20 School Locations from NYC Open Data](https://data.cityofnewyork.us/d/wg9x-4ke6) is an independent historical comparison for the DBN/BEDS pair. Download the [CSV](https://data.cityofnewyork.us/resource/wg9x-4ke6.csv?$limit=5000) without changing identifier formatting. The older attachment to NYC Open Data listing 3bkj-34v2 rounds BEDS values and is unusable.
- [NCES Common Core of Data 2024–25](https://nces.ed.gov/use-work/dataset/2024-25-common-core-data-ccd-universe-files-version-1a) matches the school year of the Fall 2024 admissions directory. Use the school directory ZIP with the `ccd_sch_029_2425` CSV and its `ST_SCHID` and `NCESSCH` columns.
- Use the latest verified nationwide directory artifact’s `remaining-k12-schools.jsonl` to select uncovered records. If the artifact supplies `state_school_id`, the selector independently compares it to the federal record.

The selector requires exact full identifiers and checks both sides for ambiguity. It excludes an archived disagreement and CCD records with closed or inactive status. The live mapping and archive have different vintages from the 2024 directory. The archive is a conflict check and its absence can occur for newer schools. School names, addresses and the components of DBNs are never used to infer a BEDS code.

## Run

Python dependencies are `openpyxl` and `lxml`.

```sh
python nyc_high_school_research.py \
  --directory fall-2024---hs-directory-data.xlsx \
  --directory-2026 fall-2026---hs-directory-data-wgo.xlsx \
  --lcgms LCGMS_SchoolData.xls \
  --archive school-locations-2019-20.csv \
  --ccd ccd_sch_029_2425.zip \
  --coverage remaining-k12-schools.jsonl \
  > nyc-high-school-research.jsonl

python -m unittest discover -s . -p 'test_*.py'
```

With the 2026-12-11 LCGMS export, the Fall 2024 directory had 452 schools. Of these, 393 matched uncovered NCES records, one conflicted with the historical cross-reference, 10 lacked unique LCGMS mappings and 48 were outside the pending queue. These counts are research coverage.

The optional later workbook added separate research fields and a DBN match for 392 of the 393 selected records. A uniquely matched later row may improve the MySchools link. It does not add schools to the matched 2024–25 cohort or certify that a program stayed available. Orchard Collegiate Academy (`01M292`, `360007605614`) is one verified example with a working [DBN-based MySchools page](https://www.myschools.nyc/en/schools/high-school/01M292/).
