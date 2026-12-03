# GPT-Live + Nyx review artifacts

This isolated archive branch preserves a reproducible Conduit client patch while the current integration cannot create a writable client fork (GitHub fork API403). It is not intended for merging into Nyx main and does not publish an application, a new Nyx package, or a server deployment.

- [Client patch, Git bundle and exact validation](conduit-gpt-live-auto-memory/README.md)
- [Nyx implementation draftPR47](https://github.com/sixgodgit/nyx/pull/47), source `cb54393edbfbf20e3d7f484b70fc3afcdee88782`
- [Notifier upstream draftPR1300](https://github.com/kaishi00/hermes-conduit-notifier/pull/1300), source `36de62d308f9b3d771bce5a099943049dfcbe64b`
- [Backend verification records](backend-evidence/)

Local Nyx verification:1,502 passed/2 skipped; actual local Hermes + notifier HTTP test passed all14 checks. Plugin:9,446 passed/16 skipped, relay343 passed, mailbox74 passed. Private wheel/sdist validation and fresh offline installation passed; these candidate artifacts retained7.26.1 metadata and were never uploaded over the public release. The upstream import check in the partial local Hermes environment did not pass; GitHub upstream-contractCI is a separate required gate.

These files record local observations. For GitHubCI use the live draftPR checks. The client has not been built/typechecked with Apple SDKs, and its11 native integration tests are unrun. Devices, ASR accuracy and actual model memory utilization remain unmeasured. Watch/desktop automatic recall gaps and sibling coverage are recorded in the client feature map.

Once a writable Conduit fork is available, import the bundle, push its review branch, submit an upstream draftPR, replace the interim feature-map Checked commit with the actualPR number, and run required XcodeCI. The client code is MIT-licensed by its upstream author; its license is preserved alongside the delivery.
