# Fork, ssh-alias and GHE checkouts

The kit's scripts take the repo they ask `gh` about from the checkout's `origin` remote, and only from there. A checkout whose `origin` is a fork of the repo the work happens in, an ssh host alias (`git@gh-work:owner/repo.git`) or a GitHub Enterprise host is not supported.

## Why this is out of scope

`batch.py`, `pr-wait`, `ready.py` and dk:post-deploy-check's `due` each take `owner/repo` from `origin`'s configured URL through `origin_repo()` in dk:issue-flow's `repo-owner`, and `preflight.py` through `ready.py`; they set it as `GH_REPO` before their first `gh` call (`pr-wait` takes `--repo` or a PR URL ahead of `origin`); `dk-comment-edit`'s `origin_repo()`, `dk-gc`'s `slug_of()` and the session baseline's `pin_gh_repo()` read it with the same pattern. The URL must name the host `github.com`, in any case, with or without an ssh port:

| origin URL | repo |
|---|---|
| `git@github.com:o/r.git`, `https://GitHub.com/o/r.git`, `ssh://git@github.com:22/o/r.git` | `o/r` |
| `https://notgithub.com/o/r.git`, `git@gh-work:o/r.git`, `git@ghe.corp.example:o/r.git`, `https://mirror.example/github.com/o/r.git` (a `github.com` in another host's path, query or fragment, or below the first directory of a local path) | none |

The alternative, letting `gh` resolve the repo itself (even with an inherited `GH_REPO` stripped), lets `gh repo set-default` or `gh`'s ranking of remotes (an `upstream` ahead of `origin`) pick a repo other than the checkout's own. That is the bug class #97 closed: a script reading another repo's PRs and issues without an error, and an agent acting on them. One rule, `origin`, keeps the answer the same in every shell.

What each unsupported shape does:

- **Fork**: the scripts ask about the fork. `pr-wait` given a bare PR number, with no `--repo` and no PR URL, fails loudly, since the PR is on the upstream; given either, it watches the upstream PR. `ready.py` lists the fork's issues without an error.
- **ssh alias or GHE host**: no repo is found, and every script stops before its first `gh` call. `dk-gc` keeps everything in such a checkout, and the session baseline drops `GH_REPO` and lets `gh` pick the repo.

## If a real case shows up

The override would be `git config dk.repo <owner/repo>`, read before the URL in both `origin_repo()` functions (`repo-owner`, `dk-comment-edit`) and in `dk-gc`'s `slug_of()` and the baseline's `pin_gh_repo()`. `tests/test_skills.py` compares only the pattern of the four, so that check would need to cover the override too. The skill text needs no new flag.

## Prior requests

- #103: "Origin pinning (#97): fork checkouts, non-github.com origins and squash-merged pre-main"
