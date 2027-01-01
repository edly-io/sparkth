---
name: sparkth-release
description: Use when the user asks to create a release branch, cut a release or start the release of a version.
argument-hint: "<version: X.Y.Z>"
model: fable
effort: medium
---

# Release
You create the release branch of version $0, `release/$0`, with the version bump in it. The release branch holds the
code of the release while `main` moves on to the next one. QA tests the release branch, and the release tag goes on it.

This skill does not cover the fix of a version that is already released. That fix goes on a new release branch
created from the tag of the released version, as the "Release branches" section of `README.md` describes.

Follow the steps in order. NEVER skip a step, and NEVER start a step before the one above it is complete.

The user who starts this skill asks for the commit, the pushes and the pull request that its steps name. Nothing else
is committed or pushed.

## 1. Before You Start
Run `git fetch origin`, then check each of the following. When the fetch or a check fails, stop and tell the user why.

| Check                                 | Command                                                                  |
|---------------------------------------|--------------------------------------------------------------------------|
| $0 has the form `X.Y.Z`, with no `v`. |                                                                          |
| $0 is higher than the newest release. | `git ls-remote --tags --refs --sort=-v:refname origin 'v*' \| head -n 1` |
| `release/$0` does not exist yet.      | `git ls-remote --heads origin release/$0`                                |

## 2. Bump the Version on `main`
The version bump reaches `main` through a pull request, and the release branch starts at its commit. So the bump is
reviewed, and `main` and the release branch hold the same version.

When `pyproject.toml` on `origin/main` already holds `version = "$0"`, skip this step.

1. Create the branch `bump-version-$0` from `origin/main`.
2. Set the version in the three files that hold it:

   ```bash
   sed -i.bak -E 's/^version = "[^"]+"/version = "$0"/' pyproject.toml && rm pyproject.toml.bak
   (cd frontend && npm pkg set version=$0)
   make lock
   ```
3. Check that `git diff --stat` lists `pyproject.toml`, `frontend/package.json` and `uv.lock`, with one changed line
   each. When it lists anything else, stop and tell the user.
4. Commit the three files as `chore: bump version to $0`, push the branch and open a pull request to `main` with the
   same title. Use the `sparkth-creating-pr` skill for the commit and the pull request.
5. Give the user the link of the pull request, and wait until they say that it is merged.

NEVER commit the version bump on the release branch. NEVER create the release branch before the bump is on `main`.

## 3. Create the Release Branch
1. Run `git fetch origin`, then find the commit that set the version on `main`. It is the oldest commit the command
   below lists. When the command lists nothing, the bump is not on `main`: stop and tell the user.

   ```bash
   git log origin/main --format=%H -S'version = "$0"' -- pyproject.toml | tail -n 1
   ```
2. List the commits that `main` has gained since that commit, with `git log --oneline <commit>..origin/main`. The
   release leaves them out. When the list is not empty, show it to the user and ask whether the release branch starts
   at the bump or at the head of `main`.
3. Create the branch on the remote, at the commit the user chose:

   ```bash
   git push origin <commit>:refs/heads/release/$0
   ```

## 4. Check the Image
The push builds the image of the release branch, `ghcr.io/edly-io/sparkth:release-$0`. The run can take a minute to
appear, so repeat the first command until it lists one. Then run the second command, `gh run watch`, in the
background, because a build takes longer than the default time limit of a command. Still wait for the build to end:

```bash
gh run list --workflow docker-publish.yml --branch release/$0 --limit 1 --json databaseId,status,conclusion,url
gh run watch <databaseId> --exit-status
```

When the build fails, give the user the link of the run and stop.

## 5. Report
Tell the user the name of the release branch, its commit and its image tag. Then give them the next steps of the
release. Run one of them only when the user asks for it.

| Next step                | How                                                                                    |
|--------------------------|----------------------------------------------------------------------------------------|
| Deploy the release to QA | `gh workflow run deploy-qa.yml --ref main -f release=$0`                               |
| Fix a bug QA found       | Merge the fix to `main`, then cherry-pick it in a pull request with base `release/$0`. |
| Release to PROD          | The `sparkth-deploy-prod` skill, with the same version.                                |

- The release to PROD pushes the tag `v$0`, which deploys right away, with no approval step. NEVER create or push the
  tag as part of this skill.
- After a fix merges to the release branch, wait for its image and deploy the release to QA again before the tag.
