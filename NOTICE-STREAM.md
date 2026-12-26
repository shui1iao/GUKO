# GUKO — modified integration

Original GUKO portions retain the MIT LICENSE and existing notices. The unified
integration (stream_unified.py, kat_proxy.py, tool_sources.py, guko_transport.py,
guko_inventory.py, job_storage.py, panel_callbacks.py, guko_chart_target.py and
modified orchestration/packaging) is AGPL-3.0-only; see LICENSES/AGPL-3.0.txt. The combined
image is NOT MIT-only. Historical explicit platform/terminal mappings were adapted from Service Unlock's
MIT renderer, Copyright 2026 Remnawave; that obsolete business mirror is removed
from this release. These historical attribution notices remain preserved.
Other upstream source notices and third-party licenses remain applicable.

New stream tasks resolve the official Service Unlock stable latest release at
https://github.com/shui1iao/service-unlock . Binary, SHA256SUMS and complete
Corresponding Source ZIP (including vendor/licenses) must belong to that SAME
release and match GitHub asset digests and SUMS. Immutable download URLs, exact
release tag/commit, architecture and hashes are recorded in task/history
`tool_source`; the exact source ZIP is retained in the content-addressed local
download cache and its immutable official URL is the task's source offer.
No fixed old binary, old cache or historical source ZIP is a fallback.
New stream tasks request whole-report IPv4 with --family 4. They require the
official CLI v0.5.13 or later; v0.5.12 does not support --family.
There is no fallback to --extra-family or a legacy mixed CLI/script stack.
The executor accepts the stable guko-unified-v1 machine envelope; ordinary
release versions, raw business fields/catalogues and report layouts are not
interpreted or whitelisted. Unknown envelope protocols and unsafe/incomplete
transport are rejected. Original terminal/report content remains upstream-owned.

Historical reports and their original version/source evidence are not rerun or
relabelled. Old reports without version evidence remain without such evidence.
The legacy stream-unified files in Git are historical v0.5.11 artifacts only;
they are excluded from the public Docker build context and GUKO source ZIP,
and are not used by any new task. A local
overlay based on the exact deployed image can inherit those unreachable files.

The exact public Corresponding Source is the matching release source ZIP and
SHA256SUMS identified below. Operators modifying this version must offer their
actual modified source, not claim an older public tag is its corresponding source.
Inventories, keys, private fonts, tokens and historical results are excluded.

Kat integration only interprets the documented SS/AnyTLS configuration identity
contract. It does not embed or alter Kat-Server code or licences. Authorized
installation uses the official Kat-Server binary's built-in management (≥0.9.0,
validated by capabilities). A missing kernel resolves official stable latest and
its same-release checksum; existing kernels are reused without download or upgrade.
The source offer records the actual Server release/repository evidence. Both the
single-service named-inbound layout and legacy read-only layouts are supported;
legacy layouts require manual migration before installation. Existing-node reads
do not run or download management code. Original GUKO MIT portions, AGPL integration
obligations and all third-party notices remain preserved.

## Source offer

Each published version offers its exact, full Corresponding Source as
`guko-vX.Y.Z-source.zip`, with `SHA256SUMS`, in the GitHub Release of the same
version: https://github.com/shui1iao/GUKO/releases . The archive is built only
from the Git objects of the released commit. The OCI version and revision labels
of the public image identify that version and commit, and the image metadata
contains the source URL shown by the bot.

Images built from main without a release point to the source archive of their
commit. Local builds contain no public source URL: the bot then tells users to
ask the operator. Operators of a modified version must offer the source they
actually run and set `GUKO_SOURCE_URL`; an unmodified public tag is not its
corresponding source. Archives named `-dev-source.zip` are working-tree
snapshots, not release sources.

Private local overlay recipes remain in historical Git only. The public
Dockerfile builds independently of private images, tags, fonts and inventories.
