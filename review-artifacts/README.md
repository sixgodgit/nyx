# GPT-Live + Nyx review artifacts

This isolated archive branch preserves a reproducible Conduit client patch while the current integration cannot create a writable client fork (GitHub fork API 403). It is not intended for merging into Nyx main and does not publish an application, a new Nyx package, or a server deployment.

- [Client patch, Git bundle and exact validation](conduit-gpt-live-auto-memory/README.md)
- [Nyx implementation draft PR47](https://github.com/sixgodgit/nyx/pull/47), source `cb54393edbfbf20e3d7f484b70fc3afcdee88782`
- [Notifier upstream draft PR1300](https://github.com/kaishi00/hermes-conduit-notifier/pull/1300), source `36de62d308f9b3d771bce5a099943049dfcbe64b`
- [Prepared upstream Conduit PR description](conduit-upstream-pr-draft.md)
- [Backend verification records](backend-evidence/)

Local Nyx verification: 1,502 passed/2 skipped; actual local Hermes + notifier HTTP test passed all 14 checks. Plugin: 9,446 passed/16 skipped, relay 343 passed, mailbox 74 passed. Private wheel/sdist validation and fresh offline installation passed; these candidate artifacts retained 7.26.1 metadata and were never uploaded over the public release. The upstream import check in the partial local Hermes environment did not pass; GitHub upstream-contract CI is a separate required gate.

These files record local observations. For GitHub CI use the live draft PR checks. The client has not been built/typechecked with Apple SDKs, and its 11 native integration tests are unrun. Devices, ASR accuracy and actual model memory utilization remain unmeasured. Watch/desktop automatic recall gaps and sibling coverage are recorded in the client feature map.

Once a writable Conduit fork is available, import the bundle, push its review branch, submit an upstream draft PR, replace the interim feature-map Checked commit with the actual PR number, and run required Xcode CI. The client code is MIT-licensed by its upstream author; its license is preserved alongside the delivery.

Hosted verification update: Nyx head `cb54393` passed all six Python/Windows CI jobs. The actual Hermes v0.23.6 upstream contract for notifier PR #1300 passed **139 tests with 13 documented expected failures**; this closes the hosted contract gate independently of the partial local import limitation. Other notifier tests were still queued/running at this archive update; use the PR checks for current results.
