# Conduit GPT-Live automatic memory review delivery

This folder packages reviewable client changes for [kaishi00/hermes-conduit](https://github.com/kaishi00/hermes-conduit). The branch preserves ChatGPT subscription login and both GPT-Live protocol dialects. With the initiating profile's memory sharing enabled, stable user transcripts can request bounded memory through the existing authenticated notifier route and queue one complete reference frame. Privacy scope, stale replies, quotas and timeouts are guarded locally. A queued frame does not establish that the model used it before answering.

- Exact upstream base: `39693f618ee4c98cfcb62991c144e78d4cb523da` (`origin/main` at validation time).
- Review branch: `codex/gpt-live-auto-memory`.
- Review head: `19f2380d496cdd748b2f70f1d8f2a3e44d22ea3b`.
- `conduit.patch`: complete binary-capable tree diff from that base.
- `conduit.bundle`: incremental Git history for the review branch; upstream history is required.
- `evidence.json`, `source-hashes.json`, and the two logs record the executed checks and their limits.

Related reviews: [Nyx #47](https://github.com/sixgodgit/nyx/pull/47) and [notifier #1300](https://github.com/kaishi00/hermes-conduit-notifier/pull/1300). The client has its own pending upstream review described below. `Conduit-LICENSE` contains Conduit's upstream MIT license and copyright notice.

## Apply the patch

Start with a clean checkout containing the exact base commit. Replace `/absolute/path/to/delivery` below with this folder's location.

```bash
git clone https://github.com/kaishi00/hermes-conduit.git
cd hermes-conduit
git switch -c review/gpt-live-auto-memory 39693f618ee4c98cfcb62991c144e78d4cb523da
git apply --check /absolute/path/to/delivery/conduit.patch
git apply --index /absolute/path/to/delivery/conduit.patch
git diff --cached --stat
```

This produces staged changes for review. The verified resulting Git tree is `0e19a7daafc718730194f366f4bc421d1fcfc59b`, identical to the review head's tree. Applying to a different base requires normal conflict resolution and fresh validation.

## Import the review commits instead

Use this option from a clean clone containing upstream history through the exact base; it preserves the three review commits, including the upstream merge.

```bash
git bundle verify /absolute/path/to/delivery/conduit.bundle
git fetch /absolute/path/to/delivery/conduit.bundle refs/heads/codex/gpt-live-auto-memory
git switch -c review/gpt-live-auto-memory FETCH_HEAD
```

The imported head must equal `19f2380d496cdd748b2f70f1d8f2a3e44d22ea3b`. Both patch application and bundle import were verified in a temporary local repository initially populated only from the upstream reference.

## Executed validation

From the merged client checkout, these required CONTRIBUTING checks passed:

```bash
python3 scripts/check-feature-map.py --repo-root .
python3 scripts/check-l10n-coverage.py --repo-root .
python3 scripts/plan-tests.py validate --repo-root . --baseline scripts/test-timings.json
CONDUIT_CI_SKIP_BASH_WRAPPER_TESTS=1 python3 -m unittest discover -s scripts/tests -p 'test_*.py'
bash scripts/tests/test_simulator_destination.sh
```

Results: 250 feature-map entries and 6,289 paths verified; 10,339 localization call sites and 13 shipped languages passed; inventory found 245 unit and 9 UI test classes with no warnings. Python tooling ran 748 tests successfully, with one wrapper intentionally skipped by the explicit environment flag. The exact skipped bash destination fixture suite then passed separately: 50 cases, no failures or skips. Its simulator responses are fixtures and require no real Xcode.

Official Swift 6.4.3 on Linux compiled an isolated SwiftPM target containing unmodified current coordinator, actual GPTLiveProtocol, and coordinator XCTest sources in Swift 6 mode: 24 tests passed with zero failures. `source-hashes.json` and `swift-test-final.log` identify the precise copied source. Syntax parsing of the changed client Swift and test files and `git diff --check` also passed. See `evidence.json` for the full parser and task-local Swift cache commands.

## Native CI and review still required

The Linux results cover portable coordinator behavior and repository tooling. They do not compile or typecheck the Apple application or execute the 11 native integration XCTest methods. Xcode build/XCTest, simulator UI, and physical iPhone/iPad/CarPlay/Watch audio remain pending. Real model timing and memory utilization have not been measured. Desktop and Watch automatic recall gaps are recorded in the feature map.

The GitHub App forbids fork creation (HTTP 403); `sixgodgit/hermes-conduit` returns HTTP 404 and the upstream repository grants no push permission. No writable client fork is available, and no client push to a fork has been attempted. No upstream draft PR or hosted Apple CI result is included. An authorized fork owner or maintainer should submit a draft PR following CONTRIBUTING.md, replace the feature map's interim `5a822aa` Checked reference with the actual PR number, include the documented Siblings/Desktop coverage, and run upstream native CI before marking it ready. The companion notifier/Nyx changes need their own review; this client delivery does not install or deploy them.
