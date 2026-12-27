/** The three-point mark shared by the Studio and SportsAgentsLab headers. */
export function Mark({ width = 25 }: { width?: number }) {
  return (
    <svg width={width} height={width * 0.6} viewBox="0 0 25 15" fill="var(--dy-ember)" aria-hidden>
      <circle cx="4" cy="7.5" r="3.5" opacity=".24" />
      <circle cx="10" cy="7.5" r="5" opacity=".5" />
      <circle cx="18" cy="7.5" r="6.5" />
    </svg>
  );
}
