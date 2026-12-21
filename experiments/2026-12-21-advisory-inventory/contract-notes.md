# Production contract questions — 2026-12-21

The executable fixture only measures enumeration of one pinned corpus revision. It does not measure discovery recall. For a reusable agent interface, keep three concepts separate:

1. **Presentation**: a group or article can reference many advisory IDs; an advisory can be cited by multiple groups. Preserve both directions of provenance without creating duplicate advisory records. Keep rendered news and ranked search convenient, but never use either as the complete machine inventory.
2. **Inventory**: list deterministic results from a caller-chosen pinned revision; include covered sources, any fetch gaps, and a continuation token bound to that revision plus filters if needed. A source gap, no matching record, and verified unaffected are different outcomes. A real importer should preserve advisory identity separately from multiple affected-package/version rows and retain revisions and withdrawals.
3. **Impact**: match ecosystem and canonical package identity before version; implement ecosystem-specific range semantics rather than comparing strings. Only asserted equivalences can be aliases. A distro advisory related to an upstream CVE is not automatically an alias and can have different affected versions.

## Public source evidence

- [GitHub's global advisories API](https://docs.github.com/en/rest/security-advisories/global-advisories) documents the separate malware type filter, pagination, withdrawal timestamp, and a collection of affected package records. A single list request or first affected-package element is not a complete inventory.
- [OSV schema](https://ossf.github.io/osv-schema/#aliases-field) distinguishes aliases of the same vulnerability from related records. It also defines withdrawal and ecosystem-scoped affected package/version data. The synthetic code implements none of these adapters.

Next experiment: frozen public advisory metadata, including records with multiple affected packages, a withdrawal across revisions, and related-but-not-equivalent IDs. Keep the gold ID/package sets outside retrieval output, and compare coverage separately from the final answer in a read-only real-provider run. No production feed, connector, or consumer change is needed for that experiment.
