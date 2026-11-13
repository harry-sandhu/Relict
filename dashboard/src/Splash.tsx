import RelictMark from "./RelictMark";

interface Props {
  error?: string | null;
}

// Fixed, deterministic scatter of small fragment shapes -- echoes the
// brand mark, reads as pieces on a dig site rather than decoration. Pure
// SVG, no network asset, renders instantly.
const FRAGMENTS = [
  { x: 8, y: 14, s: 22, r: -18 },
  { x: 86, y: 10, s: 16, r: 32 },
  { x: 14, y: 78, s: 18, r: 60 },
  { x: 90, y: 72, s: 24, r: -40 },
  { x: 50, y: 6, s: 12, r: 10 },
  { x: 6, y: 48, s: 14, r: -70 },
  { x: 94, y: 42, s: 13, r: 20 },
  { x: 62, y: 90, s: 17, r: -22 },
  { x: 30, y: 92, s: 11, r: 50 },
];

export default function Splash({ error }: Props) {
  return (
    <div className={`splash ${error ? "splash-error" : ""}`}>
      <svg className="splashFragments" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        {FRAGMENTS.map((f, i) => (
          // Static placement (position/rotation/base scale) lives on the
          // outer <g> as an SVG attribute; the CSS entrance animation
          // (opacity + a small settle) applies only to the inner polygon.
          // Animating `transform` via CSS on the SAME element that also
          // carries a `transform` attribute would silently discard the
          // attribute once the animation took over -- this keeps them separate.
          <g key={i} transform={`translate(${f.x} ${f.y}) rotate(${f.r}) scale(${f.s / 20})`}>
            <polygon
              className="splashFragment"
              style={{ animationDelay: `${i * 70}ms` }}
              points="0,-10 9,-3 6,9 -6,8 -9,-2"
            />
          </g>
        ))}
      </svg>

      <div className="splashCard">
        <RelictMark size={56} className="splashMark" />
        <h1 className="splashWordmark">Relict</h1>
        {error ? (
          <>
            <p className="splashTagline">Could not load the index.</p>
            <p className="splashError">{error}</p>
            <p className="splashHint">
              Run <code>relict map</code> from the project root to refresh it.
            </p>
          </>
        ) : (
          <>
            <p className="splashTagline">A map of what you've already built.</p>
            <div className="splashProgress" role="status" aria-label="Loading index">
              <div className="splashProgressFill" />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
