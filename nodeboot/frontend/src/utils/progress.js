export function distributeBlocks(booted, booting, failed, unknown, total, blockCount, parked = 0) {
  const safeTotal = total || 1
  const counts = { 'b-booted': booted, 'b-booting': booting, 'b-unknown': unknown, 'b-parked': parked, 'b-failed': failed }
  const exact = Object.entries(counts).map(([cls, n]) => [cls, (n / safeTotal) * blockCount])
  const sized = exact.map(([cls, x]) => [cls, Math.floor(x)])
  // rounded one by one, five states drift a block or two off the width: the blocks
  // left over go to the largest fractions instead, on a tie to the last (failed first)
  const rest = Math.round(exact.reduce((sum, [, x]) => sum + x, 0)) - sized.reduce((sum, [, n]) => sum + n, 0)
  const byFraction = exact.map(([, x], i) => [x % 1, i]).sort((a, b) => b[0] - a[0] || b[1] - a[1])
  for (const [, i] of byFraction.slice(0, rest)) sized[i][1] += 1
  const blocks = sized.flatMap(([cls, n]) => Array(n).fill(cls)).slice(0, blockCount)
  while (blocks.length < blockCount) blocks.push('')
  return blocks
}

export function formatCount(value) {
  return value.toLocaleString()
}
