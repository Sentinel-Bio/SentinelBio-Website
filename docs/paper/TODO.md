# Before submitting

Needs the authors (not something code can supply):

- [ ] **Licence** — none declared in the repo. Pick one (MIT/Apache-2.0/AGPL-3.0…) and add `LICENSE`.
- [ ] **Authors, affiliations, `CITATION.cff`, Zenodo DOI** for a tagged release. First author's ORCID is known (0009-0005-3812-5284, https://orcid.org/0009-0005-3812-5284); first author is Alice Moraes Linck; still needed: affiliation and the other authors' names/ORCIDs.
- [ ] **Case study** (paper §4): choose the dataset, run it *in the platform*, export Methods,
      pick 1–2 figures. The TCC is the natural source.
- [ ] **Concordance benchmark** (paper §3): reproduce a published result with the
      alignment → tree → selection chain and report agreement.
- [ ] **Related-work comparison** (paper §1): check every claim about other systems.
- [ ] **Public demo** or screenshots/video; many venues expect a working URL.
- [ ] Decide on the venue and trim to its limits (Bioinformatics App Note ≈ 2 pages; JOSS has
      its own checklist: statement of need, tests, docs, community guidelines).

Engineering that would strengthen the paper (ordered by value):

1. Record the *database release/date* for remote queries (NCBI) in provenance.
2. Export a whole project as a reproducible bundle (inputs + params + provenance → script or RO-Crate).
3. Postgres row-level-security policies as defence in depth for access control.
4. A second domain example reference library (to show the "domain pack" idea is general).
5. Frontend component tests for the result renderers.
