# How Privatier handles data

A fact sheet for data protection officers, ethics committees and IT security. Version 0.1 of the Mac app.
German version: [datenschutz.md](datenschutz.md). A template for the data protection impact assessment:
[dpia-template.md](dpia-template.md).

## What Privatier is

Privatier is a desktop app for macOS. A researcher adds a project folder (Excel, SPSS, CSV, Word, PDF, text) and gets a
protected copy in which names, birth dates, IDs, addresses and similar identifiers are replaced by codes. The copy can
then be used with an AI service. Afterwards Privatier can put the real values back into the results.

Privatier is not a medical device: it does not diagnose, treat or support clinical decisions. It processes research
data on the researcher's own computer.

## Where data is processed

| Question | Answer |
|---|---|
| Where does processing happen? | Only on the researcher's Mac. |
| Does the app use the internet? | No. The app has no network permission, so macOS refuses every connection it tries. This can be checked by anyone: `codesign -d --entitlements - /Applications/Privatier.app` lists no network entry. The app's self-test confirms that macOS refuses a connection. |
| Is there telemetry, an account, or automatic updates? | No. |
| Which AI does Privatier itself use? | A local name-recognition model (GLiNER, `urchade/gliner_multi_pii-v1`, Apache 2.0) that is inside the app and runs on the Mac. Nothing is sent anywhere. |
| Which files can the app open? | Only the folders the user adds (macOS App Sandbox). The rest of the computer is closed to it, enforced by macOS. |
| Are the original files changed? | Never. Privatier adds one folder, `Privatier`, inside the project and writes only there. |

## What Privatier writes

Inside the project folder:

```
Project/
  Privatier/
    Key - keep private/     key.vault, audit.jsonl, privacy_report.txt
    Project_pseudonymised/  the protected copy (one folder per copy)
    Restored/               results with the real values put back
```

| File | Contents | Holds personal data? |
|---|---|---|
| `key.vault` | The link between codes and real values, and full birth dates. Encrypted with AES-256-GCM; the key is derived from the user's password with scrypt. Without the password it cannot be read, and a lost password cannot be recovered. | Yes, encrypted. |
| `audit.jsonl` | One line per event: date and time, file names, SHA-256 fingerprints of input and output, counts per kind of value, the codes introduced, the Privatier version, the Mac user name and computer name. No values from the data. Errors are recorded by their kind only. | No values from the data. It names the researcher's account and computer. |
| `privacy_report.txt` | Counts and column names only. | No values. Column names could themselves be revealing in rare cases. |
| The copy | The data with identifiers replaced, at the chosen level (below). | At levels 1 and 2: yes, pseudonymised. |
| `Restored/` | Results with the real values back. | Yes, in the clear. |

Outside the project, in the app's own container
(`~/Library/Containers/org.privatier.app/`), the app keeps the list of added folders (name, path and the macOS
permission to open each one again) and the size of the window and its columns. No data from the files.

What the user sees on screen (the values found, the questions about people) stays on screen. It is not written to a
file or a log.

## The four levels

| | 1. Pseudonymised (default) | 2. Less detail | 3. Strongly reduced | 4. Anonymisation attempt |
|---|---|---|---|---|
| Names and IDs | Codes | Codes | Random codes | Random codes |
| Key | Kept | Kept | None | None |
| Dates | Exact | Month and year | Year | Removed |
| Age | Exact | Exact | 10-year bands | 10-year bands |
| Birth date | Year (full date in the key) | Year (full date in the key) | Decade | Decade |
| Free-text columns | Names replaced | Names replaced | Emptied | Emptied |
| Letters (Word, PDF, text) | Names replaced | Names replaced | Left out | Left out |
| Patients who still stand out | Unchanged | Unchanged | Unchanged | Details blanked |

At level 1, every cell of a column that does not identify anyone comes out exactly as it went in.

### When Privatier says "anonymous"

Only at level 4, only after checking the files as written, and only if every patient shares sex, age and every date
column with at least four others in every table (also when tables are joined), every table could be checked, and no
free text, letters, key, unchecked macros or revealing file names remain. Otherwise the result is labelled "Reduced
detail, not anonymous", with the reasons. Privatier does not make the legal decision: other clinical columns are only
compared when the user ticks them, so someone who knows a rare value could still recognise a patient.

## Points for the legal assessment

These are questions for the data protection officer, not answers from Privatier.

1. **Level 1 and 2 copies are pseudonymised data** (GDPR Art. 4(5)). For the researcher, who holds the key, they
   remain personal data (Recital 26).
2. **Uploading a copy to an AI service.** Whether the copy is personal data *for the AI provider*, who has no key,
   should be assessed. The Court of Justice of the EU has held that pseudonymised data need not be personal data for
   a recipient who has no reasonable means to re-identify the people (C-413/23 P, EDPS v SRB, 2025). Whether that
   applies depends on the data and the context, including rare values and free text. If it is personal data for the
   provider, a contract under Art. 28, a legal basis and, for providers outside the EU, a transfer mechanism are
   needed.
3. **Legal basis for the pseudonymisation itself.** Pseudonymising is processing. For health research, Art. 9(2)(j)
   with national research provisions (in Germany for example § 27 BDSG and the hospital and data protection laws of
   the federal state) may apply. Pseudonymisation is itself a safeguard under Art. 89(1).
4. **Level 4 copies** are meant to be anonymous, but the check covers sex, age and dates (plus any columns the user
   adds). Whether a level 4 copy is anonymous in law is for the officer to decide.
5. **Detection is not perfect.** Privatier finds identifiers by rules and a local AI model. Users are told to look
   through every copy before uploading it. A spot check lets them search all files for a value that may have been
   missed.

## Technical and organisational measures

- Processing only on the researcher's device, without network access (enforced by macOS).
- Access limited to folders the user chose (macOS App Sandbox).
- Key file encrypted (AES-256-GCM, scrypt); separate from the copy; marked "keep private".
- Audit log with fingerprints, so a copy can be traced to the run that made it.
- Originals never changed; existing output never overwritten.
- What is unclear (for example two people with the same name) is kept apart and asked, never guessed.
- Open source (Apache 2.0): the code can be inspected.

## Limits

Measured detection rates on public made-up data: [validation.md](validation.md).


- Pictures inside Word documents are not read: they are kept, and the app says so. Scanned PDFs hold no text, so
  they are left out of the copy, with a note.
- Free-standing names in text without a title are found only by the local AI model.
- Row order is unchanged, so a table sorted by date or name can give hints.
- Version 0.1 is not yet signed by Apple (the first start has to be allowed in System Settings).
