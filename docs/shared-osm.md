# Shared OSM index (0.7.0)

Daily GitHub Actions job plus manual trigger. First run downloads a public Geofabrik Ukraine snapshot; later runs restore its PBF from Actions cache and apply replication changes using pyosmium-up-to-date. If the cache expires, replication fails or the gap is too large, download a fresh snapshot. The server still rebuilds the compact index after applying diffs to preserve geographic correctness. No per-object incremental SQLite merge yet.

The separate prerelease osm-index-v3 contains only OSM-derived data (ODbL 1.0, © OpenStreetMap contributors). The app checks a manifest and SHA-256, uses atomic replacement, retains the prior cache on failures, and can use a manually selected PBF offline. No local contacts, CRM tokens, comments or account information are published. A cache eviction can require a full server download. The daily job depends on GitHub Actions quotas/availability.

Contact enrichment: structured Organization/LocalBusiness phone fields on public websites, up to six contact/about pages respecting robots.txt; exact normalized name + region match to one unambiguous website already found by other local sources. No phone guessed from names; unmatched contactless candidates remain without phone. Existing local records are never deleted by OSM changes. Attribution: https://www.openstreetmap.org/copyright .
