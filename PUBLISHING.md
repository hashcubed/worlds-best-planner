# GitHub publishing checklist

This checklist covers the final checks before publishing Planner.

## Before making the repository public

- [x] Confirm the application source is original work authored by the project maintainer and include the MIT licence.
- [x] Include `LICENSE` (MIT), ownership/licensing information and third-party notices.
- [ ] Review third-party components and retain their respective notices where required.
- [ ] Replace `OWNER` with your GitHub username or organisation in the clone instructions.
- [ ] Review the complete repository for personal details, environment files, database files, backups and credentials.
- [ ] Review the security warning: the application has no authentication and must not be exposed directly to the public internet.
- [ ] Run the local test and compile commands.
- [ ] Build and test the Docker Compose deployment on a clean machine or VM.
- [ ] Confirm the database directory is empty apart from `.gitkeep`.

## Create the GitHub repository

Create an empty repository on GitHub. Do not select options to add a README, `.gitignore` or licence because those files are already present in this source tree.

From the project directory:

```bash
git init
git add .
git status --short

git diff --cached --name-only

git commit -m "Publish Planner v0.4.1"
git branch -M main
git remote add origin https://github.com/OWNER/planner.git
git push -u origin main
```

Replace `OWNER` with your GitHub username or organisation. Inspect `git status` and the staged file list before committing. The `.gitignore` excludes the local database, backups and `.env` files, but the staged file list should always be checked manually.

## Repository settings

Recommended settings after the first push:

- Enable Issues if you want to accept bug reports and feature requests.
- Keep GitHub Actions enabled so the test workflow runs on pushes and pull requests.
- Enable Dependabot updates for GitHub Actions.
- Enable private vulnerability reporting if available for the repository.
- Require pull-request review before merging if other contributors will have write access.
- Add a short repository description and topics such as `self-hosted`, `homelab`, `docker`, `planner`, `calendar` and `sqlite`.

## First release

After the clean deployment checks are complete:

1. Create a Git tag matching the release version (for example `v0.4.1`).
2. Create a GitHub Release from that tag.
3. Include the changelog, installation instructions, known limitations and a reminder that the app has no authentication.
4. If publishing container images later, use GitHub Container Registry and document the exact image tag and update process.

## After publishing

- Replace the placeholder repository URL in `README.md` and `docs/INSTALLATION.md`.
- Add real screenshots only after removing demonstration/real personal task data from them.
- Keep local planner databases and private homelab documentation out of this repository.
- Review future contributions for secrets and personal deployment details before merging.
