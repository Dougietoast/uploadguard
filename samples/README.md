Sample files for the demo. Expected results:

| File | Expected folder | Why |
|---|---|---|
| hello.txt | clean/ | normal text |
| people.csv | clean/ | valid UTF-8 CSV |
| settings.json | clean/ | valid JSON |
| hello-again.txt | duplicates/ | same bytes as hello.txt (if both upload at once, whichever lands second is the duplicate) |
| broken.json | quarantine/ | JSON does not parse |
| fake-invoice.pdf | quarantine/ | starts with a Windows program header (MZ), not %PDF |
| cleanup.ps1 | quarantine/ | blocked extension |
| empty.txt | quarantine/ | empty file |

None of these files is harmful - fake-invoice.pdf only *imitates* the first bytes of a program.
