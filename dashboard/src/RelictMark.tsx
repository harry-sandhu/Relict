interface Props {
  size?: number;
  className?: string;
}

// The brand mark: three overlapping shards, not one flat polygon -- a
// relict is an assembly of surviving fragments, so the mark reads the
// same way. Gradient-shaded with a highlight facet, not a flat fill.
export default function RelictMark({ size = 20, className }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id="relict-mark-base" x1="4" y1="6" x2="40" y2="42" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="var(--mark-base-start, #c97830)" />
          <stop offset="1" stopColor="var(--mark-base-end, #6b3410)" />
        </linearGradient>
      </defs>
      {/* shadow shard, bottom-right */}
      <polygon points="35,44 45,17 38,31" fill="var(--mark-shadow, #4a260c)" opacity="0.9" />
      {/* main body */}
      <polygon points="25,3 45,17 35,44 10,38 3,18" fill="url(#relict-mark-base)" />
      {/* highlight facet, top-left */}
      <polygon points="25,3 34,13 17,20 9,17" fill="var(--mark-highlight, #e8ddc7)" opacity="0.8" />
      {/* fine edge line, suggests a chiseled break */}
      <polyline points="9,17 17,20 35,44" fill="none" stroke="var(--mark-edge, #2a1608)" strokeWidth="0.6" opacity="0.5" />
    </svg>
  );
}
