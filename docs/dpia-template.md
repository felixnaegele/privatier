# Data protection impact assessment: using Privatier before an AI service

A template for one research project (GDPR Art. 35). Fill in the fields marked **[…]**. The parts about Privatier
are already filled in from [data-protection.md](data-protection.md); check them against the version you use. This
template does not replace the advice of your data protection officer.

German version: [dsfa-vorlage.md](dsfa-vorlage.md).

## 1. The project

| | |
|---|---|
| Project title | **[…]** |
| Controller (institution) | **[…]** |
| Responsible researcher | **[…]** |
| Data protection officer consulted | **[…]**, on **[date]** |
| Ethics approval | **[committee, number, date]** |
| Data source | **[for example clinical records, study database, registry]** |
| Number of people in the data | **[…]** |
| Kinds of data | **[for example diagnoses, operations, outcomes, dates, lab values]** |
| Special categories (Art. 9) | Health data: **[yes / no]**; other: **[…]** |

## 2. What is done, step by step

| Step | Where | Data | Tool |
|---|---|---|---|
| 1. Protect the project folder | Researcher's Mac, offline | Original data | Privatier, level **[1–4]** |
| 2. Look through the copy | Researcher's Mac | Protected copy | By eye, Privatier's spot check |
| 3. Upload the copy | **[AI service, provider, country]** | Protected copy | **[for example web interface, API]** |
| 4. Analysis by the AI | **[provider]** | Protected copy | **[…]** |
| 5. Put the real values back (levels 1 and 2 only) | Researcher's Mac, offline | Results | Privatier |

Purpose of using the AI service: **[for example statistical analysis, writing code, summarising]**.

## 3. Necessity and proportionality

- Why this data is needed for the purpose: **[…]**
- Why the original data is not uploaded: identifiers are replaced by codes first (data minimisation, Art. 5(1)(c);
  pseudonymisation, Art. 25 and 89(1)).
- Why this level was chosen: **[for example level 1, because exact dates are needed for survival analysis]**
- Columns removed or not uploaded at all: **[…]**
- Legal basis for the processing in step 1: **[for example Art. 6(1)(e) and Art. 9(2)(j) with § 27 BDSG / state law]**
- Legal basis and contract for step 3, if the copy is personal data for the provider (see 4): **[Art. 28 contract
  with …; transfer mechanism for third countries: …]**
- How long the copy, the key and the results are kept: **[…]**

## 4. Is the uploaded copy personal data for the AI provider?

To be decided with the data protection officer.

| Question | Answer |
|---|---|
| Level used | **[…]** |
| Does the provider receive the key? | No. The key stays on the researcher's Mac, encrypted. |
| Result of Privatier's check (shown when the copy is made) | **[label, for example "Pseudonymised: still personal data" or "Anonymous (level 4)"]** |
| Share of patients who can still be singled out (sex, age, dates) | **[from the Protection sheet]** |
| Rare clinical values someone could recognise? | **[…]** |
| Free text or letters in the copy? | **[…]** |
| Could the provider combine the copy with other data it holds? | **[…]** |
| Conclusion | **[personal data for the provider / not personal data for the provider, with reasons]** |

Note: the Court of Justice of the EU has held that pseudonymised data need not be personal data for a recipient
who has no reasonable means to re-identify the people (C-413/23 P, EDPS v SRB, 2025). Whether this applies depends
on the answers above.

## 5. Risks to the people in the data

| Risk | Likelihood | Severity | Measures | Remaining risk |
|---|---|---|---|---|
| An identifier is missed and uploaded | **[…]** | **[…]** | Rules and local AI; the researcher looks through the copy; spot check; level 3 or 4 for free text | **[…]** |
| A patient is recognised through rare values | **[…]** | **[…]** | Higher level; tick rare columns in the check; leave columns out | **[…]** |
| The key is lost or stolen | **[…]** | **[…]** | Encrypted (AES-256-GCM, scrypt); strong password; stays on the Mac; no key at levels 3 and 4 | **[…]** |
| The restored results are shared | **[…]** | **[…]** | Kept in `Privatier/Restored`; the app warns that they hold real data | **[…]** |
| The researcher's Mac is lost | **[…]** | **[…]** | **[FileVault, screen lock, institution's device policy]** | **[…]** |
| The provider uses uploaded data for training | **[…]** | **[…]** | **[contract terms, settings that switch training off]** | **[…]** |
| Privatier itself sends data | Very low | High | No network permission: macOS refuses every connection; open source | Very low |

## 6. Measures in place

- Privatier: processing on the device only, no network permission, App Sandbox, encrypted key, audit log with
  fingerprints, originals never changed, unclear cases kept apart and asked.
- Organisational: **[training, who may use the AI service, account settings, approval process]**
- Device: **[FileVault, updates, screen lock]**

## 7. Result

| | |
|---|---|
| Remaining risk acceptable? | **[yes / no]** |
| Prior consultation with the supervisory authority needed (Art. 36)? | **[yes / no]** |
| Opinion of the data protection officer | **[…]** |
| Approved by | **[name, role, date]** |
| Review date | **[…]** |
