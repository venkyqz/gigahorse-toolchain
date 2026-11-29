# Native export adapter

`export.dl` includes `../dyels/types.dl`, runs the inherited type analysis,
and exports native Gigahorse relations (functions, statements, uses/defs,
flows, storage) under their Gigahorse names and signatures, together with the
DYELS type/layout products. It declares no relations of its own; Gigadall
normalizes storage constructs into canonical storage ids in Python.
`storage_facts.dl` exports completed storage and contextual facts.
`storage_prototype.dl` includes the inherited storage reconstruction client.

This directory is maintained on the `gigadall` branch of
`venkyqz/gigahorse-toolchain`, a fork of `nevillegrech/gigahorse-toolchain`;
every file outside `clients/dyels/` and `clients/gigadall/` is byte-identical
to upstream `master`. Inherited DYELS clients are in `../dyels/`.
