# Preservation and recovery plan (POL-WP-002, LIC-007)

Commit `f1992651` removed ~8,900 entries from the `main` tree: dependencies
(`app/node_modules`), previous builds (`app/dist`, `app/dist.previous`,
`app/.smoke`), evidence (`investigation.cany`, `checks`, `capture`,
`attachments`, `graphify-out/cache`), Python bytecode and ~120 root scratch
files (probe scripts, comparison screenshots, build logs).

Nothing was destroyed:

1. **Git history keeps every removed file.** Check any path out of the parent
   commit: `git show 8533723e:"<path>"` (or `git checkout 8533723e -- <dir>`
   into a branch) restores it byte for byte.
2. **The original private archive** (`polsia free v1.zip`, 194,584,323 bytes,
   sha256 recorded when it was uploaded) is held by the owner outside the repo.
3. **`.hive/knowledge.db`** was never removed or modified —
   sha256 `3eeb270537c143312321d337112165076b8b969a25d90ad2632fe2bee1579ceb`
   (51,761,152 bytes), verified again after every push.
4. **The commercial font files** removed for LIC-002 are likewise recoverable
   from history if ever needed for provenance records, but must not be
   redistributed.

## History remediation (not executed)

A history rewrite would shrink clones, but it is irreversible for collaborators
and for anything that cached the old objects. Before any rewrite:

- take a full mirror (`git clone --mirror`), archive it, and record its sha256;
- confirm the private owner archive above is intact;
- run the rewrite on a scratch clone: `git filter-repo --path app/node_modules --path investigation.cany --path checks --path capture --path app/dist --invert-paths` (or a `--paths-from-file` list built from the removed paths);
- verify the new `main` matches the current tree (`git diff <old> <new> -- . ':(exclude)<removed>'` is empty) and that CI is green;
- only then force-push, and tell GitHub Support to purge cached objects if an
  old deployment exposed them.

No rewrite has been performed. Stated here so the decision stays deliberate.
