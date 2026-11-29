# How much address space the host's kernel gives a process, and what that rules out. Sourced by sh
# in the image (agent-setup.sh: a note in the briefing) and by bash on the host (install.sh: a
# warning): a container runs on the host's kernel, so both see the same.

# address_bits [maps]: the width, in bits, of the user addresses this kernel hands out, read from
# where it put the stack (the top of the address space, less a little randomisation).
address_bits() {
  awk '/\[stack\]$/ {
    split($1, range, "-"); end = tolower(range[2]); sub(/^0+/, "", end)
    nibble = index("123456789abcdef", substr(end, 1, 1))
    print (length(end) - 1) * 4 + (nibble >= 8 ? 4 : nibble >= 4 ? 3 : nibble >= 2 ? 2 : 1)
    exit
  }' "${1:-/proc/self/maps}"
}

# address_space_note [arch] [maps]: a paragraph for the agent when the kernel's address space is
# too small for workerd (Cloudflare's runtime: wrangler dev, Miniflare); nothing otherwise. Its
# arm64 build links tcmalloc, which assumes 48-bit addresses and aborts with fewer, as on Raspberry
# Pi OS's kernels (39 bits). x86_64's 47 bits are what tcmalloc's build for it expects.
address_space_note() {
  [ "${1:-$(uname -m)}" = aarch64 ] || return 0
  local bits; bits=$(address_bits "${2:-}")
  [ -n "$bits" ] && [ "$bits" -lt 48 ] || return 0
  cat <<NOTE

## The host's address space

This host's kernel gives processes a ${bits}-bit address space (an arm64 kernel built without
\`CONFIG_ARM64_VA_BITS_48\`). Programs whose allocator assumes a 48-bit one abort as they start, so
workerd does: \`wrangler dev\`, \`wrangler d1 execute --local\`, Miniflare and
\`@cloudflare/vitest-pool-workers\` fail with "MmapAligned() failed ... TCMalloc assumes a 48-bit
virtual address space". Nothing inside the sandbox changes that (it is the host's kernel), so do not
try to work around it and do not file an issue about it: leave the tests that need it to GitHub CI,
and say in your pull request that they ran only there.
NOTE
}
