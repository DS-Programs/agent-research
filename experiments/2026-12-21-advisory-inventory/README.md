# Synthetic advisory inventory

Run `python3 advisory_inventory.py` for JSON output and `python3 -m unittest -v` for the five offline tests. No dependencies, model, network, production repository, or credentials. Identifiers, ecosystems, package names and URLs are fictional.

Each article contains an ordered list of structured advisories. Each advisory has an exact identifier, ecosystem, package, withdrawal flag, and source locator. Enumeration uses all references, merges repeated IDs with all unique article/source provenance, sorts output, and rejects conflicting metadata on the same ID before filtering. The comparison takes only the first reference in each article **before** filtering. Optional filters are exact, case-sensitive equality; the default includes withdrawn records so history is not silently lost. Unknown package means no record in this fixture, not evidence that a package is unaffected. This does not implement versions or affected-range matching.

The fixture bytes are pinned by `fixture.sha256`. A mismatch stops execution. The digest identifies a revision; it does not authenticate anyone who can replace both files. There is no pagination or incremental resumption in this small prototype.

## Observed

6 grouped articles, 32 distinct structured advisory IDs. First-source-only found 6/32 (18.75%) and missed 26/32 (81.25%); deterministic enumeration found 32/32 against the synthetic fixture. The active-only inventory contains 31. These are fixture results, not independent observations about real coverage, correctness, or vendor systems. No alias resolution, vulnerability equivalence, API pagination, source availability, vulnerability matching, or production ingestion was tested. A downstream agent should distinguish exact enumeration of an indexed revision from coverage of all real-world advisories.

## Related public schemas

- [GitHub global security advisories](https://docs.github.com/en/rest/security-advisories/global-advisories)
- [Open Source Vulnerability schema](https://ossf.github.io/osv-schema/)

The fixture is a deliberately smaller internal representation, not a parser for either schema.
