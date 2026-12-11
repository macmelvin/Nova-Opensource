# NOVA-017: AI Brain workspaces, Office files and notes

## Workspaces
**Personal**, **Business**, and one per client (**New client workspace…**). Pick one in the
Brain tab, and next to **Use my documents** in chat.

- Each has its own index, folders and notes. A question is answered from one workspace only.
- A folder can belong to only one workspace.
- Answers from Business or client workspaces are left out of what ordinary chat sends the model.
- Follow-up questions ("and when is it due?") borrow your earlier questions from the same
  workspace, never its earlier answers.
- Folders you had already approved stay in Personal. Nothing is moved.
- Automations that search documents read Personal only.

These are separate compartments inside one NOVA, not separate user accounts: anyone who can
unlock NOVA can open every workspace.

## Excel and PowerPoint
`.xlsx` rows are labelled with their column headings and cited by sheet and rows; dates are
shown as dates. `.pptx` is cited by slide number and includes speaker notes. Read with the
Python standard library, so nothing new is installed. Macros, formulas and links are never run.

## Notes and reports
Markdown that NOVA looks after, in the Brain tab. Needs a passcode.

- **Review…** shows the exact text, or what changed, and where it will go. Only **Save** writes.
- Every save adds a version. Old versions can be opened and restored. Nothing is deleted.
- Encrypted on disk, bound to their workspace, and searched with it while you are signed in.
- In Automations, open a result, choose a workspace and **Save to workspace…**. Saving the same
  automation again adds a version to its report.

Your own folders remain read-only.

## Auto-lock
NOVA locks after 8 hours without use. Requests the page makes when you haven't clicked or typed
for a minute don't count, and only one place in the server can renew a session. Scheduled
automations carry on after the lock, as before.

## What is stored where (under `data/`, ignored by Git)
| Path | Contents | Encrypted |
|---|---|---|
| `brain/index.db` | Personal index | No |
| `brain/workspaces.json` | Client workspace names | No |
| `brain/workspaces/<id>/index.db` | That workspace's index | No |
| `brain/workspaces/<id>/notes/*.vault` | Notes and their versions | Yes |
| chat files | Questions and answers, including quoted source excerpts | No |

All paths are relative to the data folder, so it can be moved to another computer. Notes need
`auth.json` and your passcode to open.

## Limitations
- Tested with generated files, not ones saved by Microsoft Office. Old `.xls` and `.ppt` are not read.
- A formula shows the value last saved. Charts, images and comments are skipped.
- No way to delete or rename a workspace or a note.
- Follow-ups are recognised by wording; an unusual one may be treated as a new question.
- "cited" means the answer pointed to that passage, not that it read it correctly.
- Changing your passcode keeps notes readable. A forgotten passcode or a lost `auth.json` does not.
