HOW TO USE ARTEMIS

1. Open the Artemis project in Visual Studio Code.

2. Open the terminal and activate the virtual environment:
   .venv\Scripts\Activate.ps1

3. Start Artemis:
   python main.py

4. Paste application URLs one at a time, pressing Enter after each.

5. Press Enter on an empty line to begin processing.

6. Artemis will automatically:
   - Open each application in a separate browser tab.
   - Complete supported application forms using config/profile.json.
   - Generate and upload customized PDF cover letters.
   - Submit eligible applications.
   - Display a consolidated results report.

7. Review any tabs requiring manual attention or email verification.

8. Return to the terminal and press Enter to close the browser.


NOTES

- Only Greenhouse applications are currently supported.
- Unsupported and duplicate URLs are skipped.
- Uncertain submissions are never automatically retried.
- Email verification must be completed manually.

To Do Next:
1. Fix education field support. This is missing functionality, not necessarily an AI problem.
2. Improve country selection across different Greenhouse forms.
3. Implement job-title normalization.
4. Introduce local AI for semantic question matching.
