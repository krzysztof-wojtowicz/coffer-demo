# legal-knowledge Specification

## Purpose

A local knowledge base of Polish acts on taxes and investment accounts, split into citable passages with versions and effective dates, searchable offline so Stocky can answer legal questions from the current law.

## Requirements

### Requirement: Corpus of acts
The knowledge base SHALL hold the PIT act, the IKE/IKZE act, the OKI act and the PPK act, split into passages by article, or by paragraph when an article is long. Each passage SHALL keep:
- the act's title and Dziennik Ustaw reference
- its unit (for example "art. 30a ust. 1 pkt 2")
- the version date and the dates it is in force from and to
- the source URL in ISAP

#### Scenario: Passage metadata
- **WHEN** the passage with art. 30a of the PIT act is retrieved
- **THEN** it carries the act title, its Dziennik Ustaw reference, the unit, the version date, the date it is in force from, and an ISAP link

### Requirement: Search in force on a date
Search SHALL return the passages most relevant to a question, at most 8, combining meaning and exact wording. Only passages in force on the requested date SHALL be considered; the date is today unless one is given. It SHALL run locally, with no internet.

#### Scenario: Act not yet in force
- **WHEN** someone searches "osobiste konto inwestycyjne limit wpłat" for 2026-12-19
- **THEN** no OKI passage is returned, because the OKI act is in force from 2027-01-01

#### Scenario: Same question for a future date
- **WHEN** the same search is made for 2027-03-01
- **THEN** OKI passages are returned with their units and the 2027-01-01 effective date

#### Scenario: Offline search
- **WHEN** the internet is unavailable
- **THEN** search still returns results

### Requirement: Corpus refresh
A refresh command SHALL build the knowledge base from a manifest that lists every kept version of each act. A version that is new or whose text changed SHALL be (re)built; a version with unchanged text SHALL be left as it is. A version SHALL stay in force until the next version's start date unless the manifest gives an end date. The command SHALL report the acts, versions and passages it processed.

#### Scenario: Unchanged sources
- **WHEN** the refresh runs twice with the same manifest and texts
- **THEN** the second run adds no versions, re-embeds nothing, and reports every act as unchanged

#### Scenario: New version of an act
- **WHEN** a new version of the PIT act is added to the manifest with a later in-force date
- **THEN** the new version is added, the old version's passages stay searchable for dates before the new version's start date, and the report lists the new version
