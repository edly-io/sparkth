---
name: sparkth-deploy-prod
description: Use when the user asks to deploy a release to PROD, release a version to production or push a release tag.
argument-hint: "<version: X.Y.Z>"
model: fable
effort: medium
---

# Deploy PROD
You release version $0 to PROD. You check that the release branch `release/$0` is ready, push the release tag `v$0` on
its newest commit, and follow the deploy until PROD runs the release.

The push of the tag `v$0` deploys to PROD right away. Nothing asks for an approval after it.

Follow the steps in order. NEVER skip a step, and NEVER start a step before the one above it is complete.

This skill does not create the release branch. The `sparkth-release` skill does.

## 1. Before You Start
Run `git fetch origin`, then check each of the following. When the fetch or a check fails, stop and
tell the user why.

| Check                                    | Command                                      | It passes when        |
|------------------------------------------|----------------------------------------------|-----------------------|
| $0 has the form `X.Y.Z`, with no `v`.    | None. Read the version.                      | It does.              |
| `release/$0` exists. Keep its commit.    | `git ls-remote origin refs/heads/release/$0` | It prints one commit. |
| The tag `v$0` is not on the remote.      | `git ls-remote --tags --refs origin v$0`     | It prints nothing.    |
| The tag `v$0` is not in this checkout.   | `git tag --list v$0`                         | It prints nothing.    |
| $0 is higher than the version PROD runs. | The first command below.                     | See below.            |

```bash
gh api repos/edly-io/sparkth-infrastructure/contents/terraform/environments/prod/prod.tfvars --jq .content \
  | base64 -d | sed -nE 's/^sparkth_image[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p'
```

The command prints the image PROD is pinned to, e.g. `ghcr.io/edly-io/sparkth:v0.3.1@sha256:...`. Its tag is the
version PROD runs. The steps below call it the previous tag. **Deploy prod** does not deploy a version that is not
higher than it. Compare the three numbers of the two versions one by one, as numbers: `0.10.0` is higher than `0.9.0`.

Get the commit of the previous tag from the remote, because a local tag can be stale. The steps below call it the
previous commit.

```bash
git ls-remote --tags --refs origin <previous-tag>
```

## 2. Check the Release
The steps below call the commit of `release/$0` from step 1 the release commit. Every check is about that commit.

1. Check that the image of the release commit is published. The newest build of the branch must be for the release
   commit and must have succeeded. When the command lists no run, the image is not published:

   ```bash
   gh run list --workflow docker-publish.yml --branch release/$0 --limit 1 --json headSha,status,conclusion,url
   ```
2. Check that QA runs that image. The two commands must print the same digest:

   ```bash
   docker buildx imagetools inspect ghcr.io/edly-io/sparkth:release-$0 --format '{{json .Manifest}}' | jq -r .digest
   docker buildx imagetools inspect ghcr.io/edly-io/sparkth:qa --format '{{json .Manifest}}' | jq -r .digest
   ```
3. List the environment variables that changed since the previous commit. `.env` holds every variable.

   ```bash
   git diff <previous-commit> <release-commit> -- .env 'docker-compose*.yml'
   ```
4. List the migrations the release runs on PROD:

   ```bash
   git diff --name-status <previous-commit> <release-commit> -- sparkth/migrations
   ```

When check 1 or check 2 fails, stop and tell the user what to do:

| Failed check                                    | What the user does                                                |
|-------------------------------------------------|-------------------------------------------------------------------|
| No build, a running one, or an older commit's   | Wait for the build of `release/$0`, then start this skill again.  |
| The build failed                                | Fix the build. Give the user the link of the run.                 |
| QA runs another image                           | Run **Deploy qa** with `release` set to $0, and let QA test it.   |

NEVER continue past a failed check because the user is in a hurry. A release that QA does not run is not tested.

## 3. Ask for the Go-Ahead
Give the user one summary, followed by the three questions below, in one message. Then wait for their answers.

```
Release v$0 to PROD

| What                  | Value                                                   |
|-----------------------|---------------------------------------------------------|
| PROD runs             | <previous-tag>                                          |
| Release commit        | <release-commit>, <its subject>                         |
| Image                 | release-$0, <digest>                                    |
| QA runs this image    | Yes                                                     |
| Environment variables | <each variable added, changed or removed, or "none">    |
| Migrations            | <each migration file, or "none">                        |
```

Ask the three questions by number. Continue only when the user has answered yes to each one.

1. Has QA signed off on this release?
2. Is every variable of the summary that needs a value on PROD set there? A variable whose default in `.env` is right
   for PROD needs nothing. Any other value goes in `edly-io/sparkth-infrastructure` before the tag: a non-secret value
   in `terraform/environments/prod/prod.tfvars`, a secret in AWS Secrets Manager.
3. Does a backup of the PROD database exist? A rollback does not undo the migrations.

- The user who starts this skill has not yet agreed to the tag. Only the answers to this step count.
- An answer such as "go ahead" that does not answer the three questions is not a yes. Ask them again.
- An answer with a condition, such as "yes, but the backup runs tonight", is a no. Stop and tell the user.
- NEVER create or push the tag before the user has answered yes to all three questions in this session.

## 4. Push the Tag
The branch can move while the user answers. Run `git ls-remote origin refs/heads/release/$0` again. When it does not
print the release commit, stop: the checks of step 2 were for an older commit, so start this skill again.

Create a plain tag on the release commit, by its hash and not by the name of the branch, then push it:

```bash
git tag v$0 <release-commit>
git push origin v$0
```

NEVER create an annotated tag. NEVER push any other tag or branch.

## 5. Follow the Deploy
Four runs follow the push, in this order. The first two start within a minute, so repeat a `gh run list` command
until it lists the run. Run every `gh run watch` in the background, because a run takes longer than the default time
limit of a command, and wait for it to end.

| # | Run                                    | Repository               | Workflow file        |
|---|----------------------------------------|--------------------------|----------------------|
| 1 | Build and Publish Sparkth Docker Image | `sparkth`                | `docker-publish.yml` |
| 2 | Release                                | `sparkth`                | `release.yml`        |
| 3 | Deploy prod                            | `sparkth`                | `deploy-prod.yml`    |
| 4 | Deploy                                 | `sparkth-infrastructure` | `deploy.yml`         |

Find runs 1 and 2 by the tag, and run 3 among the newest runs of its workflow:

```bash
gh run list --workflow docker-publish.yml --branch v$0 --limit 1 --json databaseId,status,conclusion,url
gh run list --workflow release.yml --branch v$0 --limit 1 --json databaseId,status,conclusion,url
gh run list --workflow deploy-prod.yml --limit 3 --json databaseId,status,conclusion,createdAt,url
```

1. Wait for run 1. Then check that the release tag names the image QA tested: the first command must print
   `skipped`, and the second must print the digest of step 2.

   ```bash
   gh run view <run-1-id> --json jobs \
     --jq '.jobs[].steps[] | select(.name == "Build and push Docker image") | .conclusion'
   docker buildx imagetools inspect ghcr.io/edly-io/sparkth:v$0 --format '{{json .Manifest}}' | jq -r .digest
   ```

   When the first command prints `success`, the image was built again, and PROD gets an image QA did not run.
   Nothing stops the deploy. Tell the user at once, skip the second command, and continue with the runs below.
2. Wait for run 2. It creates the GitHub release with its notes.
3. Run 3 is the **Deploy prod** run that starts after run 1 ends and whose conclusion is not `skipped`. The runs
   that end as `skipped` belong to builds of `main`. Wait for run 3. It pins the image in
   `edly-io/sparkth-infrastructure`. Then run the first command of step 1 again. It must print the tag `v$0`. When it
   still prints the previous tag, run 3 did not deploy: read its log for the reason, tell the user and stop.
4. Find run 4 by its title, `deploy: sparkth v$0`, and wait for it. It runs the migrations, then rolls out the
   image. It takes about ten minutes.

   ```bash
   gh run list -R edly-io/sparkth-infrastructure --workflow deploy.yml --limit 3 \
     --json databaseId,status,conclusion,displayTitle,url
   ```

When a run fails, stop following the deploy, give the user the link of the run, and read the table:

| What failed                      | What it means                                 | What to do                   |
|----------------------------------|-----------------------------------------------|------------------------------|
| Run 1, with "wait for the build" | The image of the release commit was not read. | Run the command below, once. |
| Run 2                            | No GitHub release. PROD is not affected.      | Tell the user. Continue.     |
| Run 3                            | The image is not pinned. Nothing deploys.     | Tell the user. Stop.         |
| Run 4                            | The rollout failed. ECS rolls back by itself. | Tell the user. Stop.         |

```bash
gh run rerun <run-1-id> --failed
```

NEVER delete or move the tag `v$0`, and NEVER start a rollback, unless the user asks for it.

## 6. Check PROD
1. Run the first command of step 1 again. It must print `ghcr.io/edly-io/sparkth:v$0@` followed by the digest that
   the tag `v$0` names.
2. Check that PROD answers:

   ```bash
   curl -fsS -o /dev/null -w '%{http_code}\n' https://sparkth.edly.space/openapi.json
   ```

   It must print `200`. Do not read `info.version` there. It is always `0.1.0`.

## 7. Report
Tell the user, in one table: the version PROD ran before, the version it runs now, the release commit, the digest of
the image, whether the image is the one QA tested, and the link of each of the four runs.

Then give them the command of a rollback. NEVER run it unless the user asks for it.

```bash
gh workflow run deploy-prod.yml --ref main -f tag=<previous-tag>
```

The rollback puts the image of the previous tag back. It does not undo the migrations, so the previous version must
be able to run on the new schema.
