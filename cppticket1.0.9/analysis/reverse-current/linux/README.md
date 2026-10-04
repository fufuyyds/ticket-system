# cppticket production runtime

This directory contains the unpacked Linux runtime used by
`ticket-dispatcher`.

- `cpp.bin` is extracted byte-for-byte from
  `cppticket-1.0.9-local-linux-amd64`.
- `author_domain_block.so` is the matching privacy guard from the same
  package. The dispatcher loads it through `LD_PRELOAD` whenever `cpp.bin`
  starts.
- The dispatcher invokes `cpp.bin` directly. The single-file shell wrapper is
  retained only as the reviewed source package and for manual use.

Run `analysis/sync_linux_runtime.py` after replacing the accepted source
package. The script verifies the wrapper, core, and privacy-guard SHA-256
digests before atomically updating this directory.
