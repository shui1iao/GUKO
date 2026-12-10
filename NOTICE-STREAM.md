# GUKO v0.7.9 — modified integration

Original GUKO portions retain the MIT LICENSE and existing notices. The unified
integration (stream_unified.py, kat_proxy.py, tool_sources.py and modified
orchestration/packaging) is AGPL-3.0-only; see LICENSES/AGPL-3.0.txt. The combined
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
New stream tasks request whole-report IPv4 with --family 4. Publication requires
the official v0.5.13 CLI supporting --family; v0.5.12 does not support it.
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
contract. It does not embed or alter Kat-Server / Kat-Manager code or licences.
An authorized future install downloads the complete official Manager helper set
at an explicitly pinned v0.2.0 commit with three fixed SHA256 hashes and retains
its upstream notices unchanged. Empty pins disable installation, never falling back
to main. Both the single-service named-inbound layout and legacy read-only layouts
are supported; legacy layouts require manual migration before any installation. The
source offer is that immutable repository tree plus the actual Server evidence;
existing-node reads do not run or download a manager. Original GUKO MIT portions,
AGPL integration obligations and all third-party notices remain preserved.

## Public v0.7.9 source offer

After publication, this version must offer its exact full
Corresponding Source: https://github.com/shui1iao/GUKO/releases/download/v0.7.9/guko-v0.7.9-source.zip
with SHA256SUMS from the same release. Public image OCI version/revision identify
this release commit. Private local overlay recipes remain in historical Git only,
not this public build input. The public Dockerfile builds independently;
no private tags, fonts, inventories or generated local source are required.
