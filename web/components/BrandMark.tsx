/** Eight dots round an amber one: the hosts on the market and the lesson sitting on one of them. */
export function BrandMark({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 18 18" aria-hidden="true" style={{ display: "block" }}>
      <g fill="#eef4f1">
        <circle cx="3" cy="3" r="1.2" />
        <circle cx="9" cy="3" r="1.6" />
        <circle cx="15" cy="3" r="1.2" />
        <circle cx="3" cy="9" r="1.6" />
        <circle cx="15" cy="9" r="1.6" />
        <circle cx="3" cy="15" r="1.2" />
        <circle cx="9" cy="15" r="1.6" />
        <circle cx="15" cy="15" r="1.2" />
      </g>
      <circle cx="9" cy="9" r="2.6" fill="#ffb547" />
    </svg>
  );
}
